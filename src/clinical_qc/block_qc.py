"""Structured records stay intact. Targets and output citations are separate."""
from __future__ import annotations
import difflib
import json
import os
import re
from .consistency import normalize_diagnosis
from .llm import LLMError
from .schemas import (EvaluationTarget, BlockAssessments, BlockQCItem, QCResponse, EvidenceReference, GuidelineEvidence, RetrievedGuideline)

from .prompts import BLOCK_PROMPTS

def iter_named(value, path):
    if isinstance(value,list):
        for i,v in enumerate(value): yield from iter_named(v,f"{path}[{i}]")
    elif isinstance(value,dict):
        name=value.get("诊断名称")
        if isinstance(name,str) and name.strip():yield name.strip(),path+".诊断名称",value
    elif isinstance(value,str):
        for part in re.split(r"[\n；;]",value):
            if part.strip():yield part.strip(),path,value

def build_targets(root):
    """Conservative grouping: exact normalized concept; preserve all qualifiers."""
    info=root.get("诊断信息") or {}; discharge=root.get("出院信息") or {}
    mentions=[]
    for key,role in [("门急诊诊断","outpatient"),("入院诊断","admission"),("出院主要诊断","discharge_principal"),("出院其他诊断","discharge_other"),("病理诊断","pathology")]:
        for name,path,raw in iter_named(info.get(key),f"诊断信息.{key}"):
            mentions.append({"name":name,"source_path":path,"role":role,
                             "time":raw.get("诊断时间") if isinstance(raw,dict) else None})
    for name,path,_ in iter_named(discharge.get("出院诊断"),"出院信息.出院诊断"):
        mentions.append({"name":name,"source_path":path,"role":"discharge_summary","time":None})
    final_roles={"discharge_principal","discharge_other","discharge_summary"}
    final=[x for x in mentions if x["role"] in final_roles]
    candidates=final or [x for x in mentions if x["role"]=="admission"] or [x for x in mentions if x["role"]=="outpatient"]
    stage="discharge" if final else "admission" if any(x["role"]=="admission" for x in candidates) else "outpatient"
    groups={}
    for m in candidates:
        key=normalize_diagnosis(m["name"])
        if key:groups.setdefault(key,m)
    hosp=root.get("住院信息") or {}; targets=[]
    cutoff=hosp.get("出院时间") if stage=="discharge" else hosp.get("入院时间") if stage=="admission" else None
    for m in groups.values():
        related=[x for x in mentions if normalize_diagnosis(x["name"])==normalize_diagnosis(m["name"])]
        targets.append(EvaluationTarget(target_id=f"D{len(targets)+1:03d}",entity_type="diagnosis",name=m["name"],
            question=f"在{dict(discharge='出院',admission='入院',outpatient='门急诊')[stage]}阶段，现有病历是否支持以原文所记确定程度记录此项诊断？",
            evaluation_stage=stage,cutoff_time=cutoff or None,
            source_paths=list(dict.fromkeys(x["source_path"] for x in related)),mentions=related))
    for section,kind,prefix,keys in [
        ("用药记录","medication","M",["药品名称"]),
        ("手术及操作记录","surgery","S",["手术及操作名称","手术名称","操作名称","名称"])]:
        entries=root.get(section) or []
        if not isinstance(entries,list):continue
        for i,record in enumerate(entries):
            if not isinstance(record,dict):continue
            name_key=next((k for k in keys if isinstance(record.get(k),str) and record[k].strip()),None)
            if not name_key:continue
            name=record[name_key].strip()
            targets.append(EvaluationTarget(target_id=f"{prefix}{i+1:03d}",entity_type=kind,name=name,
                question="这条原始用药记录的适应证、用法及患者相关证据是否充分且一致？" if kind=="medication" else
                         "这次手术或操作的适应证、事件状态及相关记录是否有证据支持？",
                evaluation_stage="recorded_event",cutoff_time=None,source_paths=[f"{section}[{i}].{name_key}"]))
    return targets

def bounded_setting(key,default,maximum):
    try:return max(1,min(maximum,int(os.getenv(key,str(default)))))
    except ValueError:return default

