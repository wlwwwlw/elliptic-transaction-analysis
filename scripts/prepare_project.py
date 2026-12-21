"""Выбор входных данных ПР7 для ноутбуков ПР8–ПР11. Python 3.11+.

Из корня проекта:
    python scripts/prepare_project.py --check-only
    python scripts/prepare_project.py --path
    python scripts/prepare_project.py --kernel

Без аргументов выполняется только проверка. Опция --kernel добавляет
пользовательское ядро Jupyter с переменной ELLIPTIC_PR7_RUN. Для работы
с ним выберите указанное ядро в редакторе. Уже открытое ядро не меняется.
Папку запуска можно задать явно через --run outputs/runs/run_...
"""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "outputs" / "runs"
EVIDENCE = ROOT / "evidence"
TABLE = "elliptic_transactions_v1.csv"
ENV_KEY = "ELLIPTIC_PR7_RUN"
# Фиксированные входы ПР11 из опубликованной версии ПР10.
PR10_HASH = "57b76d29d423560f2c792849531c1ebb828612b44c9be35360743cbdfb0c7a27"
REPLAY_HASH = "80cb66966cf7cbceff0226340226a8cd862a51d1bf8ae35407627c5963420613"
CLASSES_HASH = "93e2e7b2405c735ba752bf6ba06b947561deddd1f5a8fc91e46f6a4c0e439493"
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    require(isinstance(value, dict), f"Ожидался объект JSON в {path.name}")
    return value


def verify(path, expected):
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    require(actual == expected, f"Не совпадает SHA-256 файла {path.name}")


def references(report):
    """Проверка неизменяемых результатов ПР8–ПР10 и их происхождения."""
    folders = {8: EVIDENCE / "pr8_v1_1", 9: EVIDENCE / "pr9_v1_1", 10: EVIDENCE / "pr10"}
    mp = folders[10] / "manifest_pr10.json"
    verify(mp, PR10_HASH)
    ref = read(mp)
    inputs = ref["inputs"]
    for number, folder in folders.items():
        mf = folder / f"manifest_pr{number}.json"
        rp = folder / f"replay_report_pr{number}.json"
        if number == 10:
            verify(rp, REPLAY_HASH)
        else:
            for file in (mf, rp):
                verify(file, inputs[f"PR{number}/{file.name}"]["sha256"])
        manifest, replay = read(mf), read(rp)
        require(replay["status"] == "PASS" and replay["second_run"] == manifest["run_id"],
                f"ПР{number}: журнал повтора не согласован с манифестом")
        for name, info in manifest["outputs"].items():
            verify(folder / name, info["sha256"])
        report(f"OK    ПР{number}: сверено файлов результатов {len(manifest['outputs'])}")
    prev = read(folders[8] / "manifest_pr8.json")["inputs"]
    raw_hashes = {prev[k]["file"]: prev[k]["sha256"] for k in ("raw_features", "raw_edges")}
    raw_hashes["elliptic_txs_classes.csv"] = CLASSES_HASH
    return ref, raw_hashes


def validate(folder, ref, raw):
    """Проверить повтор, идентичность выборки, ограничения и контрольные суммы."""
    check_file = folder / "checks.json"
    require(check_file.is_file(), "нет checks.json")
    checks = read(check_file)
    require(checks.get("status") != "BLOCKED", "статус BLOCKED")
    require((folder / "manifest.json").is_file(), "нет итогового манифеста")
    require((folder / "replay_report.json").is_file(), "нет отчёта повтора")
    manifest = read(folder / "manifest.json")
    replay = read(folder / "replay_report.json")
    require(folder.name == manifest["run_id"] == replay["second_run"],
            "идентификаторы папки, манифеста и повтора различаются")
    require(replay["first_run"] and replay["first_run"] != folder.name
            and replay["status"] == "PASS" and replay["checks"]
            and all(value is True for value in replay["checks"].values()),
            "повтор не подтверждён")
    require(manifest["status"] == "PASS_WITH_LIMITATIONS"
            and manifest["hypothesis"] == "H04" and manifest["route"] == "A"
            and manifest["specification"] == "PR6 v1.1", "другая спецификация или статус")
    require(manifest["split"] == {"train": [1, 30], "validation": [31, 39], "test": [40, 49]},
            "не совпадает временное разделение")
    ac = checks["acceptance"]
    require(all(ac[f"AC{i:02d}"] == "PASS" for i in (1, 2, 3, 4, 5, 7))
            and ac["AC06"] == "NOT_CHECKED", "статусы AC01–AC07 отличаются от протокола")
    for name, expected in raw.items():
        require(manifest["inputs"][name]["sha256"] == expected, f"другая версия {name}")
    inputs = ref["inputs"]
    if folder.name == ref["pr7_run"]:
        for name in ("manifest.json", "checks.json", "replay_report.json"):
            verify(folder / name, inputs["PR7/" + name]["sha256"])
    else:
        require(manifest["pipeline_version"] == "v1.1-local", "нужен повтор ПР7 v1.1-local")
    verify(check_file, manifest["outputs"]["checks.json"]["sha256"])
    expected = inputs["PR7/" + TABLE]
    require(manifest["outputs"][TABLE]["sha256"] == expected["sha256"],
            "манифест указывает другую аналитическую таблицу")
    table = folder / TABLE
    require(table.is_file(), f"нет {TABLE}")
    require(table.stat().st_size == expected["size_bytes"],
            "размер CSV отличается от эталона ПР10, проверьте версию и переносы строк")
    verify(table, expected["sha256"])
    stamp = datetime.fromisoformat(manifest["created_utc"])
    require(stamp.tzinfo is not None, "нет часового пояса в created_utc")
    return stamp


