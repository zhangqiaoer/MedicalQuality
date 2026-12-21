from pathlib import Path
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from .schemas import CaseRequest, QCResponse, DiagnosisOnlyResponse, HealthResponse, PreparationResponse
from .llm import OpenAIClient, LLMError
from .knowledge import KnowledgeStore
from .service import MedicalRecordQC

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env", override=False)
app = FastAPI(title="Clinical Evidence QC", version="0.3.0")

def get_service():
    return MedicalRecordQC(OpenAIClient(), KnowledgeStore(ROOT / "data/guidelines"))

@app.get("/health", response_model=HealthResponse)
def health():
    client = OpenAIClient()
    return HealthResponse(llm_configured=client.configured, external_llm_enabled=client.enabled)

@app.post("/qc/medical-record", response_model=QCResponse, response_model_exclude_none=True)
def medical_record_qc(case: CaseRequest, service: MedicalRecordQC = Depends(get_service)):
    try:
        return service.run(case)
    except LLMError:
        raise HTTPException(status_code=503, detail="临床信息抽取失败或模型未配置/未授权，未生成质控结论。") from None

@app.post("/qc/diagnosis", response_model=DiagnosisOnlyResponse, response_model_exclude_none=True)
def diagnosis_qc(case: CaseRequest, service: MedicalRecordQC = Depends(get_service)):
    try:
        return service.run_diagnoses(case)
    except LLMError:
        raise HTTPException(status_code=503, detail="临床信息抽取失败或模型未配置/未授权，未生成质控结论。") from None

@app.post("/qc/surgery", response_model=QCResponse, response_model_exclude_none=True)
def surgery_qc(case: CaseRequest, service: MedicalRecordQC = Depends(get_service)):
    try:
        return service.run(case, include_types={"surgery"})
    except LLMError:
        raise HTTPException(status_code=503, detail="手术证据评价失败或模型不可用，未生成可靠结论。") from None

@app.post("/qc/medication", response_model=QCResponse, response_model_exclude_none=True)
def medication_qc(case: CaseRequest, service: MedicalRecordQC = Depends(get_service)):
    try:
        return service.run(case, include_types={"medication"})
    except LLMError:
        raise HTTPException(status_code=503, detail="药品证据评价失败或模型不可用，未生成可靠结论。") from None

@app.post("/qc/internal-consistency", response_model=PreparationResponse)
def internal_consistency(case: CaseRequest):
    if case.structured_input is None and case.structured_result is None:
        raise HTTPException(status_code=422, detail="P0检查需要结构化输入")
    try:
        safe, audit, report = MedicalRecordQC.prepare(case)
        return PreparationResponse(case_id=case.case_id, structured_result=safe.structured_result, cleaning_summary=audit, consistency_report=report)
    except LLMError:
        raise HTTPException(status_code=422, detail="结构化输入无法识别或隐私核验未通过") from None
