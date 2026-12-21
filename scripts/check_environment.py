"""Проверка окружения Elliptic перед запуском ноутбуков ПР7–ПР11.

Команда из корня проекта: python scripts/check_environment.py
Код возврата 0 — проверки пройдены, 1 — есть ошибки, 2 — есть предупреждения.
Скрипт не устанавливает пакеты, не скачивает данные и не выполняет ячейки.
"""

import importlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
REFERENCE_PYTHON = "3.14.3"
# Версии из окружения ПР11 и импорты, которые используются в ноутбуках.
PACKAGES = {
    "numpy": ("2.5.5", "numpy", ("isfinite",)),
    "pandas": ("3.1.2", "pandas", ("read_csv",)),
    "matplotlib": ("3.11.2", "matplotlib.pyplot", ("subplots",)),
    "ipykernel": ("7.4.0", "ipykernel", ()),
    "ipython": ("9.19.1", "IPython.display", ("display", "Image")),
    "scipy": ("1.18.1", "scipy.stats", ("binomtest",)),
    "scikit-learn": ("1.10.0", "sklearn.linear_model", ("LogisticRegression",)),
    "threadpoolctl": ("3.8.0", "threadpoolctl", ("threadpool_limits",)),
}
PR7_PACKAGES = {"numpy", "pandas", "matplotlib", "ipykernel", "ipython"}
NOTEBOOKS = {
    7: "Elliptic_Data_Preprocessing_PR7.ipynb",
    8: "Elliptic_Exploratory_Data_Analysis_PR8.ipynb",
    9: "Elliptic_Patterns_and_Anomalies_PR9.ipynb",
    10: "Elliptic_Method_Selection_PR10.ipynb",
    11: "Elliptic_Hypothesis_Testing_PR11.ipynb",
}


def check(level, message, *, affects_pr7=False):
    print(f"{level:<5} {message}", flush=True)
    if level != "OK":
        findings.append((level, affects_pr7))


def requirements():
    """В проекте используются строки с именем пакета или имя==версия."""
    pins = {}
    try:
        lines = (ROOT / "requirements.txt").read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError) as exc:
        check("FAIL", f"requirements.txt недоступен: {exc}")
        return None
    for i, line in enumerate(lines, start=1):
        text = line.partition("#")[0].strip()
        if not text:
            continue
        match = re.fullmatch(r"([\w.-]+)(?:\s*==\s*([\w.+!-]+))?", text)
        if not match:
            check("WARN", f"requirements.txt, строка {i}: формат не проверен")
            continue
        name = re.sub(r"[-_.]+", "-", match[1]).lower()
        if name in pins and pins[name] != match[2]:
            check("FAIL", f"requirements.txt: конфликт версий {name}")
        pins[name] = match[2]
    return pins


def check_packages():
    pins = requirements()
    for name, (reference, module, symbols) in PACKAGES.items():
        required = name in PR7_PACKAGES
        try:
            actual = metadata.version(name)
            imported = importlib.import_module(module)
            for symbol in symbols:
                getattr(imported, symbol)
            if name == "scikit-learn":
                from sklearn.preprocessing import StandardScaler
                from sklearn.exceptions import ConvergenceWarning
                from sklearn.metrics import confusion_matrix, roc_auc_score, average_precision_score
        except metadata.PackageNotFoundError:
            check("FAIL", f"{name} отсутствует в выбранном Python", affects_pr7=required)
            continue
        except Exception as exc:
            check("FAIL", f"{name}: {type(exc).__name__}: {exc}", affects_pr7=required)
            continue
        issues = []
        if actual != reference:
            issues.append(f"в запуске ПР11 использована версия {reference}")
        if pins is not None:
            if name not in pins:
                issues.append("отсутствует в requirements.txt")
            elif pins[name] is None:
                issues.append("версия в requirements.txt не закреплена")
            elif pins[name] != actual:
                issues.append(f"requirements.txt указывает {pins[name]}")
        detail = " (" + ", ".join(issues) + ")" if issues else ""
        check("WARN" if issues else "OK", f"{name} {actual}{detail}",
              affects_pr7=required and actual != reference)
    for name in sorted(set(pins or {}) - set(PACKAGES)):
        check("WARN", f"{name} добавлен в requirements.txt, его импорт не проверен")


def check_notebooks():
    for number, name in NOTEBOOKS.items():
        try:
            doc = json.loads((ROOT / name).read_text(encoding="utf-8-sig"))
            if not isinstance(doc, dict) or doc.get("nbformat") != 4:
                raise ValueError("ожидается формат ноутбука 4")
            cells = doc.get("cells")
            if not isinstance(cells, list) or not any(
                isinstance(c, dict) and c.get("cell_type") == "code" and c.get("source")
                for c in cells
            ):
                raise ValueError("не найдены ячейки с кодом")
            check("OK", name)
        except (OSError, ValueError) as exc:
            check("FAIL", f"{name}: {exc}", affects_pr7=number == 7)


def check_csv():
    helper = ROOT / "scripts" / "download_data.py"
    if not helper.is_file():
        check("FAIL", "Нет scripts/download_data.py для сверки SHA-256", affects_pr7=True)
        return
    try:
        result = subprocess.run(
            [sys.executable, "-B", str(helper), "--check-only"], cwd=ROOT, check=False
        )
    except OSError as exc:
        check("FAIL", f"Проверка CSV недоступна: {exc}", affects_pr7=True)
        return
    if result.returncode:
        check("FAIL", "Проверьте исходные CSV по сообщению выше", affects_pr7=True)


def main():
    findings.clear()
    sys.dont_write_bytecode = True
    print("Окружение Python")
    version = platform.python_version()
    if sys.version_info < (3, 11):
        check("FAIL", f"Python {version}. Для проверки SHA-256 нужен Python 3.11+",
              affects_pr7=True)
    elif version != REFERENCE_PYTHON:
        check("WARN", f"Python {version}, в ПР11 использован {REFERENCE_PYTHON}",
              affects_pr7=True)
    else:
        check("OK", f"Python {version}")
    print(f"ОС    {platform.system()} {platform.release()}")
    if Path(sys.prefix).resolve() == (ROOT / ".venv").resolve():
        check("OK", "Используется .venv проекта")
    else:
        check("WARN", "Выбран Python вне .venv проекта. Сверьте его с ядром VS Code.")
    if Path.cwd().resolve() != ROOT:
        check("WARN", "Для запуска ноутбуков откройте корень проекта как рабочую папку.")
    if os.name != "nt":
        check("WARN", "Эталон получен в Windows. Переносы строк CSV могут отличаться.")
    print("\nИмпорт библиотек и сверка версий")
    check_packages()
    print("\nОсновные ноутбуки")
    check_notebooks()
    print("\nИсходные файлы", flush=True)
    check_csv()
    print()
    if any(level == "FAIL" and affects for level, affects in findings):
        print("ПР7: есть препятствия для запуска или проверки исходных данных.")
    elif any(affects for _, affects in findings):
        print("ПР7: входы доступны, есть отличия от эталонной среды.")
    else:
        print("ПР7: необходимые импорты, ноутбук и исходные CSV проверены.")
    errors = sum(level == "FAIL" for level, _ in findings)
    warnings = len(findings) - errors
    status = "FAIL" if errors else "WARN" if warnings else "PASS"
    print(f"{status} | Ошибок: {errors}. Предупреждений: {warnings}.")
    return 1 if errors else 2 if warnings else 0


findings = []
if __name__ == "__main__":
    sys.exit(main())
