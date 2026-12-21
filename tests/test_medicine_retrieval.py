from pathlib import Path
import json
from clinical_qc.knowledge import KnowledgeStore
from clinical_qc.block_qc import run_blocks
from clinical_qc.schemas import CaseRequest, ConsistencyReport

def test_medicine_exact_and_candidate_payload(tmp_path):
    folder=tmp_path/"Medicine"
    folder.mkdir()
    (folder/"A_QC.json").write_text(json.dumps({"示例药甲":{"适应证":"测试资料"}}))
    (folder/"B_QC.json").write_text(json.dumps({"示例药甲":{"用法":"另一资料"},"示例药乙":{"禁忌":"测试"}}))
    store=KnowledgeStore(tmp_path)
    exact=store.search_medicine("示例药甲")
    assert len(exact)==2 and all(x["match"]=="exact" for x in exact)
    candidate=store.search_medicine("示例药甲片")
    assert candidate and all(x["match"]=="candidate" for x in candidate)
    assert not store.search_medicine("完全不相干")
    class Mock:
        def complete(self,task,prompt,payload,schema):
            assert task=="assess_medication_blocks"
            assert isinstance(payload["guidelines"],dict)
            target=payload["targets"][0]
            assert set(target["guideline_ids"])==set(payload["guidelines"])
            assert all("source" not in value and "drug_key" not in value for value in payload["guidelines"].values())
            key=target["guideline_ids"][0]
            return schema.model_validate({"results":[{"target_id":target["target_id"],"qc_status":"unable_to_assess",
                "guideline_ids":[key],"reason":"测试","suggestion":"复核"}]})
    from types import SimpleNamespace
    case=CaseRequest(case_id="TEST",record_type="structured",structured_result={"用药记录":[{"药品名称":"示例药甲"}]})
    result=run_blocks(SimpleNamespace(llm=Mock(),knowledge=store),case,{},ConsistencyReport(),{"medication"})
    item = result.medication_results[0]
    assert len(item.guideline_evidence)==1
    assert item.model_assessment is not None
    assert len(item.retrieved_guidelines)==2
    assert all(entry.quote for entry in item.retrieved_guidelines)
    assert {entry.source for entry in item.retrieved_guidelines} == {"A_QC.json", "B_QC.json"}
    assert {entry.guideline_id for entry in item.retrieved_guidelines} == set(exact_hit["guideline_id"] for exact_hit in exact)
    assert all(isinstance(json.loads(entry.quote), dict) for entry in item.retrieved_guidelines)


def test_character_candidates_pass_through_without_specification(tmp_path):
    folder = tmp_path / "Medicine"
    folder.mkdir()
    (folder / "demo2020_QC.json").write_text(json.dumps({
        "示例药甲": {"适应证": "测试资料"},
    }))
    store = KnowledgeStore(tmp_path)
    hit, = store.select_medicine("示例药甲片(商品名)")
    assert hit["key"] == "示例药甲"
    assert hit["match"] == "candidate"
    assert hit["entry"] == {"适应证": "测试资料"}
    assert hit["version"] == "2020"


def test_near_name_candidates_reach_model_with_identity_metadata(tmp_path):
    from types import SimpleNamespace
    folder = tmp_path / "Medicine"
    folder.mkdir()
    (folder / "demo2020_QC.json").write_text(json.dumps({"示例药甲": {"适应证": "测试资料"}}))
    store = KnowledgeStore(tmp_path)
    name = "示例药甲片(商品名)"
    hit, = store.select_medicine(name)
    key = hit["guideline_id"]

    class Mock:
        def complete(self, task, prompt, payload, schema):
            target, = payload["targets"]
            assert target["guideline_ids"] == [key]
            assert target["medicine_matches"][key] == {
                "name": "示例药甲", "match": "candidate", "score": hit["score"],
            }
            assert payload["guidelines"][key] == {"适应证": "测试资料"}
            return schema(results=[dict(target_id=target["target_id"], qc_status="insufficient_evidence",
                                        reason="根据病历评价，部分证据待核对", suggestion="复核", guideline_ids=[])])

    case = CaseRequest(case_id="TEST", record_type="structured", structured_result={"用药记录": [{"药品名称": name}]})
    result = run_blocks(SimpleNamespace(llm=Mock(), knowledge=store), case, {}, ConsistencyReport(), {"medication"})
    item, = result.medication_results
    assert item.model_assessment.qc_status == "insufficient_evidence"
    assert item.guideline_evidence == []
    assert [entry.guideline_id for entry in item.retrieved_guidelines] == [key]
