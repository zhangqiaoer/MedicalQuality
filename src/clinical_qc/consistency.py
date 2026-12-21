"""Deterministic P0 checks on cleaned structured input; no clinical inference."""
from __future__ import annotations
from collections import Counter
from datetime import datetime
import re
import unicodedata

def nonempty(v):
    return v is not None and str(v).strip() not in {"", "未知", "未记录", "未提供", "无"}

def parse_datetime(v):
    s = str(v or "").strip()
    m = re.search(r"(\d{4})[年/.-](\d{1,2})[月/.-](\d{1,2})(?:日)?(?:[ T]*(\d{1,2})[:时](\d{1,2})(?:分)?(?:[:：](\d{1,2}))?)?", s)
    if not m: return None
    try: return datetime(*[int(x or 0) for x in m.groups()])
    except ValueError: return None

def precise(v):
    return bool(re.search(r"\d{1,2}[:时]\d{1,2}", str(v or "")))

def earlier(a, b):
    x, y = parse_datetime(a), parse_datetime(b)
    if not x or not y: return False
    return x < y if precise(a) and precise(b) else x.date() < y.date()

def records(v, prefix):
    if isinstance(v, list):
        for i, x in enumerate(v):
            if isinstance(x, dict): yield x, f"{prefix}[{i}]"
    elif isinstance(v, dict): yield v, prefix

def finding(rule, severity, category, message, paths, details=None):
    return {"rule_id": rule, "severity": severity, "category": category,
            "description": message, "source_paths": paths, "details": details or {},
            "medical_judgement": False}

def time_checks(sr):
    findings, ranges = [], []
    hosp = sr.get("住院信息") or {}
    a, d = hosp.get("入院时间"), hosp.get("出院时间")
    if earlier(d, a):
        findings.append(finding("T-001", "high", "时间顺序", "出院时间早于入院时间。", ["住院信息.入院时间", "住院信息.出院时间"]))
    ad, dd = parse_datetime(a), parse_datetime(d)
    if ad and dd and not earlier(d,a) and nonempty(hosp.get("实际住院天数")):
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:天|日)?\s*", str(hosp["实际住院天数"]))
        if m and float(m[1]) not in {(dd.date()-ad.date()).days, (dd.date()-ad.date()).days+1}:
            findings.append(finding("T-002","info","住院天数","实际住院天数与日期差及包含首尾日口径均不同，需复核；不直接判错。",
                ["住院信息.实际住院天数","住院信息.入院时间","住院信息.出院时间"],
                {"stated_days":float(m[1]),"calendar_days":(dd.date()-ad.date()).days}))
    def classify(value, path):
        if not parse_datetime(value): return
        scope = "unknown" if not (ad and dd) or earlier(d,a) else "before_admission" if earlier(value,a) else "after_discharge" if earlier(d,value) else "during_encounter" if ad and dd and not earlier(d,a) else "unknown"
        ranges.append({"source_path":path,"temporal_scope":scope})
        if scope in {"before_admission","after_discharge"}:
            findings.append(finding("T-005" if scope=="before_admission" else "T-006","info","时间范围",
                "早于入院，作为入院前/可能既往资料标记，不直接判错。" if scope=="before_admission" else
                "晚于出院，需核对报告延迟、补记或随访，不直接判错。",
                [path,"住院信息.入院时间","住院信息.出院时间"],{"temporal_scope":scope}))
    for rec,path in records(sr.get("检查检验记录"),"检查检验记录"):
        for first,last,rid in [("申请时间","检查时间","T-003"),("检查时间","报告时间","T-004"),("申请时间","报告时间","T-011")]:
            if earlier(rec.get(last),rec.get(first)):
                findings.append(finding(rid,"medium","时间顺序",f"{last}早于{first}。",
                    [f"{path}.{first}",f"{path}.{last}"]))
        for key in ["申请时间","检查时间","报告时间"]: classify(rec.get(key),f"{path}.{key}")
    for section in ["病程记录","查房记录"]:
        for rec,path in records(sr.get(section),section):
            key=next((k for k in ["记录时间","查房时间"] if nonempty(rec.get(k))),None)
            if key: classify(rec[key],f"{path}.{key}")
    return findings,ranges

