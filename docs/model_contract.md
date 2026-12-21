# 结构化模型契约与对外响应

本文记录结构化临床质控的当前运行契约。示例均为合成数据，不是医学结论。结构化主流程不把病历重新抽取为扁平证据目录；纯文本请求继续使用独立的兼容流程。

## 1. 流程与提示词边界

结构化请求的处理顺序：解开 structured_input/structured_result 包装 → 本地隐私清洗与自动核验 → 本地 P0 确定性检查 → 建立评价目标 → 按诊断、手术、用药分批并行调用模型 → 程序定位引用 → 回填 API 响应。

- 结构化提示词统一由 `prompts.py` 管理，包含共同规则及三类专用规则。
- 活跃纯文本兼容提示词独立由 `legacy_prompts.py` 管理；它们不是无调用的冗余代码。纯文本仍执行抽取、原文校验（必要时纠正一次）、证据编号评价及失败降级。
- P0 报告用于本地规则检查及 API 返回，不作为模型输入。不得把“P0 已执行”描述为“P0 全部通过”：报告可以包含问题；隐私自动核验失败才会阻止调用。
- 结构化路径不调用 extract_narrative，不生成模型输入 patient_evidence_catalog。

## 2. 请求入口

CaseRequest 的公共字段如下。未列出的字段因 extra=forbid 被拒绝。

| 字段 | 类型、默认与限制 | 来源/含义 |
|---|---|---|
| case_id | 必填字符串，1–200 字符 | 调用者的本地追踪标识，不送入模型 |
| record_type | 必填字符串，1–100 字符 | 调用者描述；清洗后的结构化内部请求改为 structured_medical_record |
| content | 字符串，默认空，最长 100000 字符 | 活跃纯文本兼容输入；结构化模式下清空，不外发 |
| structured_result | 对象或 null，默认 null | 结构化输入的一种入口 |
| structured_input | 对象或 null，默认 null | 结构化输入的另一入口，可包含工作流包装 |

两个结构化入口不得同时提供。两者均为空时，content 必须包含非空文本。结构化主入口 `/qc/medical-record` 返回全部类型；`/qc/surgery`、`/qc/medication` 限定目标类型；`/qc/diagnosis` 返回诊断专用响应；`/qc/internal-consistency` 仅进行本地准备和 P0 检查。

## 3. 模型实际收到什么

OpenAI-compatible 请求的 system 消息是任务提示词加动态生成的 JSON Schema；user 消息是以下包装：

```json
{"task":"assess_diagnosis_blocks","input":{"targets":[],"clinical_record":{},"guidelines":[]}}
```

任务分别为 assess_diagnosis_blocks、assess_surgery_blocks、assess_medication_blocks。不同类型不会混在同一批。默认每批最多 6 个目标（QC_BATCH_TARGETS，范围 1–20），并发默认 4（QC_MAX_PARALLEL，范围 1–16）。默认输入预算为序列化 payload 的 90000 字符（QC_MAX_INPUT_CHARS，上限 1000000）；超预算不截断临床原文，该批返回无法评价。

| 模型 input 字段 | 来源 | 处理与约束 |
|---|---|---|
| clinical_record | 本地清洗后的结构化根对象 | 递归省略值恰为 `""` 的对象字段；数组位置不变，不去除空对象、空数组、0 或 false；其余临床原文不改写 |
| targets | 程序建立的 EvaluationTarget 列表 | 每个目标额外加入 guideline_ids；必须逐个返回，不能遗漏、重复、新增 |
| guidelines | 本批目标检索到的本地规范，按 guideline_id 合并 | 仅采用已验证元数据；合成规范默认不启用 |

**不传入模型：** case_id、原始 content、清洗前身份信息、工作流响应元信息、cleaning_summary、consistency_report、输入证据目录。API 返回的 clinical_record 是清洗后原记录，不是上述省略空串字段的模型副本。

### 3.1 全部目标字段

| 字段 | 类型/必填或默认 | 程序来源 |
|---|---|---|
| target_id | 必填字符串 | 诊断 D001 起；用药 M 加原数组下标+1；手术 S 加原数组下标+1，均至少三位数字 |
| entity_type | 必填枚举 diagnosis / surgery / medication | 所属任务类型 |
| name | 必填字符串 | 原诊断名称、药品名称或手术/操作名称，去首尾空白 |
| question | 必填字符串 | 程序按类型生成的具体评价命题 |
| evaluation_stage | 必填字符串 | 诊断为 discharge / admission / outpatient；用药与手术为 recorded_event。Schema 本身不是枚举 |
| cutoff_time | 字符串或 null，默认 null | 出院诊断取出院时间，入院诊断取入院时间；门急诊及用药/手术目标为 null |
| source_paths | 必填字符串数组 | 原记录的目标名称叶子字段路径；不是要求模型生成的引用路径 |
| mentions | 对象数组，默认 [] | 诊断同概念在不同字段的提及；用药与手术保持空数组 |
| guideline_ids | 字符串数组，仅模型 payload 额外字段 | 本目标允许引用的规范编号；API evaluation_targets 不含此额外字段 |

