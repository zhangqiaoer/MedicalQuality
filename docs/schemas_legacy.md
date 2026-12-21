> 药品和手术字段已在 2026-10-31 按实际数据调整，最新映射及模型输入请先阅读 [药品、手术与LLM输入](medication_procedure_schema.md)。下文早期相关字段示例以此更新为准。

# 沿一次病例质控请求理解数据模型

本文对应 `src/clinical_qc/schemas.py` 和 `service.py`。阅读顺序与服务处理请求的顺序一致：先看一份病历如何进入系统，再看它如何成为待评价对象和证据，最后看模型判断如何变成可核对的接口结果。文中的病例和实体均为虚构，只用于解释结构，不构成医学判断。

## 先看主线：一份病历如何变成一份报告

```mermaid
flowchart TD
    A[CaseRequest：病例原文] --> B[抽取 LLM]
    B --> C[ClinicalExtraction：诊断、操作、药品和临床事实]
    C --> D{原文引用是否匹配}
    D -->|首次不匹配| E[依据原病历纠正一次]
    E --> D
    D -->|仍不匹配| F[HTTP 503：不生成报告]
    D -->|匹配| G[逐项处理诊断、操作和药品]
    G --> H[本地检索：GuidelineEvidence]
    G --> I[已核验的 PatientEvidence]
    H --> J[为本次评价建立证据编号目录]
    I --> J
    J --> K[评价 LLM 返回 ReferencedAssessment]
    K --> L{编号及评价约束是否通过}
    L -->|通过| M[编号映射为原文：Assessment]
    M --> N[添加对象身份和判断依据：QCItem]
    L -->|失败| O[该项 QCItem 标为 unable_to_assess]
    N --> P[按三类分组：QCResponse]
    O --> P
```

同一个病例会先整体抽取一次，再对抽取出的每个对象分别评价。`Diagnosis`、`Surgery`、`Medication` 表示“正在检查什么”；`PatientEvidence` 和 `GuidelineEvidence` 表示“拿什么来检查”。`ReferencedAssessment` 是模型交回的内部格式，`Assessment` 是服务解析后的中间结果，`QCItem` 才是外部调用方看到的一条评价。

## 1. 请求进入系统：CaseRequest 确定身份、文书背景和事实来源

调用方将病例提交给 `POST /qc/medical-record`。例如：

```json
{
  "case_id": "DEMO-001",
  "record_type": "discharge_summary",
  "content": "虚构示例。2017年6月1日记录：诊断为示例诊断甲；患者诉示例症状甲；检查提示示例指标阳性。2017年6月2日拟行示例手术甲。医嘱：示例药品甲5mg口服，每日一次，疗程3天，用于示例治疗目的。"
}
```

这三个字段在后续流程中承担不同职责。`case_id` 是请求与报告的关联键，最终会回到响应中；它没有参与医学判断的含义，也不必是真实患者号。`record_type` 告诉模型正在阅读哪类文书，例如出院小结或完整病历；目前它是自由字符串，没有固定枚举，也没有按它切换的专门处理分支。`content` 才是病例事实来源，后续所有病历引用都必须能在这里找到。

三个字段均必填。`case_id` 长度为 1–200 字符，`record_type` 为 1–100 字符，`content` 为 1–100000 字符。API 本身不会把正文日期替换掉；输入保留原始日期，后续就可以引用这些日期。

在进入业务流程前，Pydantic 先按公共基类 `Model` 校验结构。`Model` 没有业务字段，`model_config` 是配置而非 JSON 内容：其中 `extra="forbid"` 拒绝未声明字段，`str_strip_whitespace=True` 去除字符串首尾空白，但不删除内部换行或空格。这些规则也适用于下文的其他模型。请求缺少必填字段、包含额外字段或超过长度限制时，FastAPI 返回 HTTP 422，尚不会调用模型。

## 2. 第一轮模型调用：把正文拆成 ClinicalExtraction

