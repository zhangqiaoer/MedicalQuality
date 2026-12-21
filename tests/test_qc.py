import json
from pathlib import Path
import httpx
import pytest
from fastapi.testclient import TestClient
from clinical_qc.api import app, get_service
from clinical_qc.knowledge import KnowledgeStore
from clinical_qc.llm import LLMError, OpenAIClient
from clinical_qc.schemas import Assessment, ClinicalExtraction, QCResponse
from clinical_qc.service import MedicalRecordQC

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = [json.loads(line) for line in (ROOT / "tests/fixtures/patient_records/records.jsonl").read_text().splitlines()]
SYNTHETIC_CASE = {
    "case_id": "SYNTHETIC-FULL-001", "record_type": "synthetic_discharge_summary",
    "content": "诊断：测试诊断。症状：测试症状。检查：测试指标阳性。手术：测试手术，已完成。用药：测试药品5mg口服，每日一次。"
}

class MockLLM:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail
    def complete(self, task, prompt, payload, schema):
        self.calls.append(task)
        if self.fail == task:
            raise LLMError("mock failure")
        if task == "extract":
            return schema.model_validate({
                "diagnoses": [{"name": "测试诊断", "quote": "诊断：测试诊断"}],
                "surgeries": [{"name": "测试手术", "quote": "手术：测试手术，已完成", "event_status": "performed"}],
                "medications": [{"name": "测试药品", "quote": "用药：测试药品5mg口服，每日一次", "dose": "5mg", "route": "口服", "frequency": "每日一次", "medication_status": "prescribed"}],
                "evidence": [
                    {"category": "symptom", "quote": "症状：测试症状"},
                    {"category": "test", "quote": "检查：测试指标阳性"}
                ]
            })
        return schema.model_validate({
            "qc_status": "supported",
            "patient_evidence_ids": [1],
            "guideline_evidence_ids": [],
            "reason": "SYNTHETIC：仅验证结构化流程。",
            "suggestion": "SYNTHETIC：仅限测试。"
        })

@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()

def inject(llm, knowledge):
    app.dependency_overrides[get_service] = lambda: MedicalRecordQC(llm, knowledge)

def test_health(client):
    assert client.get("/health").json()["status"] == "ok"

def test_sample_records_are_deidentified_and_valid():
    assert 10 <= len(SAMPLES) <= 20
    for sample in SAMPLES:
        assert set(sample) == {"case_id", "record_type", "content"}
        assert len(sample["content"]) > 500
        from clinical_qc.schemas import CaseRequest
        CaseRequest.model_validate(sample)

def test_dataset_cases_accept_json_and_run_offline(client, tmp_path):
    class EmptyMock:
        def complete(self, task, prompt, payload, schema):
            assert task == "extract"
            return ClinicalExtraction()
    inject(EmptyMock(), KnowledgeStore(tmp_path))
    responses = [client.post("/qc/medical-record", json=sample) for sample in SAMPLES]
    assert all(response.status_code == 200 for response in responses)
    assert all(response.json()["diagnosis_results"] == [] for response in responses)
    assert all(response.json()["surgery_results"] == [] for response in responses)
    assert all(response.json()["medication_results"] == [] for response in responses)


def test_synthetic_guideline_retrieval_is_opt_in():
    fixture_dir = ROOT / "tests/fixtures/guidelines"
    assert not KnowledgeStore(fixture_dir).search("测试诊断甲")
    results = KnowledgeStore(fixture_dir, allow_synthetic=True).search("测试诊断甲")
    assert results and results[0].synthetic is True
    assert results[0].source and results[0].version and results[0].quote

def test_extracts_and_reviews_all_three_chains(client, tmp_path):
    llm = MockLLM()
    inject(llm, KnowledgeStore(tmp_path))
    response = client.post("/qc/medical-record", json=SYNTHETIC_CASE)
    assert response.status_code == 200
    assert "notice" not in response.json()
    result = QCResponse.model_validate(response.json())
    assert len(result.diagnosis_results) == len(result.surgery_results) == len(result.medication_results) == 1
    assert {r.assessment_basis for r in [*result.diagnosis_results, *result.surgery_results, *result.medication_results]} == {"general_model_knowledge"}
    assert all(r.provisional for r in [*result.diagnosis_results, *result.surgery_results, *result.medication_results])
    assert llm.calls == ["extract", "assess_diagnosis", "assess_surgery", "assess_medication"]

def test_diagnosis_compatibility_endpoint(client, tmp_path):
    inject(MockLLM(), KnowledgeStore(tmp_path))
    response = client.post("/qc/diagnosis", json=SYNTHETIC_CASE)
    assert response.status_code == 200
    assert len(response.json()["diagnosis_results"]) == 1
    assert "surgery_results" not in response.json()
    assert "notice" not in response.json()

