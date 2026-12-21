"""Select complete source cases and run existing structuring API; no QC changes."""
import csv, json, os, re, hashlib, time, argparse
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import httpx

ROOT=Path('/home/zhangyuan/mywork/Medical')
SOURCE=ROOT/'data/patient_medicalrecord_2017_06.csv'
OUT=ROOT/'data/workflow_structured_complete10_20261029'
GROUPS={
 'chief_complaint':['主诉'], 'present_illness':['现病史'], 'past_history':['既往史','既往病史'],
 'physical_exam':['体格检查','查体'], 'investigations':['辅助检查','血常规','生化'],
 'admission_diagnosis':['入院诊断','初步诊断'], 'discharge_diagnosis':['出院诊断'],
 'treatment_course':['诊疗经过','治疗经过'], 'discharge_condition':['出院情况'],
 'discharge_advice':['出院医嘱'], 'admission_date':['入院时间','入院日期'],
 'discharge_date':['出院时间','出院日期'], 'medication_details':['Sig','mg','口服','静滴','静脉'],
 'procedure_details':['手术记录','手术经过','操作经过','手术名称及时间'],
}
REQUIRED=['chief_complaint','present_illness','past_history','physical_exam','investigations','discharge_diagnosis','discharge_advice','treatment_course']
def save(path,data):
 with path.open('w',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2)
 path.chmod(0o600)
def populated(x):
 if isinstance(x,dict): return any(populated(v) for v in x.values())
 if isinstance(x,list): return any(populated(v) for v in x)
 return x is not None and str(x).strip() not in ('','未记录','未知','未提供')
def select():
 if OUT.exists():raise RuntimeError('Output exists; refusing to overwrite selection')
 excluded=set()
 for p in (ROOT/'data/workflow_structured_20_raw').glob('*.json'):
  d=json.loads(p.read_text());excluded.add(str(d.get('summary',{}).get('patient_id','')))
 candidates=[]
 with SOURCE.open(encoding='utf-8-sig',newline='') as f:
  reader=csv.DictReader(f); headers=reader.fieldnames
  for line,row in enumerate(reader,2):
   text=row.get('bz',''); patient=row.get('patient_id','')
   if not patient or patient in excluded or not 2500<=len(text)<=22000:continue
   coverage={k:any(w in text for w in words) for k,words in GROUPS.items()}
   if not all(coverage[k] for k in REQUIRED):continue
   score=sum(coverage.values())
   candidates.append((score,len(text),line,coverage,row))
 candidates.sort(key=lambda x:(-x[0],abs(x[1]-10000),x[2]))
 chosen=[];seen=set();dept_counts={}
 # Prefer department diversity; fallback retains coverage rules.
 for cap in (2,10):
  for item in candidates:
   row=item[4];pid=row['patient_id'];dept=row.get('outp_special_name','')
   if pid in seen or dept_counts.get(dept,0)>=cap:continue
   chosen.append(item);seen.add(pid);dept_counts[dept]=dept_counts.get(dept,0)+1
   if len(chosen)==10:break
  if len(chosen)==10:break
 if len(chosen)!=10:raise RuntimeError(f'Only {len(chosen)} eligible records')
 OUT.mkdir(mode=0o700);(OUT/'source_records').mkdir(mode=0o700);(OUT/'results').mkdir(mode=0o700)
 manifest=[]
 for i,(score,length,line,coverage,row) in enumerate(chosen,1):
  cid=f'COMPLETE10-{i:03d}'
  save(OUT/'source_records'/f'{i:03d}.json',{'case_id':cid,'csv_record_number':line,'original_fields':row})
  manifest.append({'index':i,'case_id':cid,'csv_record_number':line,'patient_id':row['patient_id'],'visit_id':row.get('patient_visit_id'), 'source_document':row.get('name'), 'department':row.get('outp_special_name'),'source_chars':length,'section_score':score,'section_coverage':coverage,'sha256':hashlib.sha256(row['bz'].encode()).hexdigest()})
 save(OUT/'selection_manifest.json',{'source':str(SOURCE),'eligible_records':len(candidates),'selection_rules':{'required_section_markers':REQUIRED,'length_bounds':[2500,22000],'exclude_previous20_patients':True,'truncate_source':False,'note':'Marker presence is a screening heuristic, not proof of clinical completeness.'},'records':manifest})
 print(json.dumps({'selected':10,'eligible':len(candidates),'scores':[x['section_score'] for x in manifest],'lengths':[x['source_chars'] for x in manifest],'out':str(OUT)},ensure_ascii=False),flush=True)

def run_one(meta,token):
 i=meta['index'];path=OUT/'results'/f'{i:03d}_{meta["case_id"]}.json'
 if path.exists():
  existing=json.loads(path.read_text())
  if existing.get('summary',{}).get('workflow_status')=='succeeded' and isinstance(existing.get('structured_result'),dict):return existing['summary']
 row=json.loads((OUT/'source_records'/f'{i:03d}.json').read_text())['original_fields']
 start=time.monotonic();summary={**meta};body=None;structured=None
 try:
  response=httpx.post('http://124.74.245.74:34045/v1/workflows/run',headers={'Authorization':'Bearer '+token},json={'inputs':{'inpatient_medical_info':row['bz']},'response_mode':'blocking','user':'complete10-20261029'},timeout=900)
  summary['http_status']=response.status_code
  body=response.json();data=body.get('data',{});summary['workflow_status']=data.get('status');summary['workflow_run_id']=body.get('workflow_run_id')
  output=data.get('outputs',{}).get('text')
  structured=json.loads(output) if isinstance(output,str) else output
  if not isinstance(structured,dict) or not structured:raise ValueError('Output is not a nonempty structured object')
  summary['output_json']=True
  summary['section_populated']={k:populated(v) for k,v in structured.items()}
  summary['record_counts']={k:len(structured.get(k,[])) if isinstance(structured.get(k),list) else None for k in ['检查检验记录','用药记录','手术及操作记录','病程记录','查房记录']}
 except Exception as exc:
  summary['error_type']=type(exc).__name__;summary['output_json']=False
 summary['elapsed_seconds']=round(time.monotonic()-start,3)
 save(path,{'summary':summary,'input_metadata':{'病例ID':meta['case_id'],'患者ID':meta['patient_id'],'就诊ID':meta['visit_id'],'文书名称':meta['source_document'],'科室':meta['department']},'workflow_response':body,'structured_result':structured})
 print(f"{i:02d}/10 status={summary.get('workflow_status')} http={summary.get('http_status')} json={summary.get('output_json')} seconds={summary['elapsed_seconds']}",flush=True)
 return summary

def run():
 token=os.environ.get('WORKFLOW_TOKEN') or input().strip()
 manifest=json.loads((OUT/'selection_manifest.json').read_text());results=[]
 with ThreadPoolExecutor(max_workers=2) as pool:
  futures=[pool.submit(run_one,m,token) for m in manifest['records']]
  for f in as_completed(futures):
   results.append(f.result());save(OUT/'run_manifest.json',{'raw_records_sent_without_deidentification':True,'results':sorted(results,key=lambda x:x['index'])})
 print('DONE',len(results),'success',sum(x.get('workflow_status')=='succeeded' and x.get('output_json') for x in results),flush=True)
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['select','run']);args=parser.parse_args()
 os.umask(0o077)
 select() if args.mode=='select' else run()
