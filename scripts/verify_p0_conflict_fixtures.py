"""Verify deliberate P0 conflict fixtures through the local HTTP API."""
import json
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "p0_conflict_tests"
BASE = "http://127.0.0.1:8010"

def main():
    manifest = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
    results=[]
    with httpx.Client(base_url=BASE, timeout=60, trust_env=False) as client:
        for item in manifest:
            body=json.loads((DATA / item["file"]).read_text(encoding="utf-8"))
            response=client.post("/qc/internal-consistency", json=body)
            response.raise_for_status()
            report=response.json()["consistency_report"]
            rule_ids=[x["rule_id"] for x in report["issues"]]
            original=json.loads((ROOT / 'data/model_inputs_clean_complete10_20261030' / item['source_sample']).read_text(encoding='utf-8'))
            baseline=client.post('/qc/internal-consistency',json={'case_id':'BASELINE','record_type':'structured','structured_result':original.get('structured_result',original)})
            baseline.raise_for_status()
            base_rules=[x['rule_id'] for x in baseline.json()['consistency_report']['issues']]
            print(f"  baseline {item['source_sample']}: expected-rule count={base_rules.count(item['rule_id'])}; mutated={rule_ids.count(item['rule_id'])}")
            ok=rule_ids.count(item["rule_id"])>base_rules.count(item["rule_id"])
            results.append({"file":item["file"],"expected":item["rule_id"],"found":rule_ids,"ok":ok})
            print(f"{item['file']}: expected={item['rule_id']} found={rule_ids} {'PASS' if ok else 'FAIL'}")
    if not all(x["ok"] for x in results):
        raise SystemExit(1)
    print(f"PASS: {len(results)}/{len(results)} deliberate conflicts detected")

if __name__ == "__main__":
    main()