def test_no_local_guidelines_still_marks_general_model_basis(client, tmp_path):
    inject(MockLLM(), KnowledgeStore(tmp_path))
    report = client.post("/qc/medical-record", json=SYNTHETIC_CASE).json()
    assert all(not row["guideline_evidence"] for group in ("diagnosis_results", "surgery_results", "medication_results") for row in report[group])
    assert all(row["assessment_basis"] == "general_model_knowledge" for group in ("diagnosis_results", "surgery_results", "medication_results") for row in report[group])

def test_model_assessment_failure_returns_unable(client, tmp_path):
    inject(MockLLM(fail="assess_surgery"), KnowledgeStore(tmp_path))
    report = client.post("/qc/medical-record", json=SYNTHETIC_CASE).json()
    assert report["surgery_results"][0]["qc_status"] == "unable_to_assess"
    assert report["diagnosis_results"][0]["qc_status"] == "supported"

def test_model_extraction_failure_does_not_return_report(client, tmp_path):
    inject(MockLLM(fail="extract"), KnowledgeStore(tmp_path))
    response = client.post("/qc/medical-record", json=SYNTHETIC_CASE)
    assert response.status_code == 503
    assert "diagnosis_results" not in response.json()

def test_fabricated_extraction_quote_rejected(client, tmp_path):
    class BadMock(MockLLM):
        def complete(self, task, prompt, payload, schema):
            result = super().complete(task, prompt, payload, schema)
            if task == "extract":
                result.diagnoses[0].quote = "虚构的病历内容"
            return result
    inject(BadMock(), KnowledgeStore(tmp_path))
    assert client.post("/qc/medical-record", json=SYNTHETIC_CASE).status_code == 503

def test_invalid_request(client):
    response = client.post("/qc/medical-record", json={**SYNTHETIC_CASE, "content": ""})
    assert response.status_code == 422

@pytest.mark.parametrize("mode", ["success", "http_error", "invalid_json", "timeout"])
def test_real_client_transport(monkeypatch, mode):
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("ALLOW_EXTERNAL_LLM", "true")
    def handler(request):
        body = json.loads(request.content)
        assert body["response_format"]["type"] == "json_schema"
        assert body["response_format"]["json_schema"]["strict"] is True
        if mode == "timeout":
            raise httpx.ReadTimeout("test", request=request)
        if mode == "http_error":
            return httpx.Response(500)
        content = '{"diagnoses":[],"surgeries":[],"medications":[],"evidence":[]}' if mode == "success" else "invalid"
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs))
    model = OpenAIClient()
    if mode == "success":
        assert model.complete("extract", "JSON", {}, ClinicalExtraction).diagnoses == []
    else:
        with pytest.raises(LLMError):
            model.complete("extract", "JSON", {}, ClinicalExtraction)

def test_external_authorization(monkeypatch):
    monkeypatch.setenv("ALLOW_EXTERNAL_LLM", "false")
    with pytest.raises(LLMError):
        OpenAIClient().complete("extract", "JSON", {}, ClinicalExtraction)


def test_invalid_source_quote_is_repaired_once(client, tmp_path):
    class RepairMock(MockLLM):
        def complete(self, task, prompt, payload, schema):
            result = super().complete(task, prompt, payload, schema)
            if task == "extract" and self.calls.count("extract") == 1:
                result.evidence[0].quote = "原文没有这个片段"
            elif task == "extract":
                assert "previous_extraction" in payload
                assert "repair_instructions" in payload
            return result
    llm = RepairMock()
    inject(llm, KnowledgeStore(tmp_path))
    response = client.post("/qc/medical-record", json=SYNTHETIC_CASE)
    assert response.status_code == 200
    assert llm.calls.count("extract") == 2
    assert response.json()["extracted_information"]["evidence"][0]["quote"] in SYNTHETIC_CASE["content"]


def test_assessment_ids_map_to_original_evidence(client, tmp_path):
    inject(MockLLM(), KnowledgeStore(tmp_path))
    report = client.post("/qc/medical-record", json=SYNTHETIC_CASE).json()
    expected = report["extracted_information"]["evidence"][1]
    for group in ("diagnosis_results", "surgery_results", "medication_results"):
        assert report[group][0]["patient_evidence"] == [expected]


def test_unprovided_evidence_id_is_rejected(client, tmp_path):
    class InvalidIdMock(MockLLM):
        def complete(self, task, prompt, payload, schema):
            result = super().complete(task, prompt, payload, schema)
            if task.startswith("assess_"):
                result.patient_evidence_ids = [999]
            return result
    inject(InvalidIdMock(), KnowledgeStore(tmp_path))
    report = client.post("/qc/medical-record", json=SYNTHETIC_CASE).json()
    assert all(item["qc_status"] == "unable_to_assess"
               for group in ("diagnosis_results", "surgery_results", "medication_results")
               for item in report[group])
