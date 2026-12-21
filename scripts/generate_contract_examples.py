"""Generate synthetic complete requests and illustrative responses; no LLM calls."""
import json
from pathlib import Path
from clinical_qc.block_qc import build_targets, compact_record, resolve_assessment
from clinical_qc.prompts import BLOCK_PROMPTS
from clinical_qc.schemas import BlockAssessments
from clinical_qc.llm import OpenAIClient

record={
 '病历类型':'住院',
 '患者基本信息':{'性别':'女','年龄':'40岁'},
 '住院信息':{'入院时间':'2020-01-01 10:00','出院时间':'2020-01-10 10:00'},
 '病史信息':{'主诉':'乏力一周','过敏史':'既往服用阿莫西林后发生过敏性休克。'},
 '诊断信息':{'出院主要诊断':{'诊断名称':'贫血'}},
 '检查检验记录':[
  {'项目名称':'血常规','报告时间':'2020-01-02 09:00','检查结果':'血红蛋白70g/L，参考范围115—150g/L。'},
  {'项目名称':'结肠镜','检查时间':'2020-01-03 09:00','检查结果':'乙状结肠见一枚带蒂息肉，直径约1.0cm，建议内镜下切除。'}],
 '手术及操作记录':[{'手术及操作名称':'内镜下结肠息肉切除术','手术及操作日期':'2020-01-04 10:00','手术经过':'乙状结肠见带蒂息肉，圈套器圈套电切，标本回收送病理检查。'}],
 '用药记录':[{'药品名称':'阿莫西林胶囊','单次剂量':'0.5g','给药途径':'口服','用药频次':'每日3次','开始时间':'2020-01-03','结束时间':'2020-01-05','用药状态':'已执行'}]
}
examples={
 'diagnosis':dict(qc_status='supported',evidence=[dict(quote='血红蛋白70g/L，参考范围115—150g/L。',relation='supports')],reason='血红蛋白低于病历所列参考范围，支持贫血诊断；不据此推断病因。',suggestion='请结合完整临床资料复核贫血病因。'),
 'surgery':dict(qc_status='supported',evidence=[dict(quote='乙状结肠见一枚带蒂息肉，直径约1.0cm，建议内镜下切除。',relation='supports'),dict(quote='圈套器圈套电切，标本回收送病理检查。',relation='supports')],reason='检查记录提供病灶及切除计划，操作经过支持该次操作已实施。',suggestion='请结合病理结果复核病变性质。'),
 'medication':dict(qc_status='contradicted',evidence=[dict(quote='既往服用阿莫西林后发生过敏性休克。',relation='contradicts'),dict(quote='已执行',relation='context')],reason='明确阿莫西林过敏史与该药已执行记录存在冲突，需要临床复核。',suggestion='请由医师及药师核对过敏史与实际给药记录。')}
out=Path('docs/model_examples');out.mkdir(parents=True,exist_ok=True)
client=OpenAIClient();client.model='qwen3.8-27b';client.max_tokens=32076;client.enable_thinking=False
sections=['# 三类完整模型请求与响应示例\n\n全部为合成数据及人工构造响应，不是实际模型调用结果。request.json 由当前 build_targets/build_request 生成；response.json 通过当前 Schema 校验。三类请求都携带下面同一份完整合成病历，避免示例误示为按类别裁剪病历。\n']
for kind,example in examples.items():
 target=next(t for t in build_targets(record) if t.entity_type==kind)
 payload={'targets':[target.model_dump()|{'guideline_ids':[]}],'clinical_record':compact_record(record),'guidelines':[]}
 request=client.build_request('assess_'+kind+'_blocks',BLOCK_PROMPTS[kind],payload,BlockAssessments)
 response={'results':[{'target_id':target.target_id,**example,'guideline_ids':[],'missing_information':[]}]}
 validated=BlockAssessments.model_validate(response)
 processed=resolve_assessment(target,validated.results[0],record,{},set()).model_dump(exclude_none=True)
 for suffix,obj in [('request',request),('response',response),('processed',processed)]:
  (out/(kind+'.'+suffix+'.json')).write_text(json.dumps(obj,ensure_ascii=False,indent=2))
 sections.append('\n## '+kind+'\n\n### 完整 HTTP 请求体\n\n```json\n'+json.dumps(request,ensure_ascii=False,indent=2)+'\n```\n\n### user.content 解码展示\n\n```json\n'+json.dumps(json.loads(request['messages'][1]['content']),ensure_ascii=False,indent=2)+'\n```\n\n### 合成模型响应\n\n```json\n'+json.dumps(response,ensure_ascii=False,indent=2)+'\n```\n\n### 程序处理后的结果条目\n\n```json\n'+json.dumps(processed,ensure_ascii=False,indent=2)+'\n```\n')
Path('docs/model_examples.md').write_text('\n'.join(sections))
print('Generated three complete request/response/processed example sets; no model calls.')
