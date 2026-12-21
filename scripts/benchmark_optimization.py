import json,time,sys
from pathlib import Path
from collections import Counter
from dotenv import load_dotenv
load_dotenv('.env')
from clinical_qc.llm import OpenAIClient
from clinical_qc.service import MedicalRecordQC
from clinical_qc.knowledge import KnowledgeStore
from clinical_qc.schemas import CaseRequest
class Meter:
    def __init__(self):self.client=OpenAIClient();self.stats=[]
    def complete(self,task,prompt,payload,schema):
        req=self.client.build_request(task,prompt,payload,schema)
        n=len(json.dumps(req,ensure_ascii=False)); t=time.monotonic()
        try:
            result=self.client.complete(task,prompt,payload,schema)
            return result
        finally:self.stats.append({'task':task,'request_chars':n,'seconds':round(time.monotonic()-t,2)})
label=sys.argv[1];sample=sys.argv[2] if len(sys.argv)>2 else '001_MODEL-001.json'
root=json.loads((Path('data/model_inputs_clean_complete10_20261030')/sample).read_text())['structured_result']
meter=Meter();service=MedicalRecordQC(meter,KnowledgeStore(Path('data/guidelines')))
t=time.monotonic();r=service.run(CaseRequest(case_id='BENCH',record_type='structured',structured_result=root))
summary={'phase':label,'sample':sample,'seconds':round(time.monotonic()-t,2),'calls':meter.stats}
for kind in ['diagnosis','surgery','medication']:
 items=getattr(r,kind+'_results');summary[kind]=dict(Counter(x.qc_status for x in items))
summary['localization']=dict(Counter(e.localization_status for k in ['diagnosis','surgery','medication'] for item in getattr(r,k+'_results') for e in item.patient_evidence))
summary['fallback_reasons']=[x.reason for k in ['diagnosis','surgery','medication'] for x in getattr(r,k+'_results') if x.qc_status=='unable_to_assess']
Path('outputs/optimization_benchmarks').mkdir(parents=True,exist_ok=True)
(Path('outputs/optimization_benchmarks')/(label+'_'+sample)).write_text(json.dumps(summary,ensure_ascii=False,indent=2))
print(json.dumps(summary,ensure_ascii=False))