抽取模型读入病例后，返回一个 `ClinicalExtraction`。它把内容分成四组：`diagnoses` 是诊断，`surgeries` 是手术或操作，`medications` 是用药，`evidence` 是可供评价引用的临床事实。四个字段分别是对应对象的列表，Schema 均允许省略并默认设为 `[]`。

针对上面的虚构正文，一份结构示例是：

```json
{
  "diagnoses": [
    {"name": "示例诊断甲", "quote": "诊断为示例诊断甲"}
  ],
  "surgeries": [
    {
      "name": "示例手术甲",
      "quote": "2017年6月2日拟行示例手术甲",
      "event_status": "planned",
      "date_quote": "2017年6月2日"
    }
  ],
  "medications": [
    {
      "name": "示例药品甲",
      "quote": "示例药品甲5mg口服，每日一次，疗程3天，用于示例治疗目的",
      "dose": "5mg",
      "route": "口服",
      "frequency": "每日一次",
      "duration": "3天",
      "indication": "示例治疗目的",
      "medication_status": "prescribed"
    }
  ],
  "evidence": [
    {"category": "symptom", "quote": "患者诉示例症状甲"},
    {"category": "test", "quote": "检查提示示例指标阳性"}
  ]
}
```

### 2.1 先识别待检查对象：Diagnosis、Surgery、Medication

`Diagnosis` 中的 `name` 用来标识诊断、检索相关规范，并在结果中显示；`quote` 保存这项诊断在病历中的记载。两者都是必填、至少一个字符的字符串。这里的“记载了某诊断”只确定评价对象，不能仅凭诊断名称就认为该诊断得到支持。

`Surgery` 同样用必填且非空的 `name` 和 `quote` 保存操作名称及其记载，但手术有时间状态，因此还需要必填的 `event_status`。原文“拟行”应对应 `planned`，不能作为已实施手术；`performed` 表示已实施，`history` 表示既往手术或操作，`unclear` 表示记录不足以确定状态。`date_quote` 额外保留原文中的日期或时间表达，供评价时核对先后关系。它是可省略的字符串，默认 `null`，不是自动转换后的日期对象，也没有固定日期格式要求。

`Medication` 不仅要知道药名，还要保留记录到的用法。它的 `name`、`quote` 必填且非空，用来确定药品及可回看的原文。`dose` 保存剂量和单位，`route` 保存给药途径，`frequency` 保存频次，`duration` 保存疗程，`indication` 保存病历明确记载的用药目的。这五项均为可省略的字符串，默认 `null`：记录没有说明，就保持未知，不根据药名补齐。它们不是专门的数值、单位或时间类型，例如 `dose="5mg"` 并不意味着系统已经完成剂量换算或合理性确认。

用药还需要必填的 `medication_status`，以免把历史用药与当前医嘱混淆：`administered` 表示已给药，`prescribed` 表示已开具或医嘱用药，`home_medication` 表示入院前或居家用药，`stopped` 表示已停用，`unclear` 表示状态不明。上例中“医嘱”支持的是 `prescribed`，不能据此推断已经实际服药。

### 2.2 再整理可引用事实：PatientEvidence

`evidence` 中的每项都是 `PatientEvidence`，而不是评价结论。它只有两个必填字段：`category` 将事实归入 `symptom`（症状）、`sign`（体征）、`test`（检查或检验）、`history`（病史）、`allergy`（过敏史）或 `other`（其他临床信息）；`quote` 则保存至少一个字符的连续原文。

将事实单独放进 `evidence`，是为了让同一项检查可以被多个诊断、手术或药品评价复用。上例的“检查提示示例指标阳性”在这里仅是一个已记载事实，并不自动支持某个对象。支持关系要到评价阶段才建立。引用还应保留否定、时间和主体上下文，避免把“未见异常”截成“异常”。

空列表只表示这次没有抽取出对应条目，不足以证明患者没有相关诊断、手术或用药。尤其四个列表都有默认值，格式校验通过并不证明抽取完整。

