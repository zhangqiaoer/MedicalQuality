"""Local-only minimisation of structured medical records before model submission."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re

# Default deny: new top-level sections need explicit review before model export.
SECTIONS = {
    "病历类型", "患者基本信息", "住院信息", "病史信息", "体格检查", "诊断信息",
    "检查检验记录", "用药记录", "手术及操作记录", "病程记录", "查房记录",
    "会诊记录", "护理记录", "其他诊疗信息", "出院信息",
}
PATIENT_FIELDS = {"性别", "年龄", "不足一周岁年龄（月）", "新生儿出生体重（克）", "新生儿入院体重（克）"}
DROP_SECTIONS = {"医疗机构信息", "医务人员信息", "住院费用", "病案质量信息", "诊断符合情况"}
SENSITIVE_KEY = re.compile(
    r"姓名|身份证|证件|电话|手机|地址|住址|邮编|联系人|联系方式|工作单位|"
    r"病案号|患者ID|患者编号|就诊ID|就诊号|住院号|门诊号|健康卡|医保卡|"
    r"patient_?id|visit_?id|case_?no|serial_?number|"
    r"术者|第一助手|第二助手|麻醉医师|记录医生|查房医生|会诊医生|报告医生|检查医生|申请医生|审核医生|"
    r"主治医师|住院医师|主任医师|责任护士|编码员|医师签名|医生签名|"
    r"医疗机构|组织机构|付费方式|机构代码|医院编码|科室编码|病房|床位|病床",
    re.I,
)
EMPTY = {"", "无", "未知", "不详", "未记录", "未提供", "未填写", "null", "none", "-", "/", "已脱敏"}
DATE = re.compile(r"(?<!\d)(?:19|20)\d{2}(?:年\d{1,2}月\d{1,2}日|[-/.]\d{1,2}[-/.]\d{1,2})(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?")
MARK = "[身份信息已移除]"
# Labelled spans end at common separators. Avoid general numeric masking.
LABEL = re.compile(
    r"(?P<label>患者姓名|病人姓名|姓名|联系人姓名|联系人|联系电话|联系地址|"
    r"现住址|家庭住址|户口地址|户籍地址|工作单位及地址|工作单位|详细地址|"
    r"身份证号码|身份证号|身份证|证件号码|联系电话|电话|手机|"
    r"病案号|住院号|门诊号|就诊号|患者ID|就诊ID|"
    r"术者|第一助手|第二助手|麻醉医师|记录医生|查房医生|会诊医生|主管医生|主治医师|住院医师|"
    r"主任医师|责任护士|医师签名|医生签名)"
    r"(?P<sep>\s*[:：=]\s*)(?P<value>[^\n\r，,；;。<>]{1,100})"
)
PHONE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)|(?<!\d)0\d{2,3}[- ]\d{7,8}(?!\d)")
IDENTITY = re.compile(r"(?<![\d.])\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ADDRESS = re.compile(r"[\u4e00-\u9fff]{2,12}(?:省|自治区|市)[\u4e00-\u9fff0-9]{1,30}(?:路|街|巷|弄|村)[\u4e00-\u9fff0-9-]{0,15}(?:号|室)")
STAFF = re.compile(r"(?:记录医师|记录医生|经治医师|主治医师|住院医师|审核医师|签名|签字)\s*[:：]?\s*[\u4e00-\u9fff]{2,4}(?=[\s，,；;。/]|$)")


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


def sensitive_values(value, forced=False):
    """Collect identifiers before dropping fields; mappings stay in memory only."""
    found = set()
    if isinstance(value, dict):
        for key, child in value.items():
            sensitive = forced or bool(SENSITIVE_KEY.search(key)) or key in {"医务人员信息", "医疗机构信息"}
            found.update(sensitive_values(child, sensitive))
    elif isinstance(value, list):
        for child in value:
            found.update(sensitive_values(child, forced))
    elif forced and isinstance(value, (str, int)):
        text = str(value).strip()
        if len(text) >= 2 and text.lower() not in EMPTY and not text.startswith("["):
            found.add(text)
    return found


def project(root):
    def visit(value, path=()):
        if isinstance(value, dict):
            result = {}
            for key, child in value.items():
                if key in DROP_SECTIONS or SENSITIVE_KEY.search(key):
                    continue
                if not path and key not in SECTIONS:
                    continue
                if path == ("患者基本信息",) and key not in PATIENT_FIELDS:
                    continue
                result[key] = visit(child, path + (key,))
            return result
        if isinstance(value, list):
            return [visit(v, path) for v in value]
        return value
    return visit(root)


def clean_record(document):
    root = document.get("structured_result", document)
    if not isinstance(root, dict):
        raise ValueError("Expected structured_result JSON object")
    before = project(root)
    seeds = sensitive_values(document)
    for text in strings(root):
        for match in LABEL.finditer(text):
            token = match["value"].strip()
            if len(token) >= 2 and token.lower() not in EMPTY and MARK not in token:
                seeds.add(token)
    replacements = Counter()

    def scrub(text):
        # Protect dates from matching known numeric identifiers.
        dates = []
        def protect(m):
            dates.append(m[0])
            return f"⟦DATE_{len(dates)-1}⟧"
        value = DATE.sub(protect, text)
        for token in sorted(seeds, key=len, reverse=True):
            pattern = re.escape(token)
            if token.isdigit():
                pattern = r"(?<!\d)" + pattern + r"(?!\d)"
            value, n = re.subn(pattern, lambda _: MARK, value)
            replacements["known_identity"] += n
        for name, pattern in [("labelled", LABEL), ("phone", PHONE), ("identity", IDENTITY),
                              ("email", EMAIL), ("address", ADDRESS), ("staff_signature", STAFF)]:
            if name == "labelled":
                def replace_label(m):
                    if MARK in m["value"]:
                        return m[0]
                    return m["label"] + m["sep"] + MARK
                value, n = pattern.subn(replace_label, value)
            else:
                value, n = pattern.subn(MARK, value)
            replacements[name] += n
        for i, date in enumerate(dates):
            value = value.replace(f"⟦DATE_{i}⟧", date)
        return value

    def visit(value):
        if isinstance(value, str):
            return scrub(value)
        if isinstance(value, dict):
            # JSON keys can also contain accidentally extracted free text.
            return {scrub(k): visit(v) for k, v in value.items()}
        if isinstance(value, list):
            return [visit(v) for v in value]
        return value
    cleaned = visit(before)
    date_before = Counter(d for s in strings(before) for d in DATE.findall(s))
    date_after = Counter(d for s in strings(cleaned) for d in DATE.findall(s))
    serialized = json.dumps(cleaned, ensure_ascii=False)
    residual_patterns = {name: sum(len(pattern.findall(s)) for s in strings(cleaned))
                         for name, pattern in [("phone", PHONE), ("identity", IDENTITY), ("email", EMAIL), ("address", ADDRESS), ("staff_signature", STAFF)]}
    # Known dates are deliberately retained; never report actual identity values.
    residual_known = sum(bool(re.search((r"(?<!\d)" + re.escape(s) + r"(?!\d)") if s.isdigit() else re.escape(s), serialized))
                         for s in seeds if not DATE.fullmatch(s))
    report = {
        "replacement_counts": dict(replacements), "known_identity_residuals": residual_known,
        "pattern_residuals": residual_patterns, "clinical_dates_preserved": date_before == date_after,
        "retained_date_occurrences": sum(date_after.values()),
        "automated_checks_passed": residual_known == 0 and not any(residual_patterns.values()) and date_before == date_after,
    }
    return cleaned, report

