from __future__ import annotations

from .privacy import clean_record
from .consistency import check_p0
from .schemas import ConsistencyReport


from .structured_adapter import assign_evidence_ids, unwrap_structured_result, validate_source_quote
from .schemas import (
    Assessment, CaseRequest, ClinicalExtraction, DiagnosisOnlyResponse,
    QCItem, QCResponse, ReferencedAssessment,
)
from .llm import LLMError
from .legacy_prompts import EXTRACT, ASSESS_DIAGNOSIS, ASSESS_SURGERY, ASSESS_MEDICATION


class MedicalRecordQC:
    def __init__(self, llm, knowledge):
        self.llm = llm
        self.knowledge = knowledge

    @staticmethod
    def prepare(case):
        structured = case.structured_input if case.structured_input is not None else case.structured_result
        if structured is not None:
            root = unwrap_structured_result(structured)
            if root is None or not any(k in root for k in ("病史信息", "诊断信息", "住院信息", "患者基本信息", "出院信息")):
                raise LLMError("无法识别结构化临床输入")
            cleaned, audit = clean_record({"structured_result": root})
            report = ConsistencyReport.model_validate(check_p0(cleaned))
            safe = case.model_copy(update={"content": "", "record_type": "structured_medical_record", "structured_input": None, "structured_result": cleaned})
        else:
            cleaned, audit = clean_record({"病史信息": {"现病史": case.content}})
            safe = case.model_copy(update={"content": cleaned.get("病史信息", {}).get("现病史", ""), "record_type": "clinical_record"})
            report = ConsistencyReport(status="not_applicable")
        if not audit["automated_checks_passed"]:
            raise LLMError("清洗后隐私自动核验未通过，已阻止模型调用")
        return safe, audit, report

    @staticmethod
    def unavailable(entity_type, entity, reason, evaluation_scope="current_encounter"):
        return QCItem(
            entity_type=entity_type, entity=entity, qc_status="unable_to_assess",
            patient_evidence=[], guideline_evidence=[], assessment_basis="general_model_knowledge",
            provisional=True, evaluation_scope=evaluation_scope, reason=reason,
            suggestion="请由相应临床专业人员结合完整病历和适用规范复核。",
        )

    @staticmethod
    def _validate_extraction(extracted: ClinicalExtraction, content: str, structured_root=None) -> None:
        quotes = [e.quote for e in extracted.evidence if not e.source_path]
        quotes += [d.quote for d in extracted.diagnoses if not d.source_path]
        quotes += [s.quote for s in extracted.surgeries if not s.source_path]
        quotes += [m.quote for m in extracted.medications if not m.source_path]
        quotes += [s.date_quote for s in extracted.surgeries if s.date_quote and not s.source_path]
        if any(quote not in content for quote in quotes):
            raise LLMError("抽取结果包含无法核对的病历原文")
        if structured_root is not None:
            for item in extracted.evidence:
                if item.source_path and not validate_source_quote(structured_root, item.source_path, item.quote):
                    raise LLMError("结构化证据的 source_path 与 quote 不匹配")
            for group in (extracted.diagnoses, extracted.surgeries, extracted.medications):
                for item in group:
                    if item.source_path and not validate_source_quote(structured_root, item.source_path, item.quote):
                        raise LLMError("结构化对象的 source_path 与 quote 不匹配")

    def _review(self, kind, entity_name, entity, case, extracted, context=None):
        prompts = {"diagnosis": ("assess_diagnosis", ASSESS_DIAGNOSIS), "surgery": ("assess_surgery", ASSESS_SURGERY), "medication": ("assess_medication", ASSESS_MEDICATION)}
        task, prompt = prompts[kind]
        guidelines = self.knowledge.search(entity_name)
        payload = {
            "encounter_context": context or {"record_type": case.record_type},
            "target": entity.model_dump(), "entity": entity.model_dump(),
            "extracted_information": extracted.model_dump(),
            "patient_evidence_catalog": [item.model_dump() | {"evidence_id": index} for index, item in enumerate(extracted.evidence)],
            "guideline_evidence_catalog": [{"evidence_id": index, **item.model_dump()} for index, item in enumerate(guidelines)],
        }
        referenced = self.llm.complete(task, prompt, payload, ReferencedAssessment)
        if any(index >= len(extracted.evidence) for index in referenced.patient_evidence_ids): raise LLMError("评价结果包含未提供的病例证据编号")
        if any(index >= len(guidelines) for index in referenced.guideline_evidence_ids): raise LLMError("评价结果包含未提供的规范证据编号")
        assessment = Assessment(qc_status=referenced.qc_status, patient_evidence=[extracted.evidence[index] for index in dict.fromkeys(referenced.patient_evidence_ids)], guideline_evidence=[guidelines[index] for index in dict.fromkeys(referenced.guideline_evidence_ids)], reason=referenced.reason, suggestion=referenced.suggestion)
        if assessment.qc_status in {"supported", "contradicted"} and not assessment.patient_evidence: raise LLMError("评价缺少可核对的病例证据")
        basis = "local_guideline_and_general_model_knowledge" if assessment.guideline_evidence else "general_model_knowledge"
        scope = "out_of_current_encounter" if kind == "surgery" and getattr(entity, "event_status", None) == "history" else "current_encounter"
        return QCItem(entity_type=kind, entity=entity_name, qc_status=assessment.qc_status, patient_evidence=assessment.patient_evidence, guideline_evidence=assessment.guideline_evidence, assessment_basis=basis, provisional=True, evaluation_scope=scope, reason=assessment.reason, suggestion=assessment.suggestion)

    def run(self, case: CaseRequest, include_types=None) -> QCResponse:
        case, cleaning_summary, consistency_report = self.prepare(case)
        if case.structured_result is not None:
            from .block_qc import run_blocks
            return run_blocks(self, case, cleaning_summary, consistency_report, include_types)
        else:
            extracted = self.llm.complete("extract", EXTRACT, {"clinical_text": case.content}, ClinicalExtraction)
            try: self._validate_extraction(extracted, case.content)
            except LLMError:
                repair_payload = {**{"clinical_text": case.content}, "previous_extraction": extracted.model_dump(), "repair_instructions": "上一轮包含无法在 content 中找到的引用。逐项核对所有 quote/date_quote，必须从 clinical_text 连续逐字复制；原文不存在的条目请删除。返回修正后的完整抽取 JSON。"}
                extracted = self.llm.complete("extract", EXTRACT, repair_payload, ClinicalExtraction)
                self._validate_extraction(extracted, case.content)
            extracted = assign_evidence_ids(extracted)
        include_types = set(include_types or {"diagnosis", "surgery", "medication"})
        groups = {"diagnosis": extracted.diagnoses, "surgery": extracted.surgeries, "medication": extracted.medications}
        output = {"diagnosis": [], "surgery": [], "medication": []}
        for kind, entries in groups.items():
            if kind not in include_types: continue
            seen = set()
            for entity in entries:
                name = entity.name.strip()
                key = (name.casefold(), getattr(entity, "source_path", None), getattr(entity, "event_time", None), getattr(entity, "medication_order_id", None))
                if key in seen: continue
                seen.add(key)
                try: output[kind].append(self._review(kind, name, entity, case, extracted))
                except LLMError: output[kind].append(self.unavailable(kind, name, "模型评价失败、证据引用核验未通过或结构化来源不一致，无法完成初步评价。", "out_of_current_encounter" if kind == "surgery" and getattr(entity, "event_status", None) == "history" else "current_encounter"))
        return QCResponse(case_id=case.case_id, cleaning_summary=cleaning_summary, consistency_report=consistency_report, extracted_information=extracted, diagnosis_results=output["diagnosis"], surgery_results=output["surgery"], medication_results=output["medication"])

    def run_diagnoses(self, case: CaseRequest) -> DiagnosisOnlyResponse:
        result = self.run(case, include_types={"diagnosis"})
        return DiagnosisOnlyResponse(clinical_record=result.clinical_record, evaluation_targets=result.evaluation_targets, case_id=result.case_id, cleaning_summary=result.cleaning_summary, consistency_report=result.consistency_report, extracted_information=result.extracted_information, diagnosis_results=result.diagnosis_results)

