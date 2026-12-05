"""Перевірка трасування вимог SRS → тести або інспекції (SRS-NFR-QUAL-04, VER-18).

Ідентифікатори вимог беруться з docs/srs.md, маркери ``@pytest.mark.req("SRS-…")`` — з tests/,
задокументовані інспекції та перевірки конвеєра — з tests/inspections.toml.
Код завершення 1, якщо хоча б одна вимога не має перевірки.

    python tools/check_traceability.py [--markdown docs/verification/traceability.md]
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQ_RE = re.compile(r'<a id="srs-[a-z0-9-]+"></a>(SRS-(?:FUN|NFR-[A-Z]+)-\d+)')
MARK_RE = re.compile(r'@pytest\.mark\.req\("(SRS-[A-Z0-9-]+)"\)')
TEST_RE = re.compile(r"^\s*def (test_\w+)", re.MULTILINE)


def requirements() -> list[str]:
    return REQ_RE.findall((ROOT / "docs" / "srs.md").read_text(encoding="utf-8"))


def test_markers() -> dict[str, list[str]]:
    found: dict[str, list[str]] = defaultdict(list)
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        text = path.read_text(encoding="utf-8")
        pending: list[str] = []
        for line in text.splitlines():
            pending += MARK_RE.findall(line)
            m = TEST_RE.match(line)
            if m:
                for req in pending:
                    found[req].append(f"{path.name}::{m.group(1)}")
                pending = []
    return found


def inspections() -> dict[str, str]:
    data = tomllib.loads((ROOT / "tests" / "inspections.toml").read_text(encoding="utf-8"))
    return {req: item["method"] for req, item in data.get("inspection", {}).items()}


def matrix(reqs: list[str], tests: dict[str, list[str]], insp: dict[str, str]) -> tuple[str, list[str]]:
    """Підсумок і рядки таблиці Markdown «вимога → тести → інспекція»."""
    rows = ["| Вимога | Автоматизовані тести | Інспекція / конвеєр |", "| --- | --- | --- |"]
    rows += [f"| {r} | {'<br>'.join(f'`{x}`' for x in tests.get(r, [])) or '—'} | {insp.get(r, '—')} |" for r in reqs]
    covered = sum(1 for r in reqs if r in tests or r in insp)
    summary = (f"Вимог: {len(reqs)}; мають автоматизований тест: {sum(1 for r in reqs if r in tests)}; "
               f"мають перевірку (тест або інспекцію): {covered} ({100 * covered / len(reqs):.0f} %)")
    return summary, rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--markdown", type=Path, help="записати матрицю трасування у файл Markdown")
    args = parser.parse_args()
    reqs = requirements()
    tests = test_markers()
    insp = inspections()
    unknown = sorted(set(tests) - set(reqs))
    missing = [r for r in reqs if r not in tests and r not in insp]
    summary, rows = matrix(reqs, tests, insp)
    print(summary)
    if args.markdown:
        header = ("# Матриця трасування вимог SRS → перевірки\n\n"
                  "Згенеровано скриптом `tools/check_traceability.py` (SRS-NFR-QUAL-04).\n\n" + summary + "\n\n")
        args.markdown.write_text(header + "\n".join(rows) + "\n", encoding="utf-8")
    if unknown:
        print("Маркери з невідомими ID:", ", ".join(unknown))
    if missing:
        print("Без перевірки:", ", ".join(missing))
    return 1 if missing or unknown else 0


if __name__ == "__main__":
    sys.exit(main())
