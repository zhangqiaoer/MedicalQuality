import json
from fastapi.testclient import TestClient
from clinical_qc.api import app, get_service
from clinical_qc.consistency import check_p0, normalize_diagnosis
from clinical_qc.knowledge import KnowledgeStore
from clinical_qc.service import MedicalRecordQC

def case():
    return {"case_id":"REAL-ID-MUST-STAY-LOCAL","record_type":"private",
        "content":"ORIGINAL-CONTENT-MUST-NOT-REACH-MODEL",
        "structured_result":{"summary":{"patient_id":"ABC987654"},"workflow_response":{"status":"succeeded"},
         "structured_result":{
          "患者基本信息":{"姓名":"张示例","性别":"男","年龄":"28岁"},
          "住院信息":{"入院时间":"2017-06-01 15:00","出院时间":"2017-06-03","实际住院天数":"2"},
          "病史信息":{"现病史":"张示例，患者男，28岁，示例症状。"},
          "诊断信息":{"出院主要诊断":{"诊断名称":"示例甲"}},
          "出院信息":{"出院诊断":["示例甲"]}}}}

class Spy:
    def __init__(self): self.payloads=[]
    def complete(self,task,prompt,payload,schema):
        self.payloads.append(payload)
        data=json.dumps(payload,ensure_ascii=False)
        for secret in ["张示例","REAL-ID-MUST-STAY-LOCAL","ORIGINAL-CONTENT-MUST-NOT-REACH-MODEL","ABC987654","workflow_response",'"content"']:
            assert secret not in data
        if task == "extract":return schema()
        if task.endswith("_blocks"):
            return schema(results=[{"target_id":t["target_id"],"qc_status":"unable_to_assess","reason":"模拟流程验证","suggestion":"人工复核"} for t in payload["targets"]])
        return schema(qc_status="unable_to_assess",patient_evidence_ids=[],guideline_evidence_ids=[],reason="模拟流程验证",suggestion="人工复核")

def test_interface_cleans_before_all_model_calls(tmp_path):
    spy=Spy()
    app.dependency_overrides[get_service]=lambda:MedicalRecordQC(spy,KnowledgeStore(tmp_path))
    try:
        with TestClient(app) as client:
            for endpoint in ["/qc/medical-record","/qc/diagnosis"]:
                response=client.post(endpoint,json=case())
                assert response.status_code==200
                assert response.json()["cleaning_summary"]["automated_checks_passed"]
                assert response.json()["consistency_report"]["scope"]=="P0"
        assert len(spy.payloads)==2
    finally:app.dependency_overrides.clear()

def test_p0_requires_no_model_and_no_content():
    payload=case();payload.pop("content")
    with TestClient(app) as client:
        response=client.post("/qc/internal-consistency",json=payload)
    assert response.status_code==200
    assert "张示例" not in response.text
    assert response.json()["consistency_report"]["total_issues"]==0

def test_age_history_and_other_subjects_do_not_conflict():
    root=case()["structured_result"]["structured_result"]
    root["病史信息"]["既往史"]="患者20岁时接受手术。"
    root["病史信息"]["现病史"]="患者男，28岁。母亲女，60岁。2013年患者20岁时手术。"
    root["病程记录"]=[{"记录时间":"2013-01-01","病情描述":"患者女，20岁"}]
    assert not any(i["rule_id"].startswith("B-") for i in check_p0(root)["issues"])

def test_explicit_conflicts_preserve_uncertainty():
    root=case()["structured_result"]["structured_result"]
    root["病程记录"]=[{"记录时间":"2017-06-02","病情描述":"患者女，29岁。"}]
    issues=check_p0(root)["issues"]
    assert any(i["rule_id"]=="B-001" for i in issues)
    assert any(i["rule_id"]=="B-002" and i["severity"]=="info" for i in issues)

def test_temporal_precision_and_pre_admission_data():
    root=case()["structured_result"]["structured_result"]
    root["检查检验记录"]=[
      {"申请时间":"2017-06-01","检查时间":"2017-06-01 10:00","报告时间":"2017-06-01"},
      {"检查时间":"2017-05-31","报告时间":"2017-06-04"},
      {"申请时间":"2017-06-02 12:00","检查时间":"2017-06-02 11:00"}]
    report=check_p0(root)
    assert sum(i["rule_id"]=="T-003" for i in report["issues"])==1
    scopes={x["temporal_scope"] for x in report["record_temporal_scopes"]}
    assert {"before_admission","during_encounter","after_discharge"}<=scopes
    assert all(i["severity"]=="info" for i in report["issues"] if i["rule_id"] in {"T-005","T-006"})