def current_segments(sr):
    hosp=sr.get("住院信息") or {}
    for section, fields in {
        "病史信息":["主诉","现病史"], "病程记录":["病情描述","诊疗分析","处理意见"],
        "查房记录":["患者病情","病情描述","诊断分析","查房意见","查房内容"],
    }.items():
        for rec,path in records(sr.get(section),section):
            stamp=rec.get("记录时间") or rec.get("查房时间")
            if stamp and (earlier(stamp,hosp.get("入院时间")) or earlier(hosp.get("出院时间"),stamp)): continue
            for key in fields:
                if isinstance(rec.get(key),str):
                    for clause in re.split(r"[。；;\n]",rec[key]):
                        if re.search(r"既往|当时|年前|年时|岁时|手术时|出生时|家族|父亲|母亲|丈夫|妻子|儿子|女儿",clause): continue
                        admission = parse_datetime(hosp.get("入院时间"))
                        years = [int(y) for y in re.findall(r"((?:19|20)\d{2})年", clause)]
                        if admission and any(y < admission.year for y in years): continue
                        dates=[parse_datetime(x[0]) for x in re.finditer(r"\d{4}[年/.-]\d{1,2}[月/.-]\d{1,2}日?",clause)]
                        if any(x and hosp.get("入院时间") and earlier(x.strftime("%Y-%m-%d"),hosp["入院时间"]) for x in dates): continue
                        yield clause,f"{path}.{key}",stamp

def basic_checks(sr):
    out=[]
    patient=sr.get("患者基本信息") or {}
    sex=str(patient.get("性别","")).strip()
    age=re.fullmatch(r"\s*(\d{1,3})\s*岁\s*",str(patient.get("年龄","")))
    for clause,path,stamp in current_segments(sr):
        # Restrict to explicit patient demographics, not family members or anatomy.
        sexes=re.findall(r"(?:患者|病人|性别)\s*[:：,，]?\s*([男女])(?:性|[，,\s]|$)|(?:^|[，,])\s*([男女])\s*[，,]\s*\d{1,3}\s*岁",clause)
        for match in sexes:
            observed=next((x for x in match if x),"")
            if sex in {"男","女"} and observed and observed!=sex:
                out.append(finding("B-001","medium","基本信息一致性","本次叙事明确性别与结构化性别不同，需核对。",
                    ["患者基本信息.性别",path],{"structured_sex":sex,"narrative_sex":observed}))
        ages=re.findall(r"(?:患者|病人|年龄|现年)\s*[:：,，]?\s*(?:[男女](?:性)?\s*[，,]?\s*)?(\d{1,3})\s*岁|(?:^|[，,])\s*[男女]\s*[，,]\s*(\d{1,3})\s*岁",clause)
        if age:
            for match in ages:
                observed=next((x for x in match if x),None)
                if observed and int(observed)!=int(age[1]):
                    start, at = parse_datetime((sr.get("住院信息") or {}).get("入院时间")), parse_datetime(stamp)
                    if int(observed)==int(age[1])+1 and start and at and 30 <= (at-start).days <= 366:
                        continue
                    out.append(finding("B-002","info","年龄时点复核","明确年龄数字不同；年龄计算时点或跨生日可能不同，不直接认定冲突。",
                        ["患者基本信息.年龄",path],{"structured_age_years":int(age[1]),"narrative_age_years":int(observed),
                        "record_time":stamp,"comparison_basis":"当前就诊候选叙事；计算时点未完全确定"}))
    return out

def normalize_diagnosis(value):
    s=unicodedata.normalize("NFKC",str(value or "")).strip().casefold()
    s=re.sub(r"^\s*(?:(?:主要|其他|出院)?诊断\s*[:：]\s*)?(?:\d+[、.．)）]\s*)?","",s)
    # Keep parenthetical disease subtype, staging, laterality and uncertainty.
    return re.sub(r"[\s，,。；;：:、()（）\[\]【】]+","",s)

def diagnosis_names(v):
    if isinstance(v,list):
        return [n for item in v for n in diagnosis_names(item)]
    if isinstance(v,dict): return diagnosis_names(v.get("诊断名称"))
    if not nonempty(v): return []
    return [s.strip() for s in re.split(r"[\n；;]+",str(v)) if s.strip()]

def discharge_checks(sr):
    info=sr.get("诊断信息") or {}
    left=diagnosis_names(info.get("出院主要诊断"))+diagnosis_names(info.get("出院其他诊断"))
    right=diagnosis_names((sr.get("出院信息") or {}).get("出院诊断"))
    if not left or not right:
        return []  # Completeness belongs to the upstream service.
    l={normalize_diagnosis(n) for n in left};r={normalize_diagnosis(n) for n in right}
    if l==r:return []
    return [finding("E-002","info","出院诊断字段一致性","标准化后的出院诊断集合不同；仅提示字段差异，名称变体需人工复核。",
        ["诊断信息.出院主要诊断","诊断信息.出院其他诊断","出院信息.出院诊断"],
        {"missing_from_discharge":[n for n in left if normalize_diagnosis(n) not in r],
         "extra_in_discharge":[n for n in right if normalize_diagnosis(n) not in l],
         "normalization":"统一宽窄字符、大小写、空白、序号和展示标点；保留分型分期、侧别和疑似等文字，不做医学同义推断"})]