def fallback(target,reason):
    return BlockQCItem(target_id=target.target_id,entity_type=target.entity_type,entity=target.name,
        question=target.question,qc_status="unable_to_assess",assessment_basis="general_model_knowledge",
        reason=reason,suggestion="请核对输入、模型返回及原始临床记录后复核。")

def _leaf_text(value):
    return isinstance(value,(str,int,float)) and not isinstance(value,bool)

def _collect_leaves(record):
    """Flatten every leaf field to (path, text) once per resolve call."""
    leaves=[]
    def walk(node,path):
        if isinstance(node,dict):
            for k,v in node.items():walk(v,f"{path}.{k}" if path else k)
        elif isinstance(node,list):
            for i,v in enumerate(node):walk(v,f"{path}[{i}]")
        elif _leaf_text(node):leaves.append((path,str(node)))
    walk(record,"")
    return leaves

_ELLIPSIS=re.compile(r"\.{3,}|…+|⋯+")

def _norm_map(text):
    """Whitespace-stripped text plus a map from normalized index to original index."""
    chars=[];idx=[]
    for i,ch in enumerate(text):
        if not ch.isspace():chars.append(ch);idx.append(i)
    return "".join(chars),idx

def _fragment_span(text,fragments):
    """Verbatim span covering all fragments in order, or None."""
    pos=0;spans=[]
    for f in fragments:
        j=text.find(f,pos)
        if j<0:return None
        spans.append((j,j+len(f)));pos=j+len(f)
    return text[spans[0][0]:spans[-1][1]]

def _norm_span(value,needle):
    """Verbatim span of needle inside value ignoring whitespace, or None."""
    nv,idx=_norm_map(value)
    j=nv.find(needle)
    if j<0:return None
    return value[idx[j]:idx[j+len(needle)-1]+1]

def _near_span(quote,value,min_coverage=0.85,min_matched=6):
    """Verbatim source span when quote differs only by minor insertion/deletion."""
    nq,_=_norm_map(quote)
    if len(nq)<min_matched:return None
    nv,idx=_norm_map(value)
    blocks=[b for b in difflib.SequenceMatcher(None,nq,nv,autojunk=False).get_matching_blocks() if b.size]
    matched=sum(b.size for b in blocks)
    if matched<min_matched or matched/len(nq)<min_coverage:return None
    start=blocks[0].b;end=max(b.b+b.size for b in blocks)
    return value[idx[start]:idx[end-1]+1]

def locate_evidence(record,ref,leaves=None):
    """Stage-wise localization. Never rewrites the quote; recovered matches expose matched_text."""
    leaves=_collect_leaves(record) if leaves is None else leaves
    quote=ref.quote
    def done(paths,method,span=None):
        status="matched" if len(paths)==1 else "ambiguous" if paths else "not_found"
        return EvidenceReference(quote=quote,relation=ref.relation,reason=ref.reason,
            source_path=paths[0] if len(paths)==1 else None,localization_status=status,
            candidate_paths=paths if len(paths)>1 else [],
            match_method=method if paths else None,
            matched_text=span if len(paths)==1 else None)
    exact=[p for p,v in leaves if quote in v]
    if exact:return done(exact,"exact",quote)
    fragments=[f.strip() for f in _ELLIPSIS.split(quote) if f.strip()]
    if len(fragments)>=2 and all(len(f)>=3 for f in fragments):
        hits=[(p,_fragment_span(v,fragments)) for p,v in leaves]
        hits=[(p,s) for p,s in hits if s is not None]
        if hits:return done([p for p,_ in hits],"fragment",hits[0][1])
    nq,_=_norm_map(quote)
    if len(nq)>=4:
        hits=[(p,_norm_span(v,nq)) for p,v in leaves]
        hits=[(p,s) for p,s in hits if s is not None]
        if hits:return done([p for p,_ in hits],"normalized",hits[0][1])
        near=[(p,s) for p,v in leaves if (s:=_near_span(quote,v)) is not None]
        if len(near)==1:return done([near[0][0]],"near",near[0][1])
        if near:return done([p for p,_ in near],"near")
    return done([],None)

