# 沿结构化病例的质控数据流理解接口（0.3）

结构化主流程：清洗 → Python P0 一致性检查 → 构建评价对象 → 按类别分批评价 → 核验输出引用 → 返回结果。结构化病例不再经过 extract_narrative，也不再生成扁平的输入 evidence 数组。

## 1. 病例进入接口

CaseRequest 的 case_id 用于本地关联，不发送模型；record_type 为请求类型说明；structured_result 或 structured_input 任选一个。structured_input 允许既有批量文件的外层包装。结构化输入可省略 content，即使同时传入 content，也会在模型调用前丢弃它。两个结构化参数同时出现返回 422。

privacy.py 只保留临床字段并清洗叙事身份信息；清洗核验失败阻止模型调用。日期保持原样。P0 的 ConsistencyReport 包含 scope、status、total_issues、severity_counts、issues、record_temporal_scopes。问题包含 rule_id、severity、category、description、source_paths、details、medical_judgement；时间标记包含 source_path、temporal_scope。它们是脚本结果，单独返回，不作为模型患者证据。

## 2. clinical_record 保留记录块

清洗后的结构化对象直接作为 clinical_record。病程、查房、会诊以一次记录为单位保留原始中文字段；检查保留申请/检查/报告时间及结果；用药、手术保留每条原始记录。不会先拼接分支，不会复制一份抽取结果再附一份证据目录。患者基本信息、病史、体格检查和出院信息也保留章节结构。

## 3. 从记录中构建 EvaluationTarget

每项含 target_id（本次请求内部编号）、entity_type（诊断/手术/用药）、name（原记载名称）、question（具体评价命题）、evaluation_stage（出院/入院/门急诊或事件阶段）、cutoff_time（已知评价时点）、source_paths（对象来源路径）、mentions（同一诊断各次记录的名称、来源、角色和时间）。

诊断默认优先评价出院主要、其他及出院信息中的诊断集合；没有出院诊断才回退入院，再回退门急诊诊断。按展示标准化后的完全相同名称归并，保留分型、分期、侧别和疑似等文字，所有匹配提及保留为来源。不同语义名称不擅自合并；当前未实现医学同义词归并，也不会为仅在叙事中出现的诊断自动新增任务。病程、查房、病理等仍全部作为上下文供模型阅读。疾病编码、诊断状态词不会被擅自推断。

用药按原始列表条目建立目标，同名药品的不同医嘱不合并；手术及操作按原始记录建立目标。对象不再复制整条药品/手术为通用英文字段，source_paths 指向 clinical_record 中保留的中文记录。原 Medication、Surgery 类仅用于旧纯文本兼容流程和旧工具。

## 4. 模型只接收三部分

每批 task 为 assess_diagnosis_blocks、assess_surgery_blocks 或 assess_medication_blocks。input 只含 targets、clinical_record、guidelines。targets 在发送时另带 guideline_ids，限定本目标可使用的规范编号。guidelines 是检索出的规范名称、来源、版本、原文和适用日期等信息。

默认每批最多 6 个同类目标，通过 QC_BATCH_TARGETS 调整（1—20）。QC_MAX_INPUT_CHARS 默认 90000，针对发送的 input JSON 字符数；不是准确的模型 token 预算，提示词及 Schema 也会占用上下文。超限时不截断病历，当前批返回 unable_to_assess，原因明确写出输入预算超限。当前不进行记录分块检索或跨片段聚合。

模型读取整个病例块后，对每个目标回答一次。不能增删或重复 target_id。诊断评价需要考虑当时可获得的信息，不能把后来证据倒推为入院当时已有依据；这一语义约束由提示词要求，程序只验证引用真实性，不宣称完成全部医学和时间推理验证。

## 5. evidence 是输出引用

模型输出 BlockAssessments.results，每条 BlockAssessment 含 target_id、qc_status、evidence、guideline_ids、missing_information、reason、suggestion。

EvidenceReference 仅有 source_path、quote、relation、reason。source_path 精确定位 clinical_record 中的叶字段；quote 是该字段内的连续原文；relation 为 supports、contradicts、context；reason 解释与本目标的关系。时间、单位、类别等信息从源记录读取，不再预填 unknown 字段。

missing_information 记录待补充或缺少的信息，不能伪造相应引用。规范通过编号回填，不允许模型编造出处。

## 6. 程序核验后组成结果

目标集合遗漏、重复、新增，或模型调用失败时，该批每个目标返回 unable_to_assess。单项原文/规范引用失败只影响该项。supported 需要 supports 引用，contradicted 需要 contradicts 引用；诊断还排除诊断字段或纯诊断名称作为唯一依据。病程中更复杂的循环论证、证据独立性和临床充分性仍需要模型及人工复核，不由子串校验保证。

BlockQCItem 返回 target_id、entity_type、entity、question、qc_status、patient_evidence、guideline_evidence、missing_information、assessment_basis、provisional、evaluation_scope、reason、suggestion。patient_evidence 使用上面的四字段引用结构；guideline_evidence 为程序回填的规范。assessment_basis 区分一般模型知识与本地规范，provisional 固定为 true。evaluation_scope 当前默认 current_encounter；引用中的历史材料不因此被当成本次事件。

## 7. 最终响应与兼容性

结构化 QCResponse 包含 case_id、clinical_record、evaluation_targets、cleaning_summary、consistency_report、diagnosis_results、surgery_results、medication_results。/qc/diagnosis 只返回诊断目标及诊断结果。结构化响应不再返回 extracted_information，调用方需改读 clinical_record 和 evaluation_targets。这是响应结构变化，不能沿用旧 evidence_id 解析方式。

纯文本请求暂保留旧抽取兼容流程，使用 ClinicalExtraction、PatientEvidence、Medication、Surgery 和按编号评价，不是结构化主流程；源文本仍必须先清洗。旧字段和旧示例说明保存在 schemas_legacy.md 供迁移参考，不应作为当前结构化接口契约。

/qc/internal-consistency 仍只执行清洗和 P0，不调用模型，返回 PreparationResponse。/health 的 HealthResponse 仍包含 status、llm_configured、external_llm_enabled；配置完整不代表模型在线。

## 8. 查看真实构造的请求

在项目根目录运行 uv run python scripts/test_clean_pipeline.py --capture-first-case。第一例每个批次都会保存完整 HTTP JSON 及可直接阅读的 user_input；不保存密钥。Mock 仅验证工程流程，不生成真实医学结论。输出位于 outputs/clean_pipeline_时间_mock/001_llm_requests/。

运行 uv run pytest 做回归；模型恢复后可加 --live 执行真实调用。Mock 通过和 HTTP 200 均不代表真实模型评价成功，需同时核对技术失败数量、引用结果及实际服务可达性。