def select(ref, raw, explicit, report):
    # Заданный вручную путь нельзя подменять автоматическим выбором.
    if explicit:
        path = Path(explicit).expanduser().resolve()
        require(path.is_dir(), f"Папка {ENV_KEY} или --run не найдена: {path}")
        validate(path, ref, raw)
        return path
    candidates = []
    for path in sorted(RUNS.glob("run_*")):
        if not path.is_dir():
            continue
        try:
            stamp = validate(path, ref, raw)
        except ERRORS as error:
            report(f"SKIP  {path.name}: {error}")
            continue
        report(f"OK    {path.name}: журналы и SHA-256 таблицы совпали")
        candidates.append((path.name == ref["pr7_run"], stamp, path.name, path))
    require(candidates,
            "Подходящего повтора ПР7 нет. Проверьте причины SKIP. В чистой копии "
            "выполните ПР7 дважды с перезапуском ядра между запусками.")
    # Сохраняем исходный выбор опубликованного эксперимента, если он доступен.
    # В чистом проекте выбираем самый поздний подтверждённый повтор по времени UTC.
    return max(candidates)[-1]


def add_kernel(path):
    """Только по --kernel. У существующих ядер настройки не меняются."""
    from ipykernel.kernelspec import install
    from jupyter_client.kernelspec import KernelSpecManager

    tag = hashlib.sha256(f"{ROOT}|{sys.executable}|{path}".encode()).hexdigest()[:12]
    name = "elliptic-" + tag
    label = f"Elliptic ({path.name}, {tag[:6]})"
    manager = KernelSpecManager()
    if name in manager.find_kernel_specs():
        spec = manager.get_kernel_spec(name)
        require(spec.env.get(ENV_KEY) == str(path) and spec.argv[0] == sys.executable,
                f"Ядро {name} существует с другими настройками")
        label = spec.display_name
    else:
        install(kernel_spec_manager=manager, user=True, kernel_name=name,
                display_name=label, env={ENV_KEY: str(path)})
    print(f"Выберите ядро Jupyter: {label}")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", help="Явно указать папку принятого запуска ПР7")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-only", action="store_true", help="Проверка без изменений")
    mode.add_argument("--path", action="store_true", help="Показать только абсолютный путь")
    mode.add_argument("--kernel", action="store_true", help="Добавить отдельное ядро Jupyter")
    args = parser.parse_args()
    require(sys.version_info >= (3, 11), "Требуется Python 3.11 или новее")
    report = (lambda text: None) if args.path else (lambda text: print(text, flush=True))
    ref, raw = references(report)
    explicit = args.run or os.environ.get(ENV_KEY)
    folder = select(ref, raw, explicit, report)
    if args.path:
        print(folder)
        return
    reason = "явное указание папки" if explicit else (
        "исходный запуск из ПР10" if folder.name == ref["pr7_run"]
        else "последний проверенный повтор ПР7")
    print(f"Выбран {folder.name} ({reason})")
    print("PASS | Вход ПР7 для ПР8–ПР11 проверен. Ограничение AC06 сохранено.")
    if args.kernel:
        add_kernel(folder)
    else:
        print("Настройки не изменены.")


if __name__ == "__main__":
    try:
        main()
    except ERRORS + (ImportError, RuntimeError) as exc:
        print(f"FAIL | {exc}", file=sys.stderr)
        sys.exit(1)