def resolve_assessment(target,result,record,catalog,allowed):
    if result.target_id != target.target_id:
        raise LLMError("结果目标编号不匹配")
    medication = target.entity_type == "medication"
    invalid_ids = [g for g in dict.fromkeys(result.guideline_ids) if g not in allowed or g not in catalog]
    if invalid_ids and not medication:
        raise LLMError("规范编号不属于本目标")
    leaves=_collect_leaves(record)
    if medication:
        # Check provenance, but never remove or rewrite the model's evidence.
        prefix = target.source_paths[0].rsplit(".", 1)[0]
        scoped_leaves = [(path, value) for path, value in leaves
                         if not path.startswith("用药记录[") or path.startswith(prefix + ".")]
        refs = [locate_evidence(record, ref, scoped_leaves) for ref in result.evidence]
    else:
        refs = [locate_evidence(record, ref, leaves) for ref in result.evidence]
    def independent(ref):
        # Localization failure is informational, never a reason to reject a judgment.
        if ref.source_path and (ref.source_path.startswith("诊断信息.") or ref.source_path.startswith("出院信息.出院诊断")):return False
        text=ref.matched_text or ref.quote
        return normalize_diagnosis(text) != normalize_diagnosis(target.name)
    notes = []
    if medication:
        unlocated = sum(ref.localization_status == "not_found" for ref in refs)
        ambiguous = sum(ref.localization_status == "ambiguous" for ref in refs)
        recovered = sum(ref.match_method not in {None, "exact"} for ref in refs)
        if unlocated:
            notes.append(f"{unlocated} 条病历引文未能在当前医嘱及其他临床记录中定位，已保留模型原文。")
        if ambiguous:
            notes.append(f"{ambiguous} 条病历引文存在多个候选位置。")
        if recovered:
            notes.append(f"{recovered} 条病历引文为非逐字找回，请对照 matched_text 核对。")
        if invalid_ids:
            notes.append("模型引用编号未在本目标资料中核实：" + "、".join(invalid_ids) + "；未关联任何未核实资料。")
    if result.qc_status in {"supported", "contradicted"}:
        relation = "supports" if result.qc_status == "supported" else "contradicts"
        if medication:
            if not any(ref.relation == relation for ref in refs):
                notes.append("模型未提供与判断方向一致的病历引文，判断依据待人工核对。")
        elif not any(ref.relation == relation and
                     (target.entity_type != "diagnosis" or independent(ref)) for ref in refs):
            raise LLMError("确定结论缺少相应独立证据")
    guidelines=[catalog[g] for g in dict.fromkeys(result.guideline_ids) if g in allowed and g in catalog]
    return BlockQCItem(target_id=target.target_id,entity_type=target.entity_type,entity=target.name,
        question=target.question,qc_status=result.qc_status,
        model_assessment=result.model_copy(deep=True) if medication else None,
        model_qc_status=result.qc_status, evidence_validation_note=" ".join(notes) or None,
        patient_evidence=refs,guideline_evidence=guidelines,
        guideline_ids=list(result.guideline_ids) if medication else [],
        missing_information=result.missing_information,
        assessment_basis="local_guideline_and_general_model_knowledge" if guidelines else "general_model_knowledge",
        reason=result.reason,suggestion=result.suggestion)

def compact_record(value):
    """Omit empty-string fields without changing array positions or clinical text."""
    if isinstance(value,dict):
        return {k:compact_record(v) for k,v in value.items() if v != ""}
    if isinstance(value,list):
        return [compact_record(v) for v in value]
    return value