诊断先选出院主要、其他及出院摘要诊断；无出院候选时选入院，再无则选门急诊。仅按保守标准化后的同概念合并，保留疑似、分型、分期等限定，不推断医学同义关系。病理诊断可作为相关提及，但不会独立成为候选阶段。每个诊断 mention 含 name、source_path、role、time；role 的程序值为 outpatient、admission、discharge_principal、discharge_other、pathology、discharge_summary，time 来自诊断时间或 null。

用药名称取 用药记录[i].药品名称。手术名称依次尝试 手术及操作名称、手术名称、操作名称、名称；每条原数组记录独立建目标，不按同名合并。

### 3.2 本地规范字段

| 字段 | 类型与默认 |
|---|---|
| guideline_id、name、source、version | 必填字符串 |
| quote | 必填非空字符串 |
| synthetic | 布尔，默认 false |
| valid_from、valid_to | 字符串或 null，默认 null |

guideline_id 为本地文档文件名与段落序号组合。quote 保留本地规范段落；source/version 等来自配套元数据，不允许模型自行编造。

## 4. 模型输出契约

顶层只允许 `results`，为必填数组。每个结果使用以下字段；所有模型对象均拒绝额外字段。

| 字段 | 类型/必填或默认 | 含义 |
|---|---|---|
| target_id | 必填字符串 | 必须与本批某个输入目标一致 |
| qc_status | 必填枚举 | supported / contradicted / insufficient_evidence / unable_to_assess |
| evidence | 数组，默认 [] | ModelEvidence 列表 |
| guideline_ids | 字符串数组，默认 [] | 只能引用该目标允许的编号 |
| missing_information | 字符串数组，默认 [] | 具体判断缺少的临床信息 |
| reason | 必填非空字符串 | 目标级综合解释 |
| suggestion | 必填非空字符串 | 人工复核建议，不提供直接执行的诊疗指令 |

每条 ModelEvidence：

| 字段 | 类型/必填或默认 |
|---|---|
| quote | 必填非空字符串；应为一个原字段内的连续原文 |
| relation | 必填枚举 supports / contradicts / context |
| reason | 字符串，默认空；引用与目标关系明显时可省略 |

**模型 evidence 不包含 source_path、localization_status、candidate_paths。** 即使模型路径看似合理，额外输出也会被 Schema 拒绝。程序负责定位，不把路径计算负担交给模型。

supported 必须有 supports 引用，contradicted 必须有 contradicts 引用。诊断确定结论还需独立于诊断标签的引用：已定位到诊断字段的引用及标准化后等于目标名称的引用不满足这一要求。定位失败本身不拒绝结论；该机制不能证明医学判断正确，也不等于强制的逐字引用通过门禁。

## 5. 定位和 API 结果

程序在清洗后完整记录的字符串、数值叶子上逐字查找 quote（布尔值不参与）：

| localization_status | 条件 | source_path | candidate_paths |
|---|---|---|---|
| matched | 唯一命中 | 唯一路径 | [] |
| ambiguous | 多处命中 | null | 全部命中路径 |
| not_found | 无命中 | null | [] |

定位仅作信息标注；ambiguous 或 not_found 不单独触发无法评价，不改写 quote，也不自动修补或猜测数组下标。API 仍可返回模型的 supported/contradicted，必须结合定位状态由专业人员复核。

EvidenceReference 在 ModelEvidence 三字段上增加 source_path（默认 null）、localization_status（默认 not_found）及 candidate_paths（默认 []）。HTTP 路由设置 response_model_exclude_none=True，因此 null source_path 被省略，而不是输出 `"source_path": null`；Python model_dump 的默认结果可能仍包含 null。嵌套 null 字段同样会被 HTTP 序列化省略。

### 5.1 API 顶层与结果字段

| 字段 | 结构化响应来源/默认 |
|---|---|
| case_id | 调用者输入 |
| clinical_record | 清洗后的完整结构化记录 |
| evaluation_targets | 程序目标列表，不含模型 payload 额外的 guideline_ids |
| consistency_report | 本地 P0 报告 |
| cleaning_summary | 本地隐私清洗审计结果 |
| diagnosis_results、surgery_results、medication_results | 对应类型的 BlockQCItem 数组；无目标时 [] |
| extracted_information | 结构化模式为 null，HTTP 不返回；纯文本兼容模式返回 ClinicalExtraction |

诊断专用端点不包含 surgery_results 或 medication_results。QCResponse 和 DiagnosisOnlyResponse 的结果联合类型保留 QCItem，供活跃纯文本兼容流程使用，不应因为结构化主流程不使用它就删除。

每个 BlockQCItem 包含：target_id、entity_type、entity（目标名称）、question、qc_status、patient_evidence（程序定位后的 EvidenceReference，默认 []）、guideline_evidence（映射回完整 GuidelineEvidence，默认 []）、missing_information（默认 []）、assessment_basis、provisional（默认 true）、evaluation_scope（默认 current_encounter）、reason、suggestion。

