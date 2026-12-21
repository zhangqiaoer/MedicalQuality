#!/usr/bin/env python3
"""Run the same cleaned-input P0 checks as the API; no model calls."""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
from clinical_qc.consistency import check_p0
from clinical_qc.privacy import clean_record
from clinical_qc.structured_adapter import unwrap_structured_result

def main():
    root=Path(__file__).resolve().parents[1]
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir",type=Path,default=root/"data/model_inputs_clean_complete10_20261030")
    parser.add_argument("--output-dir",type=Path,default=root/"outputs"/("p0_"+datetime.now().strftime("%Y%m%d_%H%M%S")))
    args=parser.parse_args()
    if args.output_dir.exists():parser.error("Output directory exists; choose a new path")
    files=[]
    for path in sorted(args.input_dir.glob("*.json")):
        document=json.loads(path.read_text())
        if not isinstance(document.get("structured_result"),dict):continue
        files.append((path,document))
    if not files:parser.error("No structured case JSON files")
    os.umask(0o077);args.output_dir.mkdir(parents=True,mode=0o700)
    reports=[]
    for index,(path,document) in enumerate(files,1):
        clean,audit=clean_record({"structured_result":unwrap_structured_result(document)})
        if not audit["automated_checks_passed"]:raise SystemExit("Privacy checks failed; export stopped")
        result={"case_id":f"P0-{index:03d}","consistency_report":check_p0(clean)}
        reports.append(result)
        (args.output_dir/f"{index:03d}_consistency.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    summary={"count":len(reports),"total_issues":sum(x["consistency_report"]["total_issues"] for x in reports),
             "rule_counts":dict(Counter(i["rule_id"] for x in reports for i in x["consistency_report"]["issues"]))}
    (args.output_dir/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"output_dir":str(args.output_dir),**summary},ensure_ascii=False))
if __name__=="__main__":main()