## 3. 进入评价前：确认抽取结果真的来自这份病历

拿到 `ClinicalExtraction` 后，服务不会立即相信其中的引用。`_validate_extraction` 会检查每个诊断、手术、药品的 `quote`，每个 `PatientEvidence.quote`，以及非空的 `Surgery.date_quote`，是否逐字出现在 `CaseRequest.content` 中。

这一关解决的是“引用能否在原文定位”。例如模型把“检查提示示例指标阳性”改写为“示例指标检查为阳性”，语义可能相近，但不是原文，就不能直接通过。首次出现这种问题时，服务把原病历和未核实的上一轮抽取结果送给模型纠正一次，要求修正或删除无效引用；修正后仍需再次通过相同校验。第二次仍失败则返回 HTTP 503，不产生质控报告。模型请求失败或抽取 JSON 不符合 Schema 时也不会生成报告；当前引用纠正机制仅针对已成功解析但引用不匹配的抽取结果。

这里的逐字检查不会验证每个可选用药属性的语义，也不能证明模型没有漏掉内容。它只为下一步建立一个引用可核对的事实集合。

## 4. 为每个对象补充本地依据：GuidelineEvidence

通过原文核验后，服务分别遍历诊断、手术和药品，按每个对象的 `name` 调用本地关键词检索。同类对象目前按名称不区分大小写去重，所以同名药品的不同用法、同名手术的不同时间暂不会产生多条独立评价。

检索命中的每个段落用 `GuidelineEvidence` 表示。它的 `guideline_id` 用来标识段落，当前由检索模块拼成“文件名:段落序号”；`name` 告诉调用方是哪份规范，`source` 给出可追溯出处，`version` 说明规范版本。真正供评价引用的文字放在 `quote` 中。上述五项均必填，其中 `quote` 至少一个字符；其余四项在此 Schema 中只是字符串，非空要求主要由规范元数据读取环节约束。

另外三个字段帮助说明规范的性质和时间范围。`synthetic` 是布尔值，默认 `false`；为 `true` 时表示合成测试知识，正常服务的检索会排除它。`valid_from` 和 `valid_to` 分别保存适用起始、截止日期，均为可省略字符串，默认 `null`。建议使用 ISO 日期，但当前 Schema 不解析日期，检索模块也不会自动按病例日期过滤，因此不能把填了有效期等同于已经确认时间适用性。

这些字段都来自本地文件和元数据，而不是让评价模型临时编写。没有检索结果时，后续规范证据目录就是空列表；当前流程仍允许基于模型一般知识初筛，并在结果里说明依据类型。

## 5. 让模型建立支持关系：ReferencedAssessment 只选择证据编号

现在服务同时具备待评价对象、完整病历、已核验的病例证据和检索到的规范。为了避免评价模型再次改写原文，服务先建立两个临时目录：

```json
{
  "patient_evidence_catalog": [
    {"evidence_id": 0, "category": "symptom", "quote": "患者诉示例症状甲"},
    {"evidence_id": 1, "category": "test", "quote": "检查提示示例指标阳性"}
  ],
  "guideline_evidence_catalog": []
}
```

这是发送给评价模型的内部上下文片段，目录本身不是 `schemas.py` 中的独立模型。`evidence_id` 是本次目录从 0 开始的列表索引，不是患者号、病例编号或跨请求稳定标识。病例目录来自 `ClinicalExtraction.evidence`；规范目录来自本次检索结果。两个目录的编号空间相互独立。

评价模型收到的上下文还包括 `case`（原病例）、`entity`（本次待评价实体）和 `extracted_information`（完整抽取结果）。诊断、手术和药品使用各自的评价提示词，但统一返回 `ReferencedAssessment`：

```json
{
  "qc_status": "unable_to_assess",
  "patient_evidence_ids": [1],
  "guideline_evidence_ids": [],
  "reason": "示例实体没有可核实的医学定义，无法据此判断合理性。",
  "suggestion": "该示例仅说明数据结构。"
}
```

