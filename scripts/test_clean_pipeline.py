"""Exercise ten source records via TestClient, auditing every model payload."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
from contextvars import ContextVar
from fastapi.testclient import TestClient
from clinical_qc.api import app,get_service
from clinical_qc.knowledge import KnowledgeStore
from clinical_qc.llm import OpenAIClient,LLMError
from clinical_qc.privacy import clean_record,sensitive_values,strings,DATE
from clinical_qc.schemas import QCResponse,DiagnosisOnlyResponse
from clinical_qc.service import MedicalRecordQC
from clinical_qc.structured_adapter import unwrap_structured_result

ROOT=Path(__file__).resolve().parents[1]
audit_context=ContextVar("audit_context")
class AuditedClient:
    def __init__(self,live):self.live=live
    def complete(self,task,prompt,payload,schema):
        encoded=json.dumps(payload,ensure_ascii=False)
        def audit(v):
            if isinstance(v,dict):
                assert not ({"content","case_id","summary","workflow_response","input_metadata"} & set(v)), "Forbidden payload field"
                for item in v.values():audit(item)
            elif isinstance(v,list):
                for item in v:audit(item)
        audit(payload)
        for token in audit_context.get()["secrets"]:
            if DATE.fullmatch(token):continue
            if token.isdigit():
                import re
                assert not re.search(r"(?<!\d)"+re.escape(token)+r"(?!\d)",encoded),"Known identifier in payload"
            else:assert token not in encoded,"Known identity in payload"
        audit_context.get()["calls"]+=1
        if audit_context.get().get("capture_dir"):
            file=audit_context.get()["capture_dir"]/f"{audit_context.get()['calls']:03d}_{task}.json"
            body=OpenAIClient().build_request(task,prompt,payload,schema)
            file.write_text(json.dumps(body,ensure_ascii=False,indent=2))
            (file.parent/(file.stem+"_user_input.json")).write_text(json.dumps({"task":task,"input":payload},ensure_ascii=False,indent=2))
        if self.live:return OpenAIClient().complete(task,prompt,payload,schema)
        if task == "extract":return schema()
        if task.endswith("_blocks"):
            return schema(results=[{"target_id":t["target_id"],"qc_status":"unable_to_assess","evidence":[],
                "guideline_ids":[],"missing_information":[],"reason":"Mock流程验证，不作医学判断。","suggestion":"仅测试流程。"} for t in payload["targets"]])
        return schema(qc_status="unable_to_assess",patient_evidence_ids=[],guideline_evidence_ids=[],
                      reason="Mock接口连通性验证，不作医学判断。",suggestion="仅测试流程。")

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--capture-first-case",action="store_true",help="Save first case HTTP request bodies without credentials")
    parser.add_argument("--workers",type=int,default=2)
    parser.add_argument("--endpoint",choices=["diagnosis","medical-record"],default="medical-record")
    args=parser.parse_args()
    os.umask(0o077)
    dest=ROOT/"outputs"/("clean_pipeline_"+datetime.now().strftime("%Y%m%d_%H%M%S")+("_live" if args.live else "_mock"))
    dest.mkdir(parents=True,exist_ok=False,mode=0o700)
    source=ROOT/"data/workflow_structured_complete10_20261029/results"
    files=sorted(source.glob("*.json"));assert len(files)==10
    model=AuditedClient(args.live)
    app.dependency_overrides[get_service]=lambda:MedicalRecordQC(model,KnowledgeStore(ROOT/"data/guidelines"))
    def run(index,path):
        document=json.loads(path.read_text());root=unwrap_structured_result(document)
        capture=None
        if args.capture_first_case and index==1:
            capture=dest/"001_llm_requests";capture.mkdir(mode=0o700)
        audit_context.set({"secrets":sensitive_values(document),"calls":0,"capture_dir":capture})
        request={"case_id":f"PIPELINE-{index:03d}","record_type":"structured_medical_record",
                 "structured_input":document,"content":"RAW-CONTENT-SENTINEL-DO-NOT-SEND"}
        audit_context.get()["secrets"].add(request["content"])
        start=datetime.now()
        with TestClient(app) as client:
            p0=client.post("/qc/internal-consistency",json=request)
            assert p0.status_code==200
            assert audit_context.get()["calls"]==0
            model_request={"case_id":request["case_id"],"record_type":"structured_medical_record","structured_result":p0.json()["structured_result"]}
            (dest/f"{index:03d}_model_request.json").write_text(json.dumps(model_request,ensure_ascii=False,indent=2))
            (dest/f"{index:03d}_prepared.json").write_text(json.dumps(p0.json(),ensure_ascii=False,indent=2))
            response=client.post("/qc/"+args.endpoint,json=request)
        data=response.json()
        (dest/f"{index:03d}_response.json").write_text(json.dumps(data,ensure_ascii=False,indent=2))
        if response.status_code==200:
            (DiagnosisOnlyResponse if args.endpoint=="diagnosis" else QCResponse).model_validate(data)
        statuses=Counter(item["qc_status"] for key in ["diagnosis_results","surgery_results","medication_results"] for item in data.get(key,[]))
        row={"case_id":request["case_id"],"input_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
            "http_status":response.status_code,"model_calls_audited":audit_context.get()["calls"],
            "p0_issues":p0.json()["consistency_report"]["total_issues"],"qc_status_counts":dict(statuses),
            "elapsed_seconds":round((datetime.now()-start).total_seconds(),2),
            "technical_fallbacks":sum("模型评价失败" in item["reason"] for key in ["diagnosis_results","surgery_results","medication_results"] for item in data.get(key,[]))}
        print(json.dumps(row,ensure_ascii=False),flush=True)
        return row
    results=[]
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures=[pool.submit(run,i,p) for i,p in enumerate(files,1)]
            for future in as_completed(futures):results.append(future.result())
    finally:app.dependency_overrides.clear()
    summary={"mode":"live" if args.live else "mock","endpoint":args.endpoint,"count":len(results),
             "http200":sum(x["http_status"]==200 for x in results),"model_payloads_audited":sum(x["model_calls_audited"] for x in results),
             "cases":sorted(results,key=lambda x:x["case_id"])}
    (dest/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps({"output_dir":str(dest),"count":len(results),"http200":summary["http200"]}),flush=True)
    if summary["http200"]!=10:raise SystemExit(2)
if __name__=="__main__":main()
