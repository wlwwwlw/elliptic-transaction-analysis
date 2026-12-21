"""Получение и проверка исходных CSV Elliptic Data Set.

Из корня проекта:
    python scripts/download_data.py --check-only
    python scripts/download_data.py
    python scripts/download_data.py --zip "C:/Downloads/archive.zip"

Python 3.11+. Дополнительные пакеты не нужны. Существующие CSV не заменяются.
"""
import argparse
from datetime import datetime, timezone
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import shutil
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
SLUG = "ellipticco/elliptic-data-set"
PAGE = f"https://www.kaggle.com/datasets/{SLUG}"
URL = f"https://www.kaggle.com/api/v1/datasets/download/{SLUG}"

# inputs из evidence/run_qp2zan5f/manifest.json. Контрольные суммы исходных байтов.
SHA256 = {
    "elliptic_txs_classes.csv": "93e2e7b2405c735ba752bf6ba06b947561deddd1f5a8fc91e46f6a4c0e439493",
    "elliptic_txs_edgelist.csv": "a35053ba68a98e4382cae2ba65b9d9e36b23b6439e02dff084971b1b72a5156e",
    "elliptic_txs_features.csv": "fd7f83573443c9e302e371d3f110e3b6224160f5d1ed8a287757936127800ff0",
}
MIB = 1024 ** 2


def verify(path):
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != SHA256[path.name]:
        raise ValueError(
            f"SHA-256 не совпадает для {path.name}.\n"
            f"Эталон: {SHA256[path.name]}\nПолучено: {actual}\n"
            "Проверьте версию набора и сохранность исходного CSV."
        )


def inspect_local():
    # ПР7 выбирает первый полный каталог, ПР8 и ПР10 ищут отдельные файлы
    # сначала в корне. Проверяем также неполный комплект в корне.
    for folder in (ROOT, RAW):
        missing = []
        for name in SHA256:
            path = folder / name
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise ValueError(f"Ожидался обычный файл: {path.relative_to(ROOT)}")
            if path.is_file():
                verify(path)
                print("OK", path.relative_to(ROOT))
            else:
                missing.append(name)
        if not missing:
            return folder, []
    return RAW, missing


def download(target):
    print("Скачивание Elliptic Data Set с Kaggle...", flush=True)
    req = Request(URL, headers={"User-Agent": "elliptic-transaction-analysis/1.0"})
    with urlopen(req, timeout=90) as response, target.open("xb") as out:
        if response.headers.get_content_type() == "text/html":
            raise ValueError("Kaggle вернул страницу вместо ZIP. Используйте --zip.")
        total = 0
        while chunk := response.read(MIB):
            total += len(chunk)
            if total > 1024 * MIB:
                raise ValueError("Размер архива превышает 1 ГиБ. Проверьте источник.")
            out.write(chunk)
            if total % (32 * MIB) == 0:
                print(f"Получено {total // MIB} МиБ", flush=True)


def unpack(archive, stage, names):
    # Читаем только нужные имена, в том числе из вложенной папки архива.
    with ZipFile(archive) as z:
        for name in names:
            members = [x for x in z.infolist() if not x.is_dir()
                       and Path(x.filename.replace("\\", "/")).name == name]
            if len(members) != 1:
                raise ValueError(f"В ZIP найдено {len(members)} файлов {name}, ожидался один.")
            member = members[0]
            if member.file_size > 800 * MIB:
                raise ValueError(f"Неожиданный размер {name}. Проверьте версию набора.")
            with z.open(member) as src, (stage / name).open("xb") as dst:
                shutil.copyfileobj(src, dst, length=MIB)
            verify(stage / name)


def install(archive_arg, missing):
    RAW.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=RAW, prefix=".elliptic-") as work:
        stage = Path(work)
        archive = archive_arg or stage / "dataset.zip"
        downloaded = None
        if archive_arg is None:
            download(archive)
            downloaded = datetime.now(timezone.utc).isoformat()
        unpack(archive, stage, missing)

        # До копирования проверены все недостающие CSV. Режим xb защищает
        # файлы, которые могли появиться в data/raw во время скачивания.
        created = []
        try:
            for name in missing:
                target = RAW / name
                with (stage / name).open("rb") as src, target.open("xb") as dst:
                    created.append(target)
                    shutil.copyfileobj(src, dst, length=MIB)
                verify(target)
                print("OK", target.relative_to(ROOT))
        except BaseException:
            for path in created:
                path.unlink(missing_ok=True)
            raise

    now = datetime.now(timezone.utc)
    log = ROOT / "outputs" / "data_imports" / (now.strftime("%Y%m%dT%H%M%S%fZ") + ".json")
    record = {
        "dataset": SLUG, "source": PAGE, "imported_utc": now.isoformat(),
        "method": "local_zip" if archive_arg else "kaggle_download",
        "downloaded_utc": downloaded,
        "added": missing, "sha256": SHA256,
    }
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("x", encoding="utf-8") as f:
            json.dump(record, f, indent=2, ensure_ascii=False)
        print("Журнал:", log.relative_to(ROOT))
    except OSError as exc:
        print(f"CSV проверены, журнал записать не удалось: {exc}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-only", action="store_true", help="Только локальная проверка")
    mode.add_argument("--zip", type=Path, help="Уже скачанный ZIP с исходными CSV")
    args = parser.parse_args()
    if not (ROOT / "Elliptic_Data_Preprocessing_PR7.ipynb").is_file():
        raise ValueError("Поместите download_data.py в папку scripts внутри проекта Elliptic.")
    if not hasattr(hashlib, "file_digest"):
        raise ValueError("Для проверки нужен Python 3.11 или новее.")
    folder, missing = inspect_local()
    if not missing:
        print("Полный комплект найден. Скачивание не требуется.")
    elif args.check_only:
        print("Нет полного комплекта в одном каталоге. В data/raw отсутствуют:")
        print(*missing, sep="\n")
        return 1
    else:
        install(args.zip, missing)
    location = "корень проекта" if folder == ROOT else "data/raw"
    print(f"PASS: 3/3 SHA-256 совпали. Источник для ПР7: {location}.")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except HTTPError as exc:
        print(f"Kaggle вернул HTTP {exc.code}. Скачайте ZIP вручную: {PAGE}", file=sys.stderr)
    except (URLError, HTTPException, BadZipFile, RuntimeError, OSError, ValueError, EOFError) as exc:
        print(f"Проверка остановлена: {exc}", file=sys.stderr)
        print(f"Источник: {PAGE}", file=sys.stderr)
    else:
        sys.exit(code)
    print('Для локального ZIP: python scripts/download_data.py --zip "путь_к_архиву.zip"', file=sys.stderr)
    sys.exit(1)
