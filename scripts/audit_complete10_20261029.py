import csv,json,os
from pathlib import Path
ROOT=Path('/home/zhangyuan/mywork/Medical/data/workflow_structured_complete10_20261029')
os.umask(0o077)
def get(d,*keys):
 for k in keys:
  if not isinstance(d,dict):return None
  d=d.get(k)
 return d
def filled(v):
 if isinstance(v,dict):return any(filled(x) for x in v.values())
 if isinstance(v,list):return any(filled(x) for x in v)
 return v is not None and str(v).strip() not in ('','未记录','未知','未提供')
FIELDS={'主诉':('病史信息','主诉'),'现病史':('病史信息','现病史'),'既往史':('病史信息','既往史'),'体格检查':('体格检查',),'入院时间':('住院信息','入院时间'),'出院时间':('住院信息','出院时间'),'诊断信息':('诊断信息',),'检查检验记录':('检查检验记录',),'用药记录':('用药记录',),'手术及操作记录':('手术及操作记录',),'病程记录':('病程记录',),'查房记录':('查房记录',),'出院诊断':('出院信息','出院诊断'),'诊疗经过':('出院信息','诊疗经过'),'出院情况':('出院信息','出院情况'),'出院医嘱':('出院信息','出院医嘱')}
results=[];combined=[]
for p in sorted((ROOT/'results').glob('*.json')):
 d=json.loads(p.read_text());s=d.get('structured_result');meta=d['summary']
 checks={name:filled(get(s,*path)) for name,path in FIELDS.items()}
 row={'case_id':meta['case_id'],'http_status':meta.get('http_status'),'workflow_status':meta.get('workflow_status'),'source_chars':meta['source_chars'],'elapsed_seconds':meta['elapsed_seconds'],'structured_is_object':isinstance(s,dict),'populated_fields':sum(checks.values()),**checks,**meta.get('record_counts',{})}
 # Keep booleans and list lengths under distinct names.
 row.update({name+'_非空':flag for name,flag in checks.items()})
 results.append(row);combined.append({'case_id':meta['case_id'],'structured_result':s})
with (ROOT/'structured_results.jsonl').open('w',encoding='utf-8') as f:
 for row in combined:f.write(json.dumps(row,ensure_ascii=False)+'\n')
if results:
 with (ROOT/'quality_summary.csv').open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(results[0]));w.writeheader();w.writerows(results)
summary={'count':len(results),'http200':sum(x['http_status']==200 for x in results),'succeeded':sum(x['workflow_status']=='succeeded' and x['structured_is_object'] for x in results),'field_coverage':{name:sum(x.get(name+'_非空',False) for x in results) for name in FIELDS},'notes':['非空字段不代表语义正确；须人工复核。','原文出现章节标记但输出为空的字段应列为复核候选，不能直接断定漏提。','未通过不相关的质控适配器校验，不修改质控功能。']}
(ROOT/'quality_report.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
readme='''# 较完整住院病历结构化样例（10条）

## 文件组织

- source_records/：原始CSV行及完整bz文本，未截断、未脱敏。
- results/：与既有批量结果同组织形式，每例包含 summary、input_metadata、workflow_response、structured_result。
- selection_manifest.json：CSV记录序号、来源散列、筛选依据与病例关联。
- run_manifest.json：调用状态、耗时、结果统计。
- structured_results.jsonl：case_id + structured_result，便于下游直接读取。
- quality_summary.csv / quality_report.json：字段覆盖及条目数。

## 选择策略

从 patient_medicalrecord_2017_06.csv 读取，患者去重，排除已有20例患者；原文长度2500—22000字符。要求主诉、现病史、既往史、体格检查、检查、出院诊断、出院医嘱、诊疗经过标记均存在；按14组章节覆盖排序，再优先约1万字符病例并尽量保留科室多样性。本批10条均覆盖14组标记。这是完整度启发式筛选，不能保证临床内容完整或彼此一致；出现手术/用药模板不代表已实际实施。

## 使用方式

读取 results/任一JSON 的 structured_result，或逐行读取 structured_results.jsonl。保持原上游输出，不用人工规则覆盖接口结果。患者身份和临床资料按既有授权不脱敏发送到指定工作流；接口使用HTTP，文件仅供受控环境使用，不提交版本库、不转发。

## 质量边界

只调用已有住院病历结构化接口，不改临床质控业务代码。HTTP200、succeeded和合法JSON仅证明请求及格式成功，不代表完整提取或医学准确。字段缺失可能来自原文缺项、章节模板或抽取遗漏；本次报告记录缺项候选，不自动编造补齐。非空数组和数值单位仍需人工核对。
'''
(ROOT/'README.md').write_text(readme,encoding='utf-8')
print(json.dumps(summary,ensure_ascii=False))