assessment_basis 仅为 general_model_knowledge 或 local_guideline_and_general_model_knowledge，由是否实际引用本地规范决定。evaluation_scope 的 Schema 枚举为 current_encounter / out_of_current_encounter / unknown；当前结构化构造函数没有专门覆盖它，因此使用默认 current_encounter，不能把提示词中“历史事件限本次之外”的规则误写为该字段已由程序自动分类。

清洗审计 cleaning_summary 含 replacement_counts、known_identity_residuals、pattern_residuals、clinical_dates_preserved、retained_date_occurrences、automated_checks_passed，不包含被移除的身份原值。

P0 报告包含 scope（固定 P0）、status（completed / not_applicable）、record_class（inpatient / outpatient / emergency / unknown）、classification_basis、skipped_rule_groups、total_issues、severity_counts、issues、record_temporal_scopes。每条 issue 含 rule_id、severity（info / low / medium / high）、category、description、source_paths、details（默认 {}）、medical_judgement（默认 false）；时间标注含 source_path 与 temporal_scope（before_admission / during_encounter / after_discharge / unknown）。

## 6. 完整合成批次示例

以下是已完成清洗及目标建立后的 user 消息，不是外部 API 请求。示例未配置本地规范。

```json
{
  "task": "assess_diagnosis_blocks",
  "input": {
    "targets": [
      {
        "target_id": "D001",
        "entity_type": "diagnosis",
        "name": "示例诊断甲",
        "question": "在出院阶段，现有病历是否支持以原文所记确定程度记录此项诊断？",
        "evaluation_stage": "discharge",
        "cutoff_time": "2024-01-05",
        "source_paths": ["诊断信息.出院主要诊断.诊断名称"],
        "mentions": [
          {
            "name": "示例诊断甲",
            "source_path": "诊断信息.出院主要诊断.诊断名称",
            "role": "discharge_principal",
            "time": null
          }
        ],
        "guideline_ids": []
      }
    ],
    "clinical_record": {
      "病历类型": "住院",
      "住院信息": {"入院时间": "2024-01-01", "出院时间": "2024-01-05"},
      "诊断信息": {"出院主要诊断": {"诊断名称": "示例诊断甲"}},
      "检查检验记录": [{"检查结果": "示例指标阳性，具体临床意义待复核。"}]
    },
    "guidelines": []
  }
}
```

模型输出示例：

```json
{
  "results": [
    {
      "target_id": "D001",
      "qc_status": "insufficient_evidence",
      "evidence": [
        {"quote": "示例指标阳性", "relation": "context"}
      ],
      "guideline_ids": [],
      "missing_information": ["缺少支持示例诊断的完整临床上下文"],
      "reason": "合成指标不能独立确认该合成诊断。",
      "suggestion": "请由临床专业人员复核完整资料。"
    }
  ]
}
```

程序处理后的 diagnosis_results 单项（HTTP JSON）：

```json
{
  "target_id": "D001",
  "entity_type": "diagnosis",
  "entity": "示例诊断甲",
  "question": "在出院阶段，现有病历是否支持以原文所记确定程度记录此项诊断？",
  "qc_status": "insufficient_evidence",
  "patient_evidence": [
    {
      "quote": "示例指标阳性",
      "relation": "context",
      "reason": "",
      "source_path": "检查检验记录[0].检查结果",
      "localization_status": "matched",
      "candidate_paths": []
    }
  ],
  "guideline_evidence": [],
  "missing_information": ["缺少支持示例诊断的完整临床上下文"],
  "assessment_basis": "general_model_knowledge",
  "provisional": true,
  "evaluation_scope": "current_encounter",
  "reason": "合成指标不能独立确认该合成诊断。",
  "suggestion": "请由临床专业人员复核完整资料。"
}
```

若同一 quote 在两个字段出现，patient_evidence 将为 ambiguous，candidate_paths 列出两个路径，HTTP 省略 source_path；若 quote 不存在则为 not_found、candidate_paths=[]，HTTP 同样省略 source_path。两种情形均不因定位状态单独改写 qc_status。

## 7. 失败与兼容边界

模型返回无效 JSON、额外字段、错误枚举，或整批目标集合不符，会使该批降级为 unable_to_assess。单项规范编号越权或确定结论缺乏对应关系的独立证据，则该项降级。隐私核验失败及无法识别的结构化输入不产生正常质控报告。

纯文本接口仍使用 ClinicalExtraction、Diagnosis、Surgery、Medication、PatientEvidence、ReferencedAssessment、Assessment、QCItem。它采用证据编号目录及原文引用校验，而非本文的结构化块引用定位协议。两条活跃流程共存不意味着已废弃的结构化二次抽取适配器或旧 source_path 修复逻辑仍需保留；删除旧代码时应同时迁移仅覆盖旧实现的测试及调试脚本。
