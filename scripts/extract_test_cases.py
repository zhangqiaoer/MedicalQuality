"""Create locally de-identified test cases from the supplied legacy XLS workbook.

The raw workbook and original row identifiers remain local. Only the selected
record text is written after direct-identifier masking. This utility never calls
an external service.
"""
from __future__ import annotations
import argparse
import json
import random
import re
from pathlib import Path

import xlrd

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/patient_medicalrecord_2017_06.xls"
OUTPUT = ROOT / "tests/fixtures/patient_records/records.jsonl"

DATE_PATTERNS = [
    re.compile(r"(?<!\d)(?:19|20)\d{2}\s*(?:年|[-/.])\s*\d{1,2}\s*(?:月|[-/.])\s*\d{1,2}\s*日?(?!\d)"),
    re.compile(r"(?<!\d)(?:19|20)\d{2}年\d{1,2}月(?!\d)"),
]
SENSITIVE_PATTERNS = [
    re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    re.compile(r"(?<!\d)(?:\d{15}|\d{17}[0-9Xx])(?!\d)"),
    re.compile(r"(?<!\d)0\d{2,3}[- ]?\d{7,8}(?!\d)"),
]


def cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def deidentify(text: str, patient_name: str, patient_id: str, visit_id: str, age_raw: str, keep_dates: bool = False) -> str:
    # Replace exact row identifiers before broad patterns.
    for value in sorted({patient_name, patient_id, visit_id} - {""}, key=len, reverse=True):
        text = text.replace(value, "[已脱敏]")

    # Mask labeled personal/contact fields and free-text demographic identifiers.
    text = re.sub(r"((?:患者)?姓名\s*[:：]\s*)[\u4e00-\u9fff]{2,4}", r"\1[已脱敏]", text)
    text = re.sub(r"(患者\s*[:：]\s*)[\u4e00-\u9fff]{2,4}", r"\1[已脱敏]", text)
    text = re.sub(r"(身份证(?:号码|号)?\s*[:：]?\s*)[0-9Xx]{8,20}", r"\1[已脱敏]", text)
    text = re.sub(r"((?:病案|住院|门诊|就诊)号\s*[:：]?\s*)[A-Za-z0-9-]{4,30}", r"\1[已脱敏]", text)
    text = re.sub(r"(地址\s*[:：]\s*)[^，,。；;\n]{1,80}", r"\1[已脱敏]", text)
    if not keep_dates:
        for pattern in DATE_PATTERNS:
            text = pattern.sub("[日期已脱敏]", text)
    for pattern in SENSITIVE_PATTERNS:
        text = pattern.sub("[联系方式已脱敏]", text)
    return text.strip()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=12)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--keep-dates", action="store_true", help="Preserve clinical dates exactly")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    output = args.output
    if not output.is_absolute():
        output = ROOT / output
    if not 10 <= args.count <= 20:
        raise SystemExit("--count must be between 10 and 20")
    if output.exists() and not args.force:
        raise SystemExit(f"Refusing to overwrite existing {output}; pass --force explicitly")
    if not SOURCE.exists():
        raise SystemExit(f"Source workbook not found: {SOURCE}")

    workbook = xlrd.open_workbook(str(SOURCE), on_demand=True)
    sheet = workbook.sheet_by_index(0)
    headers = [cell_text(sheet.cell_value(0, col)) for col in range(sheet.ncols)]
    columns = {header: index for index, header in enumerate(headers)}
    required = {"pati_name", "patient_id", "patient_visit_id", "bz"}
    if not required.issubset(columns):
        raise SystemExit("Unexpected workbook schema; required columns are missing")

    rows = []
    seen_patients = set()
    for row_index in range(1, sheet.nrows):
        values = [sheet.cell_value(row_index, col) for col in range(sheet.ncols)]
        patient_id = cell_text(values[columns["patient_id"]])
        body = cell_text(values[columns["bz"]])
        if not body or len(body) < 500 or (patient_id and patient_id in seen_patients):
            continue
        if patient_id:
            seen_patients.add(patient_id)
        clean = deidentify(
            body,
            cell_text(values[columns["pati_name"]]),
            patient_id,
            cell_text(values[columns["patient_visit_id"]]),
            cell_text(values[columns["pati_age_string"]]),
            keep_dates=args.keep_dates,
        )
        # Fail closed if common direct identifiers remain.
        if any(pattern.search(clean) for pattern in SENSITIVE_PATTERNS):
            continue
        if args.keep_dates:
            before = [match.group(0) for pattern in DATE_PATTERNS for match in pattern.finditer(body)]
            after = [match.group(0) for pattern in DATE_PATTERNS for match in pattern.finditer(clean)]
            if before != after:
                continue
        rows.append(clean)

    rng = random.Random(20261021)
    rng.shuffle(rows)
    chosen = rows[: args.count]
    if len(chosen) < args.count:
        raise SystemExit(f"Only {len(chosen)} sufficiently long distinct-patient records available")

    output.parent.mkdir(parents=True, exist_ok=True)
    output.parent.chmod(0o700)
    temp = output.with_suffix(".jsonl.tmp")
    with temp.open("w", encoding="utf-8") as handle:
        for number, content in enumerate(chosen, 1):
            record = {
                "case_id": f"XLS-SAMPLE-{number:03d}",
                "record_type": "medical_record",
                "content": content,
            }
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    temp.chmod(0o600)
    temp.replace(output)
    workbook.release_resources()
    print(f"Wrote {len(chosen)} de-identified local test records to {output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
