"""Program-owned evidence localization and nonblocking provenance."""
import pytest

from clinical_qc.block_qc import build_targets, resolve_assessment
from clinical_qc.llm import LLMError
from clinical_qc.schemas import BlockAssessments, EvaluationTarget

RECORD = {
    "用药记录": [
        {"药品名称": "叶酸片", "药品规格": "5mg", "给药途径": "口服"},
        {"药品名称": "阿司匹林肠溶片", "药品规格": "100mg", "给药途径": "口服"},
        {"药品名称": "阿托伐他汀钙片", "药品规格": "20mg", "给药途径": "口服"},
    ],
    "检查检验记录": [
        {"检查名称": "血常规", "检查结果": "白细胞 6.2×10^9/L"},
        {"检查名称": "尿常规", "检查结果": "尿蛋白3+"},
    ],
}


def make_target(**over):
    fields = dict(target_id="M002", entity_type="medication", name="阿司匹林肠溶片",
                  question="这条原始用药记录的适应证、用法及患者相关证据是否充分且一致？",
                  evaluation_stage="recorded_event", cutoff_time=None,
                  source_paths=["用药记录[1].药品名称"])
    fields.update(over)
    return EvaluationTarget(**fields)


def make_result(evidence, **over):
    item = dict(target_id="M002", qc_status="supported", reason="r", suggestion="s",
                guideline_ids=[], missing_information=[], evidence=evidence)
    item.update(over)
    return BlockAssessments.model_validate({"results": [item]}).results[0]


def test_build_targets_uses_leaf_paths():
    targets = [t for t in build_targets(RECORD) if t.entity_type == "medication"]
    assert [t.source_paths for t in targets] == [
        ["用药记录[0].药品名称"], ["用药记录[1].药品名称"], ["用药记录[2].药品名称"]]


def test_resolve_accepts_repaired_citation():
    target = make_target()
    result = make_result([{"quote": "阿司匹林肠溶片",
                           "relation": "supports", "reason": "用药记录存在"}])
    item = resolve_assessment(target, result, RECORD, {}, set())
    assert item.qc_status == "supported"
    assert item.patient_evidence[0].source_path == "用药记录[1].药品名称"
    assert item.patient_evidence[0].quote == "阿司匹林肠溶片"


def test_medication_keeps_model_status_when_only_support_is_unlocated():
    target = make_target()
    result = make_result([{"quote": "不存在的药品",
                           "relation": "supports", "reason": "无"}])
    item = resolve_assessment(target, result, RECORD, {}, set())
    assert item.qc_status == item.model_qc_status == "supported"
    assert len(item.patient_evidence) == 1
    assert item.patient_evidence[0].localization_status == "not_found"
    assert item.model_assessment == result
    assert "已保留模型原文" in item.evidence_validation_note


def test_medication_keeps_valid_citations_when_another_quote_cannot_be_located():
    target = make_target()
    result = make_result([
        {"quote": "尿蛋白3+", "relation": "supports"},
        {"quote": "阿司匹林肠溶片，100mg，口服", "relation": "context"},
    ], guideline_ids=["MED1"])
    from clinical_qc.schemas import GuidelineEvidence
    guideline = GuidelineEvidence(guideline_id="MED1", name="测试资料", source="测试", version="1", quote="测试")
    item = resolve_assessment(target, result, RECORD, {"MED1": guideline}, {"MED1"})
    assert item.qc_status == "supported"
    assert item.guideline_ids == ["MED1"]
    assert [ref.quote for ref in item.patient_evidence] == ["尿蛋白3+", "阿司匹林肠溶片，100mg，口服"]
    assert item.patient_evidence[1].localization_status == "not_found"
    assert "已保留模型原文" in item.evidence_validation_note


def test_ambiguous_quote_keeps_all_candidate_paths():
    from clinical_qc.block_qc import locate_evidence
    from clinical_qc.schemas import ModelEvidence
    ref=locate_evidence({"a":"原文","b":"原文"},ModelEvidence(quote="原文",relation="supports"))
    assert ref.localization_status=="ambiguous"
    assert ref.source_path is None
    assert ref.candidate_paths==["a","b"]

def test_model_schema_does_not_require_or_request_path():
    from clinical_qc.schemas import ModelEvidence
    assert "source_path" not in ModelEvidence.model_json_schema()["properties"]


def test_fragment_join_recovers_verbatim_span():
    from clinical_qc.block_qc import locate_evidence
    from clinical_qc.schemas import ModelEvidence
    record={"手术及操作记录":[{"手术经过":"发现息肉，注射后抬举征阳性，圈套器圈套电切，标本送检。"}]}
    ref=locate_evidence(record,ModelEvidence(quote="发现息肉...圈套器圈套电切",relation="supports"))
    assert ref.localization_status=="matched"
    assert ref.match_method=="fragment"
    assert ref.source_path=="手术及操作记录[0].手术经过"
    assert ref.matched_text=="发现息肉，注射后抬举征阳性，圈套器圈套电切"
    assert "..." not in ref.matched_text


def test_whitespace_difference_recovers_verbatim_text():
    from clinical_qc.block_qc import locate_evidence
    from clinical_qc.schemas import ModelEvidence
    record={"检查检验记录":[{"检查结果":"血压 140/90 mmHg"}]}
    ref=locate_evidence(record,ModelEvidence(quote="血压140/90mmHg",relation="supports"))
    assert ref.localization_status=="matched" and ref.match_method=="normalized"
    assert ref.matched_text=="血压 140/90 mmHg"


def test_minor_insertion_recovers_with_near_match():
    from clinical_qc.block_qc import locate_evidence
    from clinical_qc.schemas import ModelEvidence
    record={"检查检验记录":[{"检查结果":"血红蛋白70g/L，参考范围115—150g/L。"}]}
    ref=locate_evidence(record,ModelEvidence(quote="血红蛋白为70g/L，参考范围115—150g/L。",relation="supports"))
    assert ref.localization_status=="matched" and ref.match_method=="near"
    assert ref.matched_text=="血红蛋白70g/L，参考范围115—150g/L。"


def test_near_match_ambiguous_when_two_fields_similar():
    from clinical_qc.block_qc import locate_evidence
    from clinical_qc.schemas import ModelEvidence
    record={"a":"患者一般情况良好，神志清楚。","b":"患者一般情况良好，神志清楚。"}
    ref=locate_evidence(record,ModelEvidence(quote="患者的一般情况良好，神志清楚",relation="context"))
    assert ref.localization_status=="ambiguous" and ref.source_path is None
    assert sorted(ref.candidate_paths)==["a","b"]


def test_unrelated_text_still_not_found():
    from clinical_qc.block_qc import locate_evidence
    from clinical_qc.schemas import ModelEvidence
    record={"a":"血压正常"}
    ref=locate_evidence(record,ModelEvidence(quote="完全无关的一段比较长的话",relation="supports"))
    assert ref.localization_status=="not_found" and ref.match_method is None
