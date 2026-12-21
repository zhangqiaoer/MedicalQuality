import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("clean_model_inputs", Path(__file__).parents[1] / "scripts/clean_model_inputs.py")
cleaner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleaner)


def test_fields_and_free_text_removed_but_clinical_values_retained():
    doc = {"summary": {"patient_id": "PAT-765432"}, "workflow_response": {"status": "ok"},
           "structured_result": {
        "患者基本信息": {"姓名": "张测试", "身份证号": "110101199001011234",
                     "联系电话": "13800138000", "现住址": "测试市幸福路12号", "性别": "男", "年龄": "50岁"},
        "医务人员信息": {"主治医师": "李测试"},
        "住院信息": {"病案号": "ABC123456", "入院时间": "2017-06-01", "出院时间": "2017-06-05"},
        "病史信息": {"现病史": "张测试由李测试接诊，病案号：ABC123456；电话13800138000。2017-06-01血压120/80，药物5mg，体温38.5℃。"},
        "住院费用": {"总费用": 500}, "病案质量信息": {"等级": "甲"},
        "其他诊疗信息": {"诊断符合情况": {"入院与出院": "符合"}, "血型": {"ABO血型": "A"}},
        "出院信息": {"出院诊断": ["示例诊断"]},
    }}
    result, report = cleaner.clean_record(doc)
    text = str(result)
    for value in ["张测试", "李测试", "ABC123456", "13800138000", "住院费用", "病案质量信息", "诊断符合情况", "姓名"]:
        assert value not in text
    for value in ["2017-06-01", "120/80", "5mg", "38.5", "示例诊断"]:
        assert value in text
    assert result["患者基本信息"] == {"性别": "男", "年龄": "50岁"}
    assert report["automated_checks_passed"]


def test_unknown_labelled_identity_and_contact_patterns():
    root = {"病史信息": {"现病史": "姓名：王示例；联系人：赵示例；地址：测试市幸福路12号；电话：13900139000；邮箱 test@example.com。签名：陈示例\n2017年6月1日复查，钾4.2mmol/L。"}}
    cleaned, report = cleaner.clean_record(root)
    text = str(cleaned)
    for secret in ["王示例", "赵示例", "13900139000", "test@example.com", "陈示例", "幸福路"]:
        assert secret not in text
    assert "2017年6月1日" in text and "4.2mmol/L" in text
    assert report["automated_checks_passed"]


def test_default_deny_metadata_and_nested_staff_fields():
    root = {"新增未知区域": {"文本": "private"}, "summary": {"status": "succeeded"},
            "检查检验记录": [{"检查时间": "2017/06/02", "报告医生": "孙示例", "检查结果": "未见示例异常"}],
            "会诊记录": [{"会诊医生": "钱示例", "会诊意见": "继续观察"}]}
    cleaned, report = cleaner.clean_record(root)
    assert set(cleaned) == {"检查检验记录", "会诊记录"}
    assert "孙示例" not in str(cleaned) and "钱示例" not in str(cleaned)
    assert report["automated_checks_passed"]