def test_diagnosis_normalization_keeps_medical_qualifiers():
    assert normalize_diagnosis("1、示例甲（分型乙）")==normalize_diagnosis("示例甲(分型乙)")
    assert normalize_diagnosis("示例甲（分型乙）")!=normalize_diagnosis("示例甲")
    assert normalize_diagnosis("示例甲待查")!=normalize_diagnosis("示例甲")

def test_privacy_failure_blocks_model_before_first_call(tmp_path, monkeypatch):
    import clinical_qc.service as service
    original=service.clean_record
    def failed(document):
        cleaned,audit=original(document)
        audit["automated_checks_passed"]=False
        return cleaned,audit
    monkeypatch.setattr(service,"clean_record",failed)
    spy=Spy()
    app.dependency_overrides[get_service]=lambda:MedicalRecordQC(spy,KnowledgeStore(tmp_path))
    try:
        with TestClient(app) as client:
            assert client.post("/qc/medical-record",json=case()).status_code==503
        assert spy.payloads==[]
    finally:app.dependency_overrides.clear()


def test_real_http_serialization_contains_only_cleaned_data(tmp_path,monkeypatch):
    import httpx
    from clinical_qc.llm import OpenAIClient
    monkeypatch.setenv("LLM_BASE_URL","http://model.invalid/v1")
    monkeypatch.setenv("LLM_API_KEY","test")
    monkeypatch.setenv("LLM_MODEL","test")
    monkeypatch.setenv("ALLOW_EXTERNAL_LLM","true")
    captured=[]
    def transport(request):
        body=json.loads(request.content)
        user=json.loads(body["messages"][1]["content"])
        captured.append(user)
        encoded=json.dumps(user,ensure_ascii=False)
        for secret in ["张示例","REAL-ID-MUST-STAY-LOCAL","ORIGINAL-CONTENT-MUST-NOT-REACH-MODEL","workflow_response",'"content"']:
            assert secret not in encoded
        result={
            "qc_status":"unable_to_assess","patient_evidence_ids":[],"guideline_evidence_ids":[],
            "reason":"Mock transport","suggestion":"人工复核"}
        if user["task"].endswith("_blocks"):
            result={"results":[{"target_id":t["target_id"],"qc_status":"unable_to_assess","reason":"Mock transport","suggestion":"人工复核"} for t in user["input"]["targets"]]}
        return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(result)}}]})
    original_client=httpx.Client
    monkeypatch.setattr(httpx,"Client",lambda **kwargs:original_client(transport=httpx.MockTransport(transport),**kwargs))
    from clinical_qc.schemas import CaseRequest
    result=MedicalRecordQC(OpenAIClient(),KnowledgeStore(tmp_path)).run(CaseRequest.model_validate(case()))
    assert result.diagnosis_results
    assert len(captured)==1


def test_medication_original_fields_preserved_in_live_payload():
    from clinical_qc.block_qc import compact_record, build_targets
    for status in ["出院带药","已执行","已停药","已执行并停药","住院医嘱结束","出院医嘱"]:
        root={"用药记录":[{"药品名称":"虚构药甲","药品规格":"40mg","开始时间":"","结束时间":"2017-12-21","用药状态":status}]}
        compact=compact_record(root)
        assert compact["用药记录"][0]["用药状态"]==status
        assert compact["用药记录"][0]["药品规格"]=="40mg"
        assert "开始时间" not in compact["用药记录"][0]
        assert build_targets(root)[0].source_paths==["用药记录[0].药品名称"]


def test_procedure_fields_and_staff_minimization_live_pipeline():
    from clinical_qc.privacy import clean_record
    from clinical_qc.block_qc import compact_record, build_targets
    root={"手术及操作记录":[{"手术及操作名称":"虚构操作甲","手术及操作编码":"SYN-01",
        "手术及操作日期":"2017-12-20","术者":"王示例","第一助手":"李示例",
        "麻醉医师":"赵示例","麻醉方式":"示例麻醉","手术经过":"按计划完成示例操作"}]}
    cleaned,audit=clean_record(root)
    assert audit["automated_checks_passed"]
    record=compact_record(cleaned)["手术及操作记录"][0]
    assert record["手术及操作编码"]=="SYN-01"
    assert record["麻醉方式"]=="示例麻醉"
    assert build_targets(cleaned)[0].source_paths==["手术及操作记录[0].手术及操作名称"]
    assert not any(name in json.dumps(record,ensure_ascii=False) for name in ["王示例","李示例","赵示例"])
