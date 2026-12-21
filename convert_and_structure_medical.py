#!/usr/bin/env python3
from __future__ import annotations
import csv, json, random, re
from pathlib import Path
import xlrd

ROOT = Path('/home/zhangyuan/mywork/Medical')
DATA = ROOT / 'data'
XLS = DATA / 'patient_medicalrecord_2017_06.xls'
RAW_CSV = DATA / 'patient_medicalrecord_2017_06.csv'
STRUCT_CSV = DATA / 'patient_medicalrecord_2017_06_sample20_structured.csv'
JSONL = DATA / 'patient_medicalrecord_2017_06_sample20_structured.jsonl'
TXT_DIR = DATA / 'patient_medicalrecord_2017_06_sample20_txt'
MANIFEST = DATA / 'patient_medicalrecord_2017_06_sample20_manifest.json'

ORIGINAL_FIELDS = ['pati_name','pati_age_string','pati_sex','name','patient_id','patient_visit_id','outp_special_name','bz']
CLINICAL_FIELDS = [
    '病例ID','患者ID','就诊ID','记录类型','文书名称','科室','年龄','性别','民族','职业','籍贯省','籍贯市','家庭地址',
    '入院时间','入院科室','主诉','现病史','既往史','体格检查','入院时主要症状及体征','入院诊断',
    '主要化验结果','特殊检验及重要会诊','病理诊断','诊断依据','鉴别诊断','治疗计划与措施',
    '手术/操作名称','手术记录','化疗方案','出院诊断','入院情况及治疗经过','出院情况','出院医嘱',
    '出院时间','住院天数','医师签名','合并症','原始病历文本'
]


def cell_text(v):
    if v is None: return ''
    if isinstance(v, float) and v.is_integer(): return str(int(v))
    return str(v).strip()


def clean(s):
    s = re.sub(r'\s+', ' ', s or '')
    return s.strip(' ,，;；:：') or '未记录'


def first(patterns, text):
    for pattern in patterns:
        m = re.search(pattern, text, re.I | re.S)
        if m and clean(m.group(1)) != '未记录':
            return clean(m.group(1))
    return '未记录'


def section(text, labels, stops=()):
    if isinstance(labels, str): labels = [labels]
    label_re = '|'.join(re.escape(x) for x in labels)
    m = re.search(r'(?:' + label_re + r')\s*[:：,，]?\s*', text, re.I)
    if not m:
        return '未记录'
    tail = text[m.end():]
    if stops:
        stop_re = '|'.join(re.escape(x) + r'\s*[:：,，]?' for x in stops)
        n = re.search(stop_re, tail, re.I)
        if n:
            tail = tail[:n.start()]
    return clean(tail)


def chunks(text, keywords, limit=20):
    found=[]
    for p in re.split(r'(?<=[。；;])|[,，]', text):
        p=clean(p)
        if p != '未记录' and any(k in p for k in keywords):
            found.append(p)
    return '；'.join(dict.fromkeys(found))[:12000] or '未记录'


DATE = r'((?:19|20)\d{2}(?:[-/.]\d{1,2}[-/.]\d{1,2}|年\s*\d{1,2}\s*月\s*\d{1,2}\s*日?))'


def admission_time(text):
    return first([r'(?:入院日期|入院时间)\s*[:：,，]?\s*' + DATE], text)


def discharge_time(text):
    return first([r'出院(?:日期|时间)\s*[:：,，]?\s*' + DATE], text)


