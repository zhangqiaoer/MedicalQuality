import copy
import json
import pytest
from clinical_qc.block_qc import build_targets
from clinical_qc.schemas import CaseRequest
from clinical_qc.service import MedicalRecordQC
from clinical_qc.knowledge import KnowledgeStore

def root():
    return {
      "患者基本信息":{"性别":"男","年龄":"28岁"},
      "住院信息":{"入院时间":"2017-06-01","出院时间":"2017-06-03"},
      "诊断信息":{"入院诊断":[{"诊断名称":"示例甲"}],
                 "出院主要诊断":{"诊断名称":"示例甲（分型乙）"},
                 "出院其他诊断":[{"诊断名称":"示例丙"}]},
      "病史信息":{"主诉":"示例症状","既往史":"既往资料仅供背景"},
      "体格检查":{"血压":"120/80"},
      "检查检验记录":[{"项目名称":"虚构项目","报告时间":"2017-06-02","检查结果":"示例指标阳性"}],
      "病程记录":[{"记录时间":"2017-06-02","病情描述":"示例症状持续","诊疗分析":"结合示例检查分析","处理意见":"复查"}],
      "会诊记录":[{"会诊意见":"结合完整记录复核"}],
      "用药记录":[{"药品名称":"虚构药甲","用药状态":"出院带药"}],
      "手术及操作记录":[{"手术及操作名称":"虚构操作甲","手术及操作日期":"2017-06-02"}],
      "出院信息":{"出院诊断":["示例甲(分型乙)","示例丙"]}
    }

class Model:
    def __init__(self,mode=None):self.calls=[];self.mode=mode
    def complete(self,task,prompt,payload,schema):
        self.calls.append(copy.deepcopy(payload))
        assert task.endswith("_blocks")
        assert set(payload)=={"targets","clinical_record","guidelines"}
        assert payload["clinical_record"]["病程记录"][0]==root()["病程记录"][0]
        results=[{"target_id":t["target_id"],"qc_status":"supported",
                  "evidence":[{"quote":"示例指标阳性","relation":"supports","reason":"虚构测试支持"}],
                  "guideline_ids":[],"reason":"虚构流程测试","suggestion":"人工复核"} for t in payload["targets"]]
        if self.mode=="missing":results=results[:-1]
        if self.mode=="duplicate":results.append(results[0])
        if self.mode=="unknown":results[0]["target_id"]="FAKE"
        if self.mode=="quote":results[0]["evidence"][0]["quote"]="不存在的原文"
        if self.mode=="label":results[0]["evidence"]=[{"quote":"示例甲（分型乙）","relation":"supports","reason":"标签循环引用"}]
        if self.mode=="guideline":results[0]["guideline_ids"]=["FAKE"]
        return schema.model_validate({"results":results})

def run(tmp_path,model,record=None):
    r=root() if record is None else record
    return MedicalRecordQC(model,KnowledgeStore(tmp_path)).run(CaseRequest(case_id="local-only",record_type="structured",structured_result=r))

def test_diagnosis_targets_merge_sources_keep_qualifiers():
    targets=build_targets(root())
    ds=[t for t in targets if t.entity_type=="diagnosis"]
    assert len(ds)==2
    assert len(ds[0].source_paths)==2
    assert all(t.evaluation_stage=="discharge" for t in ds)
    assert all(t.cutoff_time=="2017-06-03" for t in ds)
    assert len([t for t in targets if t.entity_type=="medication"])==1

def test_block_payload_no_second_extraction_or_duplicate_evidence(tmp_path):
    model=Model();report=run(tmp_path,model)
    assert len(model.calls)==3
    assert report.extracted_information is None
    assert report.clinical_record["体格检查"]==root()["体格检查"]
    assert report.clinical_record["会诊记录"]==root()["会诊记录"]
    assert len(report.evaluation_targets)==4
    assert all(r.qc_status=="supported" for group in [report.diagnosis_results,report.medication_results,report.surgery_results] for r in group)
    assert report.diagnosis_results[0].patient_evidence[0].source_path=="检查检验记录[0].检查结果"

@pytest.mark.parametrize("mode",["missing","duplicate","unknown"])
def test_batch_target_set_is_exact(tmp_path,mode):
    report=run(tmp_path,Model(mode))
    assert all(r.qc_status=="unable_to_assess" for r in report.diagnosis_results)

@pytest.mark.parametrize("mode",["label","guideline"])
def test_bad_citation_does_not_invalidate_other_targets(tmp_path,mode):
    report=run(tmp_path,Model(mode))
    assert report.diagnosis_results[0].qc_status=="unable_to_assess"
    assert report.diagnosis_results[1].qc_status=="supported"

def test_size_budget_never_truncates_records(tmp_path,monkeypatch):
    monkeypatch.setenv("QC_MAX_INPUT_CHARS","100")
    model=Model();report=run(tmp_path,model)
    assert model.calls==[]
    assert report.clinical_record["病程记录"]==root()["病程记录"]
    assert all(r.qc_status=="unable_to_assess" for r in report.diagnosis_results)

def test_medication_orders_are_not_merged(tmp_path,monkeypatch):
    monkeypatch.setenv("QC_BATCH_TARGETS","1")
    r=root();r["用药记录"]*=2
    model=Model();report=run(tmp_path,model,r)
    assert len(report.medication_results)==2
    assert report.medication_results[0].target_id!=report.medication_results[1].target_id
    assert all(len(p["targets"])==1 for p in model.calls)


def test_unlocated_quote_keeps_judgment(tmp_path):
    report=run(tmp_path,Model("quote"))
    item=report.diagnosis_results[0]
    assert item.qc_status=="supported"
    assert item.patient_evidence[0].source_path is None
    assert item.patient_evidence[0].localization_status=="not_found"