def run_blocks(service,case,audit,p0,include_types=None):
    from concurrent.futures import ThreadPoolExecutor
    record=case.structured_result
    model_record=compact_record(record)
    targets=build_targets(record)
    kinds=set(include_types or {"diagnosis","surgery","medication"})
    targets=[t for t in targets if t.entity_type in kinds]
    outputs={k:[] for k in ["diagnosis","surgery","medication"]}
    batch_size=bounded_setting("QC_BATCH_TARGETS",6,20)
    max_chars=bounded_setting("QC_MAX_INPUT_CHARS",90000,1000000)
    max_workers=bounded_setting("QC_MAX_PARALLEL",4,16)
    # Phase A: build payloads sequentially (deterministic, no I/O).
    jobs=[]
    for kind in ["diagnosis","surgery","medication"]:
        entries=[t for t in targets if t.entity_type==kind]
        for start in range(0,len(entries),batch_size):
            batch=entries[start:start+batch_size]; catalog={}; allow={}; mapped=[]; medicine_entries={}
            for t in batch:
                if kind == "medication":
                    matches=service.knowledge.select_medicine(t.name) if hasattr(service.knowledge, "select_medicine") else []
                    for match in matches:
                        guideline_id=match["guideline_id"]
                        medicine_entries[guideline_id]=match["entry"]
                        catalog[guideline_id]=GuidelineEvidence(
                            guideline_id=guideline_id, name=match["key"],
                            source=match["source"], version=match["version"],
                            quote=json.dumps(match["entry"], ensure_ascii=False))
                    allow[t.target_id]={item["guideline_id"] for item in matches}
                    matching={item["guideline_id"]:{"name":item["key"],"match":item["match"],"score":item["score"]} for item in matches}
                    mapped.append(t.model_dump()|{"guideline_ids":sorted(allow[t.target_id]),"medicine_matches":matching})
                else:
                    found=service.knowledge.search(t.name)
                    catalog.update({g.guideline_id:g for g in found})
                    allow[t.target_id]={g.guideline_id for g in found}
                    mapped.append(t.model_dump()|{"guideline_ids":sorted(allow[t.target_id])})
            payload={"targets":mapped,"clinical_record":model_record,
                     "guidelines":medicine_entries if kind == "medication" else [g.model_dump() for g in catalog.values()]}
            if len(json.dumps(payload,ensure_ascii=False))>max_chars:
                payload=None
            jobs.append((kind,batch,payload,catalog,allow))
    # Phase B: LLM calls are independent; run batches concurrently.
    def process(job):
        kind,batch,payload,catalog,allow=job
        if payload is None:
            return kind,[fallback(t,"结构化记录超过输入预算；未截断原文，当前批次无法评价。") for t in batch]
        try:
            result=service.llm.complete(f"assess_{kind}_blocks",BLOCK_PROMPTS[kind],payload,BlockAssessments)
            ids=[r.target_id for r in result.results]
            if len(ids)!=len(set(ids)) or set(ids)!={t.target_id for t in batch}:
                raise LLMError("模型遗漏、重复或新增评价目标")
            results={r.target_id:r for r in result.results}
        except LLMError as exc:
            return kind,[fallback(t,f"模型评价失败或目标集合核验未通过（{exc}），未生成可靠结论。") for t in batch]
        items=[]
        for target in batch:
            try:items.append(resolve_assessment(target,results[target.target_id],record,catalog,allow[target.target_id]))
            except LLMError as exc:
                item = fallback(target, f"模型评价失败或结论证据关系核验未通过（{exc}），未生成可靠结论。")
                item.model_qc_status = results[target.target_id].qc_status
                item.downgrade_reason = str(exc)
                item.missing_information = results[target.target_id].missing_information
                items.append(item)
        return kind,items
    def process_with_retrieval(job):
        kind, items = process(job)
        if kind == "medication":
            _, _, _, catalog, allowed = job
            for item in items:
                item.retrieved_guidelines = [
                    RetrievedGuideline(guideline_id=key, name=entry.name, source=entry.source, version=entry.version, quote=entry.quote)
                    for key, entry in catalog.items() if key in allowed[item.target_id]
                ]
        return kind, items

    if jobs:
        with ThreadPoolExecutor(max_workers=min(max_workers,len(jobs))) as pool:
            outcomes=list(pool.map(process_with_retrieval,jobs))
        for kind,items in outcomes:outputs[kind].extend(items)
    return QCResponse(case_id=case.case_id,clinical_record=record,evaluation_targets=targets,
        cleaning_summary=audit,consistency_report=p0,diagnosis_results=outputs["diagnosis"],
        surgery_results=outputs["surgery"],medication_results=outputs["medication"])
