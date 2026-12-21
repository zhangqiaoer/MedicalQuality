from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

QCStatus = Literal["supported", "contradicted", "insufficient_evidence", "unable_to_assess"]
TemporalScope = Literal["current_encounter", "historical", "planned", "unknown"]
Polarity = Literal["positive", "negative", "uncertain", "unknown"]
EvidenceCategory = Literal["symptom", "sign", "test", "imaging", "pathology", "medication", "history", "allergy", "procedure", "other"]
DiagnosisRole = Literal["outpatient", "admission", "discharge_principal", "discharge_other", "pathology", "progress_note", "history", "unknown"]
DiagnosisStatus = Literal["confirmed", "suspected", "pending", "excluded", "historical", "unknown"]
ProcedureType = Literal["surgery", "procedure", "examination", "radiotherapy", "chemotherapy", "other"]
EvaluationScope = Literal["current_encounter", "out_of_current_encounter", "unknown"]

class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

class CaseRequest(Model):
    case_id: str = Field(min_length=1, max_length=200)
    record_type: str = Field(min_length=1, max_length=100)
    content: str = Field(default="", max_length=100000)
    structured_result: dict | None = None
    structured_input: dict | None = None

    @model_validator(mode="after")
    def validate_input(self):
        if self.structured_input is not None and self.structured_result is not None:
            raise ValueError("Provide only one structured input")
        if self.structured_input is None and self.structured_result is None and not self.content.strip():
            raise ValueError("Provide clinical text or structured input")
        return self

class PatientEvidence(Model):
    evidence_id: int | None = Field(default=None, ge=0)
    source_path: str | None = None
    source_section: str | None = None
    quote: str = Field(min_length=1)
    event_time: str | None = None
    record_time: str | None = None
    temporal_scope: TemporalScope = "unknown"
    polarity: Polarity = "unknown"
    category: EvidenceCategory = "other"
    value: str | None = None
    unit: str | None = None
    certainty: str | None = None

class Diagnosis(Model):
    name: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    diagnosis_role: DiagnosisRole = "unknown"
    diagnosis_status: DiagnosisStatus = "unknown"
    diagnosis_time: str | None = None
    source_path: str | None = None

class Surgery(Model):
    name: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    event_status: Literal["performed", "planned", "history", "unclear"]
    event_type: ProcedureType = "surgery"
    event_time: str | None = None
    source_path: str | None = None
    indication: str | None = None
    date_quote: str | None = None
    procedure_code: str | None = None
    procedure_level: str | None = None
    preoperative_diagnosis: str | None = None
    postoperative_diagnosis: str | None = None
    anesthesia_method: str | None = None
    incision_class: str | None = None
    wound_healing_grade: str | None = None
    procedure_description: str | None = None
    intraoperative_findings: str | None = None
    intraoperative_complications: str | None = None
    consumables: str | list | dict | None = None

class Medication(Model):
    name: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    dose: str | None = None
    route: str | None = None
    frequency: str | None = None
    duration: str | None = None
    indication: str | None = None
    medication_status: str = Field(default="未记录", min_length=1, description="原文中文用药状态，直接保留，不从途径或日期推断已执行")
    medication_order_id: str | None = None
    specification: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    source_path: str | None = None

class ClinicalExtraction(Model):
    diagnoses: list[Diagnosis] = Field(default_factory=list)
    surgeries: list[Surgery] = Field(default_factory=list)
    medications: list[Medication] = Field(default_factory=list)
    evidence: list[PatientEvidence] = Field(default_factory=list)

class GuidelineEvidence(Model):
    guideline_id: str
    name: str
    source: str
    version: str
    quote: str = Field(min_length=1)
    synthetic: bool = False
    valid_from: str | None = None
    valid_to: str | None = None

class Assessment(Model):
    qc_status: QCStatus
    patient_evidence: list[PatientEvidence] = Field(default_factory=list)
    guideline_evidence: list[GuidelineEvidence] = Field(default_factory=list)
    reason: str = Field(min_length=1)
    suggestion: str = Field(min_length=1)

class ReferencedAssessment(Model):
    qc_status: QCStatus
    patient_evidence_ids: list[Annotated[int, Field(strict=True, ge=0)]]
    guideline_evidence_ids: list[Annotated[int, Field(strict=True, ge=0)]]
    reason: str = Field(min_length=1)
    suggestion: str = Field(min_length=1)

