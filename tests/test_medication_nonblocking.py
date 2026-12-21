"""Medication provenance checks annotate, never censor the model judgment."""
from clinical_qc.block_qc import resolve_assessment
from clinical_qc.schemas import BlockAssessment, EvaluationTarget, GuidelineEvidence


def target():
    return EvaluationTarget(target_id="M001", entity_type="medication", name="测试药甲",
                            question="测试", evaluation_stage="recorded_event",
                            source_paths=["用药记录[0].药品名称"])


def test_unverified_ids_and_unlocated_quotes_preserve_all_model_fields():
    assessment = BlockAssessment(target_id="M001", qc_status="contradicted",
        evidence=[{"quote":"未曾出现的引文", "relation":"contradicts", "reason":"模型解释"}],
        guideline_ids=["MED-other", "MED-unknown", "MED-other"],
        missing_information=["待核对"], reason="模型原始依据", suggestion="模型原始建议")
    other = GuidelineEvidence(guideline_id="MED-other", name="其他目标资料", source="测试", version="1", quote="资料")
    item = resolve_assessment(target(), assessment, {}, {"MED-other":other}, set())
    assert item.model_assessment.model_dump() == assessment.model_dump()
    assert item.qc_status == item.model_qc_status == assessment.qc_status
    assert item.reason == assessment.reason and item.suggestion == assessment.suggestion
    assert item.missing_information == assessment.missing_information
    assert item.guideline_ids == assessment.guideline_ids
    assert item.guideline_evidence == []
    assert item.patient_evidence[0].quote == assessment.evidence[0].quote
    assert item.patient_evidence[0].reason == "模型解释"
    assert item.patient_evidence[0].localization_status == "not_found"
    assert "MED-other" in item.evidence_validation_note and "MED-unknown" in item.evidence_validation_note


def test_quote_from_other_order_is_preserved_but_not_attached_to_current_order():
    assessment = BlockAssessment(target_id="M001", qc_status="supported",
        evidence=[{"quote":"其他医嘱独有文本", "relation":"supports"}], reason="依据", suggestion="建议")
    item = resolve_assessment(target(), assessment,
        {"用药记录":[{"药品名称":"测试药甲"},{"药品名称":"其他医嘱独有文本"}]}, {}, set())
    assert item.qc_status == "supported"
    assert item.patient_evidence[0].quote == "其他医嘱独有文本"
    assert item.patient_evidence[0].source_path is None
    assert item.patient_evidence[0].localization_status == "not_found"


def test_missing_direction_evidence_is_informational_not_a_downgrade():
    assessment = BlockAssessment(target_id="M001", qc_status="supported", evidence=[], reason="模型依据", suggestion="模型建议")
    item = resolve_assessment(target(), assessment, {}, {}, set())
    assert item.qc_status == "supported" and item.model_assessment == assessment
    assert "判断方向" in item.evidence_validation_note


def test_diagnosis_invalid_reference_still_uses_existing_strict_policy():
    import pytest
    from clinical_qc.llm import LLMError
    t=target().model_copy(update={"entity_type":"diagnosis"})
    assessment=BlockAssessment(target_id=t.target_id,qc_status="supported",guideline_ids=["FAKE"],reason="r",suggestion="s")
    with pytest.raises(LLMError,match="规范编号"):
        resolve_assessment(t,assessment,{}, {},set())
