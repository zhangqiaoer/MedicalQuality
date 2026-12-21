"""CLI for the shared model-input privacy policy."""
from clinical_qc.privacy import *

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    source_files = sorted(args.input_dir.glob("*.json"))
    if not source_files:
        parser.error("No JSON input files")
    if args.output_dir.exists():
        parser.error("Output directory already exists; choose a new directory")
    os.umask(0o077)
    args.output_dir.mkdir(parents=True, mode=0o700)
    records = []
    reports = []
    for index, source in enumerate(source_files, 1):
        raw = source.read_bytes()
        cleaned, report = clean_record(json.loads(raw))
        record = {"case_id": f"MODEL-{index:03d}", "structured_result": cleaned}
        filename = f"{index:03d}_MODEL-{index:03d}.json"
        (args.output_dir / filename).write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n")
        records.append(record)
        reports.append({"case_id": record["case_id"], "output_file": filename,
                        "input_sha256": hashlib.sha256(raw).hexdigest(), **report})
    (args.output_dir / "model_inputs.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))
    report = {"count": len(records), "all_automated_checks_passed": all(r["automated_checks_passed"] for r in reports),
              "scope": "Local deterministic minimisation; unknown unlabelled identities require human review.",
              "records": reports}
    (args.output_dir / "cleaning_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"count": report["count"], "all_automated_checks_passed": report["all_automated_checks_passed"],
                      "output_dir": str(args.output_dir)}, ensure_ascii=False))
    if not report["all_automated_checks_passed"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