def detect_record_class(sr):
    label=str(sr.get("病历类型") or "").strip().lower()
    flags=[]
    for kind, words in [("inpatient",("住院","出院记录","入院记录","inpatient")),
                        ("outpatient",("门诊","outpatient")),("emergency",("急诊","emergency"))]:
        if any(w in label for w in words):flags.append(kind)
    if len(flags)==1:return flags[0],["病历类型"]
    if flags:return "unknown",["病历类型存在多种就诊类型，未套用住院专属规则"]
    hosp=sr.get("住院信息") or {}
    if isinstance(hosp,dict) and parse_datetime(hosp.get("入院时间")) and parse_datetime(hosp.get("出院时间")):
        return "inpatient",["住院信息.入院时间","住院信息.出院时间"]
    return "unknown",["无明确就诊类型或完整住院时间依据"]


def extended_time_checks(sr):
    out,scopes=[],[]
    hosp=sr.get("住院信息") or {};a=hosp.get("入院时间");d=hosp.get("出院时间")
    valid=bool(parse_datetime(a) and parse_datetime(d) and not earlier(d,a))
    def window(value,path,exception=False):
        if not parse_datetime(value):return
        scope="unknown" if not valid else "before_admission" if earlier(value,a) else "after_discharge" if earlier(d,value) else "during_encounter"
        scopes.append({"source_path":path,"temporal_scope":scope})
        if scope in {"before_admission","after_discharge"} and not exception:
            out.append(finding("T-005" if scope=="before_admission" else "T-006","info","时间范围",
                "记录位于住院时间窗外，需核对既往资料、补记或出院后安排，不直接判错。",[path,"住院信息.入院时间","住院信息.出院时间"]))
    for rec,path in records(sr.get("用药记录"),"用药记录"):
        if earlier(rec.get("结束时间"),rec.get("开始时间")):
            out.append(finding("T-007","high","时间顺序","用药结束时间早于开始时间。",[path+".开始时间",path+".结束时间"]))
        discharge=any(w in str(rec.get("用药状态") or "") for w in ("出院带药","出院医嘱"))
        for key in ("开始时间","结束时间"):
            window(rec.get(key),path+"."+key,discharge and earlier(d,rec.get(key)))
    for section,keys in [("手术及操作记录",("手术及操作日期","手术日期","手术时间","操作时间","开始时间","结束时间")),
                         ("会诊记录",("会诊时间",)),("护理记录",("记录时间","护理时间"))]:
        for rec,path in records(sr.get(section),section):
            history=str(rec.get("事件状态") or rec.get("手术状态") or "") in {"既往","历史手术"}
            for key in keys:window(rec.get(key),path+"."+key,history)
            if section=="手术及操作记录" and earlier(rec.get("结束时间"),rec.get("开始时间")):
                out.append(finding("T-008","high","时间顺序","操作结束时间早于开始时间。",[path+".开始时间",path+".结束时间"]))
    transfers=[]
    for rec,path in records(hosp.get("转科记录"),"住院信息.转科记录"):
        key=next((k for k in ("转科时间","转入时间") if parse_datetime(rec.get(k))),None)
        if key:
            window(rec[key],path+"."+key)
            transfers.append((rec,path,key))
    for prev,cur in zip(transfers,transfers[1:]):
        if earlier(cur[0][cur[2]],prev[0][prev[2]]):
            out.append(finding("T-012","info","转科顺序","转科条目未按时间排序，仅提示数据排列，不认定业务时间错误。",[prev[1]+"."+prev[2],cur[1]+"."+cur[2]]))
    if transfers and len(transfers)==len(list(records(hosp.get("转科记录"),"住院信息.转科记录"))):
        latest=max(parse_datetime(x[0][x[2]]) for x in transfers)
        last=[x for x in transfers if parse_datetime(x[0][x[2]])==latest]
        if len(last)==1:
            rec,path,key=last[0]
            depkey=next((k for k in ("转入科室","转入科室名称","目标科室") if nonempty(rec.get(k))),None)
            if depkey and nonempty(hosp.get("出院科室")) and str(rec[depkey]).strip()!=str(hosp["出院科室"]).strip():
                out.append(finding("T-013","info","科室衔接","末次转入科室与出院科室名称不同，需核对科室别名及记录口径。",[path+"."+depkey,"住院信息.出院科室"]))
    return out,scopes