在这里，`patient_evidence_ids` 表示模型选择了哪些病例事实，`guideline_evidence_ids` 表示它实际使用了哪些本地条款。两个字段都是必填列表，即使没有引用，也必须返回 `[]`；每项必须是严格非负整数，字符串 `"1"`、布尔值 `true` 和负数均不接受。是否超出目录长度由服务另外检查。

`qc_status` 是模型的单项状态选择。`reason` 解释证据如何关联到判断、还缺什么信息或为什么不能判断；`suggestion` 给出对应质控建议。这三个字段同样必填，其中 `reason` 和 `suggestion` 必须是非空字符串。模型只返回编号，不返回重新抄写的引用对象；这里也不会把一般医学知识伪装成本地规范编号。

## 6. 把模型选择变成可核对证据：Assessment

模型提交 `[1]` 后，服务先检查 1 是否真的存在于病例证据目录，再将它映射回原来的第二个 `PatientEvidence`。重复编号会按首次出现顺序去重，原始对象的类别和文字保持不变。规范编号使用同样的办法处理。

映射后的结果用内部模型 `Assessment` 承接。`qc_status`、`reason`、`suggestion` 承接模型的判断、理由和建议，均必填，后两者仍要求非空；`patient_evidence` 变成已核验的 `PatientEvidence` 对象列表，`guideline_evidence` 变成检索到的 `GuidelineEvidence` 对象列表。这两个列表在 Schema 中可省略、默认 `[]`，实际构造时由服务显式填入。

以上例为例，映射后的 `patient_evidence` 就是：

```json
[
  {"category": "test", "quote": "检查提示示例指标阳性"}
]
```

`ReferencedAssessment` 解决模型“选择哪条证据”的问题，`Assessment` 则为后续 API 组装提供完整引用。外部调用方无需再拿编号查找原文。

如果编号越界、评价 JSON 无效或模型请求失败，该项不会形成正常的 `Assessment` 结果，而是直接构造一个 `unable_to_assess` 的 `QCItem`。此外，`supported` 和 `contradicted` 至少要引用一条病例证据；没有病例证据的这两类结论也会被拒绝。单项失败不阻断其他对象的处理。

## 7. 把评价绑定到具体对象：QCItem 与 QCStatus

`Assessment` 还没有说明自己在评价哪个对象。服务将它包装为 `QCItem`，加入必填的 `entity_type` 和 `entity`：前者只能是 `diagnosis`、`surgery` 或 `medication`，后者来自当前实体的 `name`。例如同一个检查事实可以出现在不同 `QCItem` 中，但每项的对象和结论各自独立。

其余字段形成一条完整的解释链。`qc_status` 给出状态，`patient_evidence` 和 `guideline_evidence` 展示实际引用，`reason` 解释证据与结论之间的关系，`suggestion` 说明后续质控动作。两个证据列表默认 `[]`；`qc_status`、`reason`、`suggestion` 必填。需要注意，`QCItem` 自身对 `entity`、`reason`、`suggestion` 只是普通字符串校验，没有额外最小长度；正常模型评价在上一层已对理由和建议要求非空，技术降级结果则由服务固定构造。

`qc_status` 使用 `QCStatus` 字符串别名，四个取值应结合证据和理由理解：

| 状态 | 在这条证据链中表示什么 |
| --- | --- |
| supported | 已提供的病例证据支持这项初步判断。 |
| contradicted | 已有明确矛盾证据；病历没记载不等于矛盾。 |
| insufficient_evidence | 当前证据不足以充分论证，通常还需要关键检查、背景或记录。 |
| unable_to_assess | 当前无法评价，既可能是医学信息不足，也可能是模型调用、格式或引用校验失败。 |

