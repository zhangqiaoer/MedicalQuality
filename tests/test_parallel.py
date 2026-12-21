"""Parallel batch execution: results stay ordered; calls overlap in time."""
import threading
import time

from clinical_qc.block_qc import run_blocks
from clinical_qc.knowledge import KnowledgeStore
from clinical_qc.schemas import BlockAssessments, CaseRequest, ConsistencyReport
from clinical_qc.service import MedicalRecordQC


class SlowStub:
    def __init__(self, delay=0.15):
        self.delay = delay
        self.in_flight = 0
        self.max_seen = 0
        self.lock = threading.Lock()
        self.calls = []

    def complete(self, task, prompt, payload, schema):
        with self.lock:
            self.in_flight += 1
            self.max_seen = max(self.max_seen, self.in_flight)
            self.calls.append(task)
        time.sleep(self.delay)
        with self.lock:
            self.in_flight -= 1
        return BlockAssessments.model_validate({"results": [
            {"target_id": t["target_id"], "qc_status": "insufficient_evidence",
             "reason": "r", "suggestion": "s", "guideline_ids": [],
             "missing_information": [], "evidence": []}
            for t in payload["targets"]]})


def make_case(n_meds=14):
    record = {
        "住院信息": {"入院时间": "2020-01-01", "出院时间": "2020-01-10"},
        "诊断信息": {"出院主要诊断": {"诊断名称": "示例病"}},
        "用药记录": [{"药品名称": f"药{i}", "给药途径": "口服"} for i in range(n_meds)],
    }
    return CaseRequest(case_id="C1", record_type="structured_medical_record",
                       structured_result=record)


def service_with(llm, tmp_path):
    return MedicalRecordQC(llm, KnowledgeStore(tmp_path))


def test_parallel_batches_keep_target_order(tmp_path):
    stub = SlowStub()
    case = make_case()
    report = run_blocks(service_with(stub, tmp_path), case, {}, ConsistencyReport())
    meds = report.medication_results
    assert [m.target_id for m in meds] == [f"M{i:03d}" for i in range(1, 15)]
    assert all(m.qc_status == "insufficient_evidence" for m in meds)
    assert stub.calls.count("assess_medication_blocks") == 3
    assert stub.calls.count("assess_diagnosis_blocks") == 1


def test_parallel_batches_actually_overlap(tmp_path):
    stub = SlowStub()
    case = make_case()
    run_blocks(service_with(stub, tmp_path), case, {}, ConsistencyReport())
    assert stub.max_seen > 1  # 3 batches would never overlap if executed serially