def homepage_checks(sr):
    out=[];other=sr.get("其他诊疗信息") or {};dis=sr.get("出院信息") or {}
    rescue=other.get("抢救情况") or {}
    def count(v):
        m=re.fullmatch(r"\s*(\d+)\s*(?:次)?\s*",str(v))
        return int(m[1]) if m else None
    total,success=count(rescue.get("抢救次数")),count(rescue.get("抢救成功次数"))
    if total is not None and success is not None and success>total:
        out.append(finding("F-001","high","首页交叉逻辑","抢救成功次数大于抢救次数。",["其他诊疗信息.抢救情况.抢救次数","其他诊疗信息.抢救情况.抢救成功次数"]))
    death=str(dis.get("离院方式") or "").strip() in {"死亡","5","5.死亡","5、死亡"}
    if death and str(dis.get("是否有出院31天内再住院计划") or "").strip() in {"是","有"}:
        out.append(finding("F-002","high","首页交叉逻辑","离院方式为死亡，同时记录有出院后再住院计划，需核对是否为未更新的旧计划。",["出院信息.离院方式","出院信息.是否有出院31天内再住院计划"]))
    # Only exact overall outcomes; principal-diagnosis improvement does not imply survival.
    if death and str(dis.get("出院情况") or "").strip() in {"治愈出院","好转出院","存活出院"}:
        out.append(finding("F-003","high","首页交叉逻辑","死亡离院与明确的总体出院状态冲突。",["出院信息.离院方式","出院信息.出院情况"]))
    if str(dis.get("离院方式") or "").strip() in {"医嘱离院","医嘱转院","非医嘱离院"} and str(other.get("死亡患者尸检") or "").strip() in {"是","已尸检"}:
        out.append(finding("F-004","info","首页交叉逻辑","非死亡离院与已尸检标记并存，需核对信息时点。",["出院信息.离院方式","其他诊疗信息.死亡患者尸检"]))
    # Diagnosis presence alone does not establish certainty at admission. No F rule for that.
    return out


def demographic_checks(sr):
    out=[];patient=sr.get("患者基本信息") or {};history=sr.get("病史信息") or {}
    menstrual=str(history.get("月经史") or "").strip()
    if patient.get("性别")=="男" and re.search(r"初潮(?:年龄)?[：: ]*\d+|末次月经[：: ]*(?:19|20)\d{2}|月经周期[：: ]*\d+",menstrual) and not re.search(r"母亲|妻子|家族|否认|不适用",menstrual):
        out.append(finding("B-003","info","人口学适配","结构化性别为男，但月经史存在明确月经事件，需核对患者身份和记录背景。",["患者基本信息.性别","病史信息.月经史"]))
    age=re.fullmatch(r"\s*(\d+)\s*岁\s*",str(patient.get("年龄") or ""))
    months=str(patient.get("不足一周岁年龄（月）") or "").strip()
    if age and int(age[1])>=1 and re.fullmatch(r"\d+(?:\.\d+)?",months) and float(months)>0:
        out.append(finding("B-004","info","人口学适配","周岁年龄与不足一周岁月龄字段同时有值，需核对字段适用性。",["患者基本信息.年龄","患者基本信息.不足一周岁年龄（月）"]))
    # Birth weight can be historical information, not an age contradiction.
    return out


def check_p0(sr):
    kind,basis=detect_record_class(sr)
    issues=basic_checks(sr)+demographic_checks(sr);ranges=[]
    skipped=[]
    if kind=="inpatient":
        temporal,ranges=time_checks(sr)
        extra,scopes=extended_time_checks(sr)
        issues+=temporal+extra+discharge_checks(sr)+homepage_checks(sr)
        ranges+=scopes
    else:
        skipped=["住院时间窗","病案首页交叉逻辑","出院诊断字段比较"]
    unique=[];seen=set()
    for item in issues:
        key=(item["rule_id"],tuple(item["source_paths"]),str(item["details"]))
        if key not in seen:seen.add(key);unique.append(item)
    return {"scope":"P0","status":"completed","record_class":kind,"classification_basis":basis,
        "skipped_rule_groups":skipped,"total_issues":len(unique),
        "severity_counts":dict(Counter(i["severity"] for i in unique)),
        "issues":unique,"record_temporal_scopes":ranges}
