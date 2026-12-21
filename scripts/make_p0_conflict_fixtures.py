"""Generate one P0-conflict fixture per rule from the cleaned samples.

Reads data/model_inputs_clean_complete10_20261030/*.json, applies exactly one
deliberate P0-rule violation per output file, writes data/p0_conflict_tests/.
Original samples are never modified.
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

SRC = Path("data/model_inputs_clean_complete10_20261030")
DST = Path("data/p0_conflict_tests")

def dt(s):
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try: return datetime.strptime(str(s)[:16], fmt)
        except ValueError: pass
    return None

def window(rec):
    h = rec.get("住院信息") or {}
    a, d = dt(h.get("入院时间")), dt(h.get("出院时间"))
    if a and d and d > a: return a, d
    return datetime(2020, 1, 1), datetime(2020, 1, 11)

def ensure_window(rec):
    a, d = window(rec)
    rec.setdefault("住院信息", {})["入院时间"] = a.strftime("%Y-%m-%d %H:%M")
    rec["住院信息"]["出院时间"] = d.strftime("%Y-%m-%d %H:%M")
    return a, d

def m_t001(rec):
    h = rec.setdefault("住院信息", {})
    h["入院时间"], h["出院时间"] = "2020-01-10 10:00", "2020-01-01 10:00"

def m_t002(rec):
    a, d = ensure_window(rec)
    rec["住院信息"]["实际住院天数"] = str((d.date() - a.date()).days + 7)

def m_t003(rec):
    a, _ = ensure_window(rec)
    tests = rec.setdefault("检查检验记录", [])
    if not tests or not isinstance(tests[0], dict): tests.insert(0, {})
    tests[0]["申请时间"] = (a + timedelta(days=2, hours=1)).strftime("%Y-%m-%d %H:%M")
    tests[0]["检查时间"] = (a + timedelta(days=2)).strftime("%Y-%m-%d %H:%M")

def m_t005(rec):
    a, _ = ensure_window(rec)
    meds = rec.setdefault("用药记录", [])
    if not meds or not isinstance(meds[0], dict): meds.insert(0, {"药品名称": "冲突测试药品"})
    meds[0]["用药状态"] = "已执行"
    meds[0]["开始时间"] = (a - timedelta(days=10)).strftime("%Y-%m-%d")
    meds[0]["结束时间"] = a.strftime("%Y-%m-%d")

def m_t007(rec):
    a, _ = ensure_window(rec)
    meds = rec.setdefault("用药记录", [])
    if not meds or not isinstance(meds[0], dict): meds.insert(0, {"药品名称": "冲突测试药品"})
    meds[0]["开始时间"] = (a + timedelta(days=3)).strftime("%Y-%m-%d")
    meds[0]["结束时间"] = (a + timedelta(days=2)).strftime("%Y-%m-%d")

def m_f001(rec):
    rec.setdefault("其他诊疗信息", {}).setdefault("抢救情况", {})
    rec["其他诊疗信息"]["抢救情况"]["抢救次数"] = "1"
    rec["其他诊疗信息"]["抢救情况"]["抢救成功次数"] = "2"

def m_f002(rec):
    dis = rec.setdefault("出院信息", {})
    dis["离院方式"] = "死亡"
    dis["是否有出院31天内再住院计划"] = "是"
    dis["出院情况"] = "抢救无效"  # 避免同时触发 F-003

def m_f003(rec):
    dis = rec.setdefault("出院信息", {})
    dis["离院方式"] = "死亡"
    dis["出院情况"] = "好转出院"
    dis["是否有出院31天内再住院计划"] = "否"  # 避免同时触发 F-002

def m_b003(rec):
    rec.setdefault("患者基本信息", {})["性别"] = "男"
    rec.setdefault("病史信息", {})["月经史"] = "初潮13岁，月经周期28天，末次月经2020年1月1日，未绝经。"

def m_b004(rec):
    p = rec.setdefault("患者基本信息", {})
    p["年龄"] = "1岁"
    p["不足一周岁年龄（月）"] = "6"

MUTATIONS = [
    ("T-001", "出院时间早于入院时间", m_t001),
    ("T-002", "实际住院天数与入出院日期差不符", m_t002),
    ("T-003", "检查时间早于申请时间", m_t003),
    ("T-005", "用药开始时间早于入院时间", m_t005),
    ("T-007", "用药结束时间早于开始时间", m_t007),
    ("F-001", "抢救成功次数大于抢救次数", m_f001),
    ("F-002", "死亡离院但仍有再住院计划", m_f002),
    ("F-003", "死亡离院但出院情况写好转出院", m_f003),
    ("B-003", "性别为男但月经史有明确月经事件", m_b003),
    ("B-004", "周岁年龄与不足一周岁月龄同时有值", m_b004),
]

def main():
    samples = sorted(p for p in SRC.glob("*.json") if p.name[:3].isdigit())
    assert len(samples) >= len(MUTATIONS), f"样例不足：{len(samples)}"
    DST.mkdir(parents=True, exist_ok=True)
    manifest = []
    for i, ((rule, desc, apply_fn), src) in enumerate(zip(MUTATIONS, samples), 1):
        doc = json.loads(src.read_text(encoding="utf-8"))
        rec = doc["structured_result"] if "structured_result" in doc else doc
        apply_fn(rec)
        out = {"case_id": f"CONFLICT-{rule}", "record_type": "structured_inpatient_record",
               "structured_result": rec}
        name = f"C{i:02d}_{rule}.json"
        (DST / name).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        manifest.append({"file": name, "rule_id": rule, "description": desc, "source_sample": src.name})
        print(f"{name}: 预期触发 {rule}（{desc}），基于 {src.name}")
    (DST / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

if __name__ == "__main__":
    main()
