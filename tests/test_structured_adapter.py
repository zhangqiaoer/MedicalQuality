from clinical_qc.schemas import ClinicalExtraction, ReferencedAssessment
from clinical_qc.structured_adapter import assign_evidence_ids, unwrap_structured_result, validate_source_quote


def sample_structured():
    return {
        "病历类型": "住院",
        "患者基本信息": {"年龄": "52", "性别": "男"},
        "住院信息": {"入院时间": "2024-01-01", "出院时间": "2024-01-05"},
        "诊断信息": {"入院诊断": [{"诊断名称": "高血压"}], "病理诊断": []},
        "检查检验记录": [{"检查结果": "肌酐 120 umol/L"}],
        "手术及操作记录": [],
        "病史信息": {"现病史": "主诉：头晕。", "既往史": "否认糖尿病。", "过敏史": "无药物过敏"},
        "用药记录": [{"药品名称": "氨氯地平", "单次剂量": "5mg", "给药途径": "口服", "用药频次": "每日一次"}],
        "病程记录": [],
        "查房记录": [],
        "出院信息": {"出院诊断": ["高血压"], "出院医嘱": "继续监测血压。"},
    }


def test_structured_result_wrapper_and_source_quote():
    root = sample_structured()
    wrapped = {"structured_result": root}
    assert unwrap_structured_result(wrapped) == root
    assert validate_source_quote(root, "检查检验记录[0].检查结果", "肌酐 120 umol/L")
    assert not validate_source_quote(root, "检查检验记录[0].检查结果", "不存在")


def test_extended_schema_remains_compatible_with_minimal_extraction():
    item = ClinicalExtraction.model_validate({
        "diagnoses": [], "surgeries": [], "medications": [], "evidence": []
    })
    assert item.evidence == []
    assert ReferencedAssessment.model_validate({
        "qc_status": "insufficient_evidence",
        "patient_evidence_ids": [], "guideline_evidence_ids": [],
        "reason": "信息不足", "suggestion": "人工复核"
    })