def parse_row(row, n):
    body = row['bz']
    sex = {'1':'男','2':'女'}.get(row['pati_sex'], row['pati_sex'] or '未记录')
    age = row['pati_age_string'] or '未记录'
    record_type = first([r'记录类型\s*[:：,，]?\s*([^,，。；]+)'], body)
    if record_type == '未记录': record_type = '住院病历'
    department = first([r'(?:入院科室|科别|科室)\s*[:：,，]?\s*([^,，。；]+)'], body)
    if department == '未记录': department = row['outp_special_name'] or '未记录'
    admission_dept = first([r'入院科室\s*[:：,，]?\s*([^,，。；]+)'], body)
    chief = section(body, '主诉', ['现病史','既往史','个人史','查体','辅助检查','入院诊断'])
    current = section(body, '现病史', ['既往史','个人史','家族史','查体','体格检查','辅助检查','入院诊断'])
    past = section(body, ['既往史','既往病史'], ['个人史','家族史','过敏史','查体','体格检查','辅助检查','入院诊断'])
    physical = section(body, ['查体','体格检查'], ['辅助检查','入院诊断','初步诊断','出院诊断','治疗经过'])
    admission_symptoms = '；'.join(x for x in (chief, physical) if x != '未记录') or current
    admission_dx = section(body, ['入院诊断','初步诊断'], ['入院情况及治疗经过','现病史','既往史','查体','辅助检查','出院诊断','出院情况'])
    discharge_dx = section(body, '出院诊断', ['出院情况','出院医嘱','处理及意见','特殊检查编号','医师签名'])
    admission_course = section(body, ['入院情况及治疗经过','入院情况及诊疗经过'], ['出院诊断','出院情况','出院医嘱','特殊检查编号'])
    discharge_condition = section(body, '出院情况', ['出院医嘱','特殊检查编号','医师签名','第'])
    advice = section(body, ['出院医嘱','处理及意见','处理及建议'], ['特殊检查编号','医师签名','第'])
    fields = {
      '病例ID': f'XLS-2017-06-{n:05d}', '患者ID': row['patient_id'] or '未记录', '就诊ID': row['patient_visit_id'] or '未记录',
      '记录类型': record_type, '文书名称': row['name'] or '未记录', '科室': department,
      '年龄': age, '性别': sex,
      '民族': first([r'民族\s*[:：,，]?\s*([^,，。；]+)'], body),
      '职业': first([r'职业\s*[:：,，]?\s*([^,，。；]+)'], body),
      '籍贯省': first([r'籍贯省\s*[:：,，]?\s*([^,，。；]+)', r'籍贯\s*[:：,，]?\s*([^省市,，。；]+省)'], body),
      '籍贯市': first([r'籍贯市\s*[:：,，]?\s*([^,，。；]+)', r'籍贯\s*[:：,，]?\s*([^,，。；]+市)'], body),
      '家庭地址': first([r'(?:家庭地址|住址|地址)\s*[:：,，]?\s*([^。；;]+)'], body),
      '入院时间': admission_time(body), '入院科室': admission_dept,
      '主诉': chief, '现病史': current, '既往史': past, '体格检查': physical,
      '入院时主要症状及体征': admission_symptoms, '入院诊断': admission_dx,
      '主要化验结果': chunks(body, ['血常规','尿常规','生化','凝血','肌酐','血红蛋白','血小板','钾','葡萄糖','白细胞','检验']),
      '特殊检验及重要会诊': chunks(body, ['心电图','CT','MRI','磁共振','彩超','超声','胸片','X线','会诊','检查诊断']),
      '病理诊断': chunks(body, ['病理诊断','病理回报','病理提示','病理检查','活检病理']),
      '诊断依据': chunks(body, ['诊断依据','依据：','考虑诊断','诊断为']),
      '鉴别诊断': chunks(body, ['鉴别诊断','鉴别：','需与']),
      '治疗计划与措施': chunks(body, ['治疗计划','处理建议','治疗方案','治疗上予','予以','对症支持治疗','抗感染','继续完善']),
      '手术/操作名称': chunks(body, ['手术名称','行腹腔镜','行手术','切除术','置管','穿刺术','操作名称']),
      '手术记录': chunks(body, ['手术经过','术后首次病程','手术记录','麻醉方式','手术顺利']),
      '化疗方案': chunks(body, ['化疗方案','化疗','方案化疗','GP方案','DP方案','DA方案','顺铂','阿糖胞苷']),
      '出院诊断': discharge_dx, '入院情况及治疗经过': admission_course,
      '出院情况': discharge_condition, '出院医嘱': advice,
      '出院时间': discharge_time(body),
      '住院天数': first([r'住院天数\s*[:：,，]?\s*([0-9]+\s*天?)'], body),
      '医师签名': first([r'医师签名\s*[:：,，]?\s*([^,，。；\s]{1,20})', r'签名\s*[:：,，]?\s*([^,，。；\s]{1,20})'], body),
      '合并症': first([r'合并症\s*[:：,，]?\s*([^。；;]+)'], body),
      '原始病历文本': body,
    }
    return fields


def main():
    wb = xlrd.open_workbook(str(XLS), on_demand=True)
    sh = wb.sheet_by_index(0)
    headers = [cell_text(sh.cell_value(0,c)) for c in range(sh.ncols)]
    if headers != ORIGINAL_FIELDS:
        raise SystemExit(f'Unexpected headers: {headers}')
    DATA.mkdir(parents=True, exist_ok=True)
    with RAW_CSV.open('w', encoding='utf-8-sig', newline='') as f:
        w=csv.DictWriter(f, fieldnames=ORIGINAL_FIELDS); w.writeheader()
        for i in range(1, sh.nrows):
            w.writerow(dict(zip(ORIGINAL_FIELDS,[cell_text(sh.cell_value(i,c)) for c in range(sh.ncols)])))
    candidates=[]; seen=set()
    for i in range(1, sh.nrows):
        row=dict(zip(ORIGINAL_FIELDS,[cell_text(sh.cell_value(i,c)) for c in range(sh.ncols)]))
        if not row['bz'] or len(row['bz']) < 500 or (row['patient_id'] and row['patient_id'] in seen): continue
        if row['patient_id']: seen.add(row['patient_id'])
        candidates.append(row)
    random.Random(20261028).shuffle(candidates)
    selected=candidates[:20]
    structured=[]
    for n,row in enumerate(selected,1):
        f=parse_row(row,n)
        f['原始字段_json']=json.dumps(row,ensure_ascii=False,separators=(',',':'))
        f['内容切分字段_json']=json.dumps({k:f[k] for k in CLINICAL_FIELDS},ensure_ascii=False,separators=(',',':'))
        f['标签文本']='\n'.join(f'【{k}】{f[k]}' for k in CLINICAL_FIELDS)
        structured.append(f)
    out_fields=CLINICAL_FIELDS+['原始字段_json','内容切分字段_json','标签文本']
    with STRUCT_CSV.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=out_fields); w.writeheader(); w.writerows(structured)
    with JSONL.open('w',encoding='utf-8') as f:
        for row in structured: f.write(json.dumps(row,ensure_ascii=False)+'\n')
    TXT_DIR.mkdir(exist_ok=True)
    for n,row in enumerate(structured,1): (TXT_DIR/f'case_{n:03d}.txt').write_text(row['标签文本']+'\n',encoding='utf-8')
    MANIFEST.write_text(json.dumps({'source_xls':str(XLS),'raw_csv':str(RAW_CSV),'count':20,'original_fields':ORIGINAL_FIELDS,'clinical_fields':CLINICAL_FIELDS,'rule':'按patient_id去重，bz长度>=500，固定随机种子20261028'},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    wb.release_resources()
    print(json.dumps({'raw_csv':str(RAW_CSV),'structured_csv':str(STRUCT_CSV),'jsonl':str(JSONL),'txt_dir':str(TXT_DIR),'count':20,'fields':len(CLINICAL_FIELDS)},ensure_ascii=False))

if __name__=='__main__': main()