因此，不能把 HTTP 200 中所有 `unable_to_assess` 都理解成医学判断。应继续看 `reason`：技术失败时，当前服务填入统一原因“模型评价失败或引用核验未通过，无法完成初步评价。”，同时给出相应复核 `suggestion`。

`QCItem` 还通过必填的 `assessment_basis` 说明依据来源。如果实际引用的 `guideline_evidence` 为空，服务设为 `general_model_knowledge`；如果确实引用了本地规范，则设为 `local_guideline_and_general_model_knowledge`。这个字段由服务根据引用计算，不能用它推断模型内部只使用了哪种知识，更不能把前者当成已有指南支持。

最后，`provisional` 是布尔值，Schema 默认 `true`，当前服务也固定输出 `true`，表示结果是初步评价。Schema 并没有把它限制成只能为 true 的 Literal；这是当前业务构造的行为。

## 8. 把所有单项结果放回病例：QCResponse 和 DiagnosisOnlyResponse

当各个对象处理完成，`POST /qc/medical-record` 将它们组装成 `QCResponse`。其中 `case_id` 回填请求标识；`extracted_information` 保留经过原文核验的 `ClinicalExtraction`，让调用方同时看见“抽取了什么”；`diagnosis_results`、`surgery_results`、`medication_results` 则分别装入三类 `QCItem`，让调用方看见“逐项怎样评价”。

这五个字段都必填。三个结果列表即使没有条目也会明确返回 `[]`，不会通过缺失字段表达“没有相关对象”。最终响应关系可以这样读：

```text
QCResponse
├─ case_id：回到原请求
├─ extracted_information：完整抽取结果
│  ├─ diagnoses：被识别的诊断
│  ├─ surgeries：被识别的手术或操作
│  ├─ medications：被识别的药品和用法
│  └─ evidence：可复用的原文事实
├─ diagnosis_results：每个诊断的 QCItem
├─ surgery_results：每个手术或操作的 QCItem
└─ medication_results：每个药品的 QCItem
```

如果调用 `POST /qc/diagnosis`，响应类型改为 `DiagnosisOnlyResponse`。其 `case_id`、`extracted_information`、`diagnosis_results` 三个字段同样必填；完整抽取仍可能含手术和药品，但服务只评价诊断，因此响应没有另外两个结果分组。

两个响应都不再包含 `notice`。HTTP 200 表示返回结构完整，并不承诺每项都能得出支持或反对结论；单项技术失败也可以随其他结果一起返回。相反，抽取阶段无法得到经过核验的病历结构时，返回的是 HTTP 503 错误体，而不是一份空的正常报告。

## 9. 请求前可单独检查的支路：HealthResponse

`GET /health` 不进入上面的抽取和评价流程，也不会调用 LLM。它返回 `HealthResponse`，其中 `status` 默认且只能为 `"ok"`，说明健康检查路由能响应；`llm_configured` 是必填布尔值，只检查模型地址、密钥和名称是否都非空；`external_llm_enabled` 也是必填布尔值，反映 `ALLOW_EXTERNAL_LLM` 是否为 true。

这个开关名称虽然包含 external，但当前实现会统一控制本机和其他地址的模型调用，所以本机部署也需要开启。它不能说明实际数据是否发往外网。类似地，`llm_configured=true` 不能证明模型名称正确、认证通过或推理可用，真正的联调仍要走一次完整质控接口。

## 用这条主线定位问题

如果请求直接返回 422，先检查 `CaseRequest` 及公共 `Model` 规则；如果返回 503，检查抽取调用、`ClinicalExtraction` 格式和原文核验；如果返回 200 但某些对象无法评价，沿着该项 `QCItem.reason` 继续区分信息不足和技术降级。需要核对证据时，从结果中的 `patient_evidence` 和 `guideline_evidence` 回到原文，而不必依赖模型生成的描述性理由。

当前数据模型能约束格式、引用是否存在以及编号是否有效，不能单独证明抽取完整、临床推理正确或规范在历史病例日期上适用。阅读和使用报告时，应把这几类检查分别理解。