class QCItem(Model):
    entity_type: Literal["diagnosis", "surgery", "medication"]
    entity: str
    qc_status: QCStatus
    patient_evidence: list[PatientEvidence] = Field(default_factory=list)
    guideline_evidence: list[GuidelineEvidence] = Field(default_factory=list)
    assessment_basis: Literal["general_model_knowledge", "local_guideline_and_general_model_knowledge"]
    provisional: bool = True
    evaluation_scope: EvaluationScope = "current_encounter"
    reason: str
    suggestion: str


class ModelEvidence(Model):
    quote: str = Field(min_length=1)
    relation: Literal["supports", "contradicts", "context"]
    reason: str = ""

class EvidenceReference(ModelEvidence):
    source_path: str | None = None
    localization_status: Literal["matched", "ambiguous", "not_found"] = "not_found"
    candidate_paths: list[str] = Field(default_factory=list)
    match_method: Literal["exact", "fragment", "normalized", "near"] | None = None
    matched_text: str | None = None

class EvaluationTarget(Model):
    target_id: str
    entity_type: Literal["diagnosis", "surgery", "medication"]
    name: str
    question: str
    evaluation_stage: str
    cutoff_time: str | None = None
    source_paths: list[str]
    mentions: list[dict] = Field(default_factory=list)

class BlockAssessment(Model):
    target_id: str
    qc_status: QCStatus
    evidence: list[ModelEvidence] = Field(default_factory=list)
    guideline_ids: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1)
    suggestion: str = Field(min_length=1)

class BlockAssessments(Model):
    results: list[BlockAssessment]

class RetrievedGuideline(Model):
    guideline_id: str
    name: str
    source: str
    version: str
    quote: str = ""


class BlockQCItem(Model):
    model_assessment: BlockAssessment | None = None
    model_qc_status: QCStatus | None = None
    downgrade_reason: str | None = None
    evidence_validation_note: str | None = None
    retrieved_guidelines: list[RetrievedGuideline] | None = None
    guideline_ids: list[str] = Field(default_factory=list)
    target_id: str
    entity_type: Literal["diagnosis", "surgery", "medication"]
    entity: str
    question: str
    qc_status: QCStatus
    patient_evidence: list[EvidenceReference] = Field(default_factory=list)
    guideline_evidence: list[GuidelineEvidence] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    assessment_basis: Literal["general_model_knowledge", "local_guideline_and_general_model_knowledge"]
    provisional: bool = True
    evaluation_scope: EvaluationScope = "current_encounter"
    reason: str
    suggestion: str

class ConsistencyFinding(Model):
    rule_id: str
    severity: Literal["info", "low", "medium", "high"]
    category: str
    description: str
    source_paths: list[str]
    details: dict = Field(default_factory=dict)
    medical_judgement: bool = False

class TemporalRecord(Model):
    source_path: str
    temporal_scope: Literal["before_admission", "during_encounter", "after_discharge", "unknown"]

class ConsistencyReport(Model):
    scope: Literal["P0"] = "P0"
    status: Literal["completed", "not_applicable"] = "completed"
    record_class: Literal["inpatient", "outpatient", "emergency", "unknown"] = "unknown"
    classification_basis: list[str] = Field(default_factory=list)
    skipped_rule_groups: list[str] = Field(default_factory=list)
    total_issues: int = 0
    severity_counts: dict[str, int] = Field(default_factory=dict)
    issues: list[ConsistencyFinding] = Field(default_factory=list)
    record_temporal_scopes: list[TemporalRecord] = Field(default_factory=list)

class PreparationResponse(Model):
    case_id: str
    structured_result: dict
    cleaning_summary: dict
    consistency_report: ConsistencyReport

class QCResponse(Model):
    case_id: str
    extracted_information: ClinicalExtraction | None = None
    clinical_record: dict | None = None
    evaluation_targets: list[EvaluationTarget] = Field(default_factory=list)
    consistency_report: ConsistencyReport = Field(default_factory=lambda: ConsistencyReport(status="not_applicable"))
    cleaning_summary: dict = Field(default_factory=dict)
    diagnosis_results: list[BlockQCItem | QCItem]
    surgery_results: list[BlockQCItem | QCItem]
    medication_results: list[BlockQCItem | QCItem]

class DiagnosisOnlyResponse(Model):
    case_id: str
    extracted_information: ClinicalExtraction | None = None
    clinical_record: dict | None = None
    evaluation_targets: list[EvaluationTarget] = Field(default_factory=list)
    consistency_report: ConsistencyReport = Field(default_factory=lambda: ConsistencyReport(status="not_applicable"))
    cleaning_summary: dict = Field(default_factory=dict)
    diagnosis_results: list[BlockQCItem | QCItem]

class HealthResponse(Model):
    status: Literal["ok"] = "ok"
    llm_configured: bool
    external_llm_enabled: bool
