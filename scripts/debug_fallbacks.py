"""Debug why targets fall back to unable_to_assess: print the exact rejection reason."""
import json
import time
from dotenv import load_dotenv

load_dotenv(".env")
from pathlib import Path

from clinical_qc.schemas import CaseRequest, BlockAssessments
from clinical_qc.block_qc import build_targets, resolve_assessment, bounded_setting, locate_evidence, compact_record
from clinical_qc.prompts import BLOCK_PROMPTS
from clinical_qc.llm import OpenAIClient, LLMError
from clinical_qc.knowledge import KnowledgeStore
from clinical_qc.service import MedicalRecordQC

SAMPLE = "data/model_inputs_clean_complete10_20261030/001_MODEL-001.json"

case = CaseRequest(case_id="DEBUG-FAIL", record_type="t",
                   structured_result=json.loads(Path(SAMPLE).read_text())["structured_result"])
safe, audit, report = MedicalRecordQC.prepare(case)
record = safe.structured_result
targets = build_targets(record)
service = MedicalRecordQC(OpenAIClient(), KnowledgeStore(Path("data/guidelines")))
batch_size = bounded_setting("QC_BATCH_TARGETS", 6, 20)

for kind in ["diagnosis", "surgery", "medication"]:
    entries = [t for t in targets if t.entity_type == kind]
    print(f"\n===== {kind}: {len(entries)} targets =====")
    for start in range(0, len(entries), batch_size):
        batch = entries[start:start + batch_size]
        catalog = {}
        allow = {}
        mapped = []
        for t in batch:
            found = service.knowledge.search(t.name)
            catalog.update({g.guideline_id: g for g in found})
            allow[t.target_id] = {g.guideline_id for g in found}
            mapped.append(t.model_dump() | {"guideline_ids": sorted(allow[t.target_id])})
        payload = {"targets": mapped, "clinical_record": compact_record(record),
                   "guidelines": [g.model_dump() for g in catalog.values()]}
        t0 = time.time()
        try:
            result = service.llm.complete(f"assess_{kind}_blocks", BLOCK_PROMPTS[kind], payload, BlockAssessments)
        except LLMError as e:
            print(f"[{kind}] BATCH LLM ERROR after {time.time()-t0:.0f}s: {e}")
            continue
        ids = [r.target_id for r in result.results]
        if len(ids) != len(set(ids)) or set(ids) != {t.target_id for t in batch}:
            print(f"[{kind}] BATCH TARGET-MISMATCH: got {ids} expected {[t.target_id for t in batch]}")
            continue
        results = {r.target_id: r for r in result.results}
        print(f"[{kind}] batch ok in {time.time()-t0:.0f}s, resolving {len(batch)} targets")
        for target in batch:
            r = results[target.target_id]
            try:
                item = resolve_assessment(target, r, record, catalog, allow[target.target_id])
                print(f"  {target.target_id} {item.qc_status:<22} {target.name[:24]}")
            except LLMError as e:
                print(f"  {target.target_id} REJECTED<{e}> {target.name[:24]} status={r.qc_status} refs={len(r.evidence)}")
