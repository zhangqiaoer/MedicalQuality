# MedicalQuality 临床证据链质控系统

这是一个面向结构化住院病历的**临床证据链辅助质控系统**，围绕诊断、手术/操作、药品三类对象，核查病历内部逻辑一致性以及各项临床结论的证据充分性与来源可追溯性。

系统支持在页面或接口中提交结构化病历（或纯文本病历），自动完成**本地隐私清洗 → 确定性 P0 一致性检查 → 评价目标构建 → 分批并行模型评价 → 原文引用定位核验 → 质控结论输出**，为医生、药师及病案质控人员提供可复核的初步辅助建议。

页面顶部与任务栏可切换五种调试任务：**内容逻辑质控**、**诊断证据质控**、**手术证据质控**、**药品证据质控**与**完整证据质控**；其中“内容逻辑质控”不调用模型，仅执行本地规则检查，其余任务调用后端模型且仅提交已授权病例。

本地入口：启动服务后打开 [Gradio 页面](http://127.0.0.1:7865/) · [Swagger 接口文档](http://127.0.0.1:8010/docs) · [健康检查](http://127.0.0.1:8010/health)。

## 项目目录结构

```text
MedicalQuality/
├── .gitignore                                      忽略密钥、虚拟环境、本地数据、日志、生成产物与系统文件
├── README.md                                       项目说明、质控流程与运行方法
├── pyproject.toml                                  项目依赖、pytest 与 hatch 打包配置
├── uv.lock                                         uv 锁定的依赖版本
├── .env.example                                    模型服务地址、密钥与外部调用授权开关模板
├── start_api.sh                                    FastAPI 启动脚本（默认 127.0.0.1:8010）
├── start_ui.sh                                     Gradio 页面启动脚本（默认 0.0.0.0:7865）
├── src/clinical_qc/
│   ├── api.py                                      FastAPI 入口与 6 个质控/检查接口
│   ├── schemas.py                                  请求、抽取、评价、报告 Pydantic 模型与状态枚举
│   ├── service.py                                  MedicalRecordQC：清洗、校验、纯文本兼容流程与评价编排
│   ├── block_qc.py                                 结构化主流程：目标构建、分批并行、引用定位与结果回填
│   ├── privacy.py                                  本地隐私清洗与最小化策略（字段白名单 + 叙事替换）
│   ├── consistency.py                              P0 确定性一致性检查（不调用模型、不做医学推断）
│   ├── structured_adapter.py                       结构化包装解开、source_path 取值与 quote 校验
│   ├── knowledge.py                                本地规范与药品字典检索（合成规范默认隔离）
│   ├── llm.py                                      OpenAI 兼容客户端：strict JSON Schema、超时与安全报错
│   ├── prompts.py                                  结构化主流程提示词（公共规则 + 诊断/手术/药品专用规则）
│   └── legacy_prompts.py                           纯文本兼容流程提示词（与主流程隔离）
├── frontend/
│   ├── gradio_app.py                               Gradio 调试页面（仅通过 HTTP 调用后端）
│   ├── styles.css                                  页面样式
│   └── assets/pku-logo.png                         页面徽标
├── scripts/
│   ├── clean_model_inputs.py                       复用隐私策略的批量模型输入清洗 CLI
│   ├── extract_test_cases.py                       从本地源表去标识化抽样（产物仅留本地）
│   ├── internal_consistency_check.py               与 API 同源的本地 P0 检查 CLI
│   ├── make_p0_conflict_fixtures.py                生成逐规则 P0 冲突测试副本
│   ├── verify_p0_conflict_fixtures.py              通过本地 API 验证冲突样例命中
│   ├── generate_contract_examples.py               生成三类模型请求/响应契约示例（产物默认忽略）
│   ├── generate_consistency_html.py                生成可读的一致性检查 HTML 报告
│   └── test_clean_pipeline.py                      10 例样例的清洗与模型载荷审计脚本
├── tests/
│   ├── test_*.py                                   pytest 离线回归测试（Mock LLM，共 93 项用例函数）
│   └── fixtures/
│       ├── patient_records/records.jsonl           12 条人工编写的合成病历样例
│       └── guidelines/                             合成规范样例（默认不参与检索）
└── docs/
    ├── images/
    │   ├── ui-overview.png                         页面总览截图
    │   └── ui-consistency-result.png               内容逻辑质控结果截图
    ├── model_contract.md                           结构化模型契约与对外响应约定
    ├── structured_qc_pipeline.md                   沿一次结构化住院病历请求理解质控接口
    ├── schemas.md                                  当前数据模型与数据流说明
    ├── schemas_legacy.md                           早期数据模型说明（历史参考）
    ├── model_input_cleaning.md                     模型输入清洗与审计说明
    ├── privacy_p0_pipeline.md                      清洗与 P0 一致性接口数据流
    ├── medication_procedure_schema.md              药品、手术对象与 LLM 输入映射
    ├── structured_outputs.md                       JSON Schema 请求模式说明
    └── frontend_debug.md                           前端调试与迁移说明
```

## 界面预览

### 页面总览

![页面总览](docs/images/ui-overview.png)

左侧为病例输入区（任务选择、样例加载、病例关联号与结构化病历 JSON 编辑），右侧为质控结果区（执行状态、统计指标及内部一致性 / 临床评价 / 诊断质控 / 手术质控 / 药品质控 / 证据明细分页）。

### 内容逻辑质控结果

选择“内容逻辑质控”并加载清洗后的样例 `001_MODEL-001.json` 后执行，全程不调用模型（耗时 `0.03 秒`，`/qc/internal-consistency`），返回 12 条记录提示，其中 0 条高优先级、0 条需复核、0 条临床目标；下方表格按规则编号、级别、类别、说明与来源路径逐条列出时间范围等确定性检查结果。

![内容逻辑质控结果](docs/images/ui-consistency-result.png)

### 1. 内容逻辑质控（`/qc/internal-consistency`）

无需调用大模型即可在本地完成隐私清洗与 P0 确定性规则核查（示例耗时 `0.05 秒`）。返回记录提示总数及「内部一致性」明细表（如 `T-005` 时间范围提示），并精确给出每条提示对应的病历 `来源路径`。

![内容逻辑质控](docs/images/qc-internal-consistency.jpg)

### 2. 诊断证据质控（`/qc/diagnosis`）

针对病历中的每项临床诊断（`D001`–`D005`）逐一检索病历上下文与指标证据，给出 `supported`（证据充分）或 `insufficient_evidence`（证据不足）判定，并输出完整的临床依据说明。

![诊断证据质控](docs/images/qc-diagnosis.jpg)

展开查看每条诊断的详细依据（如影像学改变、既往病史、CRP/HbA1c 等实验室指标，以及证据不足的具体原因）：

![诊断质控依据详情](docs/images/qc-diagnosis-detail.png)

### 3. 手术证据质控（`/qc/surgery`）

识别并审核病历中的手术及操作项目（如 `S001` `EMR(经肠镜大块粘膜切除术) + APC氩气烧灼处理`），结合术前评估、手术记录与病史给出 `supported` 判定及依据。

![手术证据质控](docs/images/qc-surgery.jpg)

### 4. 药品证据质控与说明书溯源（`/qc/medication`）

以具体用药医嘱为单位审核适应症、用法用量与禁忌症，表格展示模型判断、模型原始依据、模型原始建议、模型待核对项、候选数，并提供可交互的「模型原始引用药品名」按钮。

![药品证据质控](docs/images/qc-medication.jpg)

点击引用药名或通过下拉框选择候选（`MED-` 编号），可在下方直接查看完整药品说明书原文（英文名、适应症、注意事项、禁忌症、用法用量、制剂与规格）及知识库来源与版本：

![药品知识库原文追溯](docs/images/qc-medication-doc.png)

### 5. 完整证据质控与证据明细溯源（`/qc/medical-record`）

端到端联合执行规则检查与诊断、手术、药品三类并行评价，在「临床评价」标签页统一汇总全部临床目标（如示例共 7 项）的判定结果与核心依据：

![完整证据质控](docs/images/qc-medical-record.jpg)

切换至「证据明细」标签页，可逐条查看每个临床对象与病历原文片段的关联关系（`supports` / `context`）、`来源路径`（如 `手术及操作记录[0].手术经过`、`病程记录[3].病情描述`、`检查检验记录[4].检查结果`）及原文摘录，实现全链路可追溯：

![证据明细溯源](docs/images/qc-evidence-detail.jpg)

> 截图中的样例与结果来自已清洗的本地测试样例，仅用于界面与接口功能展示，不代表真实患者临床结论。

## 功能概览

| 调试任务 / 接口 | API `mode` | 规则与依据 | 输出 |
| --- | --- | --- | --- |
| 内容逻辑质控 `/qc/internal-consistency` | 不调用模型 | 本地隐私清洗 + P0 确定性规则（性别年龄、时间顺序、住院天数等） | `cleaning_summary`、`consistency_report`（含 `rule_id`、`severity`、`source_paths`） |
| 诊断证据质控 `/qc/diagnosis` | 结构化主流程 | 诊断目标构建 + 模型分批评价 + 本地规范（若有） | `diagnosis_results`，仅返回诊断类结果 |
| 手术证据质控 `/qc/surgery` | 结构化主流程 | 手术/操作对象映射 + 事件状态与时间上下文 | `surgery_results`，区分已实施/计划/既往 |
| 药品证据质控 `/qc/medication` | 结构化主流程 | 以具体用药医嘱为单位，不按药名粗暴合并 | `medication_results`，附药品资料引用 |
| 完整证据质控 `/qc/medical-record` | 结构化主流程 | 诊断 + 手术 + 药品三类并行评价 | 清洗摘要、P0 报告与三类结果完整返回 |
| 纯文本兼容流程 `/qc/medical-record` | `content` 输入 | 抽取 → 原文引用校验（失败最多纠正一次）→ 按证据编号评价 | 三类结果；抽取或评价失败返回 503，不输出不可靠结论 |
| 健康检查 `/health` | — | 读取环境配置 | `status`、`llm_configured`、`external_llm_enabled` |

- **结构化主流程**：解开 `structured_result` / `structured_input` 包装 → 本地隐私清洗与自动核验 → P0 检查 → 构建评价目标 → 按类别分批并行调用模型（默认每批 6 个目标、最多 4 路并发）→ 程序逐字定位引文 → 回填响应。
- **默认拒绝的隐私策略**：仅按临床章节白名单投影字段，删除身份联系方式、医务人员姓名、费用及机构行政信息；清洗核验未通过直接阻止模型调用；`ALLOW_EXTERNAL_LLM` 默认 `false`。
- **原文可追溯**：模型只返回 `quote` / `relation`，不生成证据路径；程序定位结果为 `matched` / `ambiguous` / `not_found`，非逐字找回仅暴露 `matched_text` 供人工核对，不修改原始引文。
- **保守降级**：单条评价失败、引用核验不通过或结构错误时，仅该条降级为 `unable_to_assess`，不影响其余条目；无本地适用规范时仅作一般医学知识初筛并标记 `provisional=true`。

## 本地启动与接口概览

运行环境：Python 3.11+、uv、OpenAI 兼容 LLM 服务；模型通过外部 HTTP 调用，无需在本地下载权重。

```bash
export PATH="$HOME/.local/bin:$PATH"
uv sync
cp .env.example .env

# 终端一：启动 API（默认 127.0.0.1:8010，如需局域网访问可设 API_HOST=0.0.0.0）
bash start_api.sh

# 终端二：启动 Gradio 页面（默认 0.0.0.0:7865，可通过 MEDICAL_API_BASE_URL 指向后端）
bash start_ui.sh
```

使用 pip / venv 时：

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -e . pytest xlrd
cp .env.example .env
bash start_api.sh
bash start_ui.sh
```

编辑 `.env` 填入模型服务地址与密钥；**仅在取得相应授权后**才将 `ALLOW_EXTERNAL_LLM` 设为 `true`：

| 变量 | 说明 | 示例 |
| --- | --- | --- |
| `LLM_BASE_URL` | OpenAI 兼容服务地址 | `https://<llm-host>/v1` |
| `LLM_API_KEY` | 模型服务密钥（切勿提交 Git） | `sk-******` |
| `LLM_MODEL` | 模型名称 | `qwen3.8-27b` |
| `LLM_TIMEOUT_SECONDS` | 单次请求超时（默认 60） | `60` |
| `ALLOW_EXTERNAL_LLM` | 外部模型调用授权开关（默认 `false`） | `false` |
| `LLM_MAX_TOKENS` | 最大输出 token（可选） | `2048` |
| `LLM_ENABLE_THINKING` | 思考模式开关（可选，按模型名适配参数） | `false` |
| `QC_BATCH_TARGETS` / `QC_MAX_PARALLEL` | 每批目标数与最大并发（默认 6 / 4，上限 20 / 16） | `6` / `4` |
| `API_HOST` / `API_PORT` | API 监听地址与端口（默认 `127.0.0.1` / `8010`） | — |
| `MEDICAL_API_BASE_URL` | 前端调用的后端地址 | `http://127.0.0.1:8010` |
| `GRADIO_SERVER_PORT` | Gradio 端口（默认 `7865`） | `7865` |

服务端提供以下 HTTP 接口：

- `GET /health`：返回服务状态、模型是否配置、外部调用是否已授权。
- `POST /qc/internal-consistency`：对结构化输入执行清洗与 P0 一致性检查，返回 `cleaning_summary` 与 `consistency_report`。
- `POST /qc/medical-record`：完整质控，返回诊断、手术/操作、药品三类结果。
- `POST /qc/diagnosis`：诊断专用兼容接口，仅返回 `diagnosis_results`。
- `POST /qc/surgery`：手术/操作专用接口。
- `POST /qc/medication`：药品专用接口。

请求体结构（结构化输入可省略 `content`，`structured_input` 与 `structured_result` 二选一）：

```json
{
  "case_id": "DEBUG-001",
  "record_type": "structured_inpatient_record",
  "structured_result": { "病史信息": {}, "诊断信息": {}, "用药记录": {}, "手术及操作记录": {}, "出院信息": {} }
}
```

```bash
# 健康检查
curl http://127.0.0.1:8010/health

# 内容逻辑质控（仅 P0 规则，不调用模型）
curl -X POST http://127.0.0.1:8010/qc/internal-consistency \
  -H 'Content-Type: application/json' \
  --data-binary @case_structured.json

# 完整证据质控（诊断 + 手术 + 药品，需授权模型）
curl -X POST http://127.0.0.1:8010/qc/medical-record \
  -H 'Content-Type: application/json' \
  --data-binary @case_structured.json
```

## 数据与隐私说明

| 字段 | 说明 |
| --- | --- |
| 输入类型 | 结构化住院病历 JSON（`structured_result` / `structured_input`）或纯文本病历 `content` |
| 默认数据来源 | 上游病历结构化工作流输出（本地 `data/` 目录，不纳入版本管理） |
| 本地规范 | `data/guidelines/`（人工核实的 TXT/Markdown 规范及元数据，仓库内仅保留合成测试样例） |
| 隐私策略 | 默认 `ALLOW_EXTERNAL_LLM=false`，未经授权不向任何外部模型服务发送病例 |
| 仓库排除项 | `.env`、`.venv/`、`data/`、`logs/`、`outputs/`、`backups/` 及真实病历衍生数据均已忽略，不提交 Git |

### 输入清洗与最小化规则

1. **章节白名单**：仅保留病历类型、患者基本信息、住院信息、病史信息、体格检查、诊断信息、检查检验记录、用药记录、手术及操作记录、病程/查房/会诊/护理记录、其他诊疗信息、出院信息；医疗机构信息、医务人员信息、住院费用、病案质量信息等整节删除。
2. **患者基本信息**：仅保留性别、年龄及新生儿相关体重字段。
3. **身份标识清洗**：先收集被删字段中的身份值，再扫描保留叙事文本，替换姓名、地址、证件号、电话、邮箱、签名等；`术者`、`麻醉医师`、`记录医生` 等人员字段一并移除。
4. **临床信息保留**：临床日期、剂量、检验值与单位不作通配替换；`case_id` 仅用于本地关联，不发送模型。
5. **自动核验**：清洗后若发现身份残留或临床日期异常丢失，自动核验失败并阻止模型调用；规则无法覆盖的无标签身份仍需受控人工复核。

### 本地数据目录结构

```text
data/                                          # 本地运行数据目录（默认忽略，不提交 Git）
├── guidelines/                                # 人工核实的本地医学规范（TXT/Markdown + 元数据）
│   └── Medicine/*_QC.json                     # 药品字典类规范
├── model_inputs_clean_complete10_20261030/    # 清洗后的结构化样例（前端“加载样例”来源）
├── p0_conflict_tests/                         # 人工注入 P0 冲突的测试副本（前端“冲突样例”来源）
├── workflow_structured_20_raw/                # 上游结构化工作流原始输出
└── patient_medicalrecord_2017_06.xls          # 本地源数据，禁止提交或外发
```

## 质控处理流程

```mermaid
flowchart TD
    A[结构化病历 JSON 输入] --> B[解开 structured_result / structured_input 包装]
    B --> C[本地隐私清洗与自动核验]
    C -- 核验未通过 --> X[阻止模型调用并返回错误]
    C -- 核验通过 --> D[本地 P0 确定性一致性检查]
    D --> E[构建评价目标：诊断 / 手术 / 用药]
    E --> F[按类别分批并行调用 LLM 评价]
    F --> G[程序逐字定位病历引文]
    G --> H[引用核验与结果保守降级]
    H --> I[回填 API 响应：清洗摘要 + P0 报告 + 三类结果]
```

### 结构化评价机制

- **目标构建（`block_qc.py`）**：诊断按“出院主要/其他/出院诊断 → 入院诊断 → 门急诊诊断”优先级归并；手术与用药以具体记录对象为单位，保留全部限定词与来源路径，不按名称粗暴合并。
- **分批并行**：默认每批 6 个目标、最多 4 路并发，可通过 `QC_BATCH_TARGETS`（上限 20）与 `QC_MAX_PARALLEL`（上限 16）调整。
- **模型职责边界**：模型只针对给定 `targets` 返回 `target_id`、`qc_status`、证据引用、`guideline_ids`、`missing_information`、`reason`、`suggestion`，不重新抽取整份病历，不生成证据路径。
- **引用定位**：程序对模型返回的 `quote` 在病历字段中逐字检索，结果为 `matched` / `ambiguous` / `not_found`；非逐字找回的引文仅暴露 `matched_text` 供人工核对，不修改原始引文。
- **规范使用**：存在本地适用规范时 `assessment_basis` 标记为 `local_guideline_and_general_model_knowledge`；无适用规范时仅允许保守使用一般医学知识并标记 `general_model_knowledge`，且所有结论 `provisional=true`。
- **纯文本兼容流程**：`content` 输入走抽取 → 原文引用校验（失败最多纠正重试一次）→ 按证据编号评价；抽取或评价失败时返回 503，不输出不可靠结论。

## 核心模块说明

| 模块路径 | 核心职责 |
| --- | --- |
| `src/clinical_qc/api.py` | FastAPI 入口，提供健康检查及病历、诊断、手术、药品、内部一致性接口 |
| `src/clinical_qc/service.py` | 质控编排器：输入准备、隐私核验、P0 报告、纯文本抽取兼容流程与单条评价降级 |
| `src/clinical_qc/block_qc.py` | 结构化主流程：评价目标构建、分批并行调度、引文定位、结果回填与待核对提示 |
| `src/clinical_qc/privacy.py` | 本地隐私清洗：章节白名单、敏感字段删除、叙事身份替换与自动核验 |
| `src/clinical_qc/consistency.py` | P0 确定性检查：性别年龄、时间顺序、住院天数等规则，输出 `ConsistencyReport` |
| `src/clinical_qc/structured_adapter.py` | 解开多层结构化包装、按 `source_path` 取值、校验 `quote` 与字段一致 |
| `src/clinical_qc/knowledge.py` | 本地规范与药品字典检索，合成规范默认不启用（需 `allow_synthetic=True`） |
| `src/clinical_qc/llm.py` | OpenAI 兼容客户端：strict JSON Schema、超时控制、禁止提交原始内容字段、安全错误信息 |
| `src/clinical_qc/prompts.py` | 结构化主流程提示词：公共规则 + 诊断/手术/药品三类专用规则 |
| `src/clinical_qc/legacy_prompts.py` | 纯文本兼容流程提示词，与结构化主流程隔离 |
| `frontend/gradio_app.py` | Gradio 页面：任务选择、样例加载、结果分栏展示与药品资料查看，仅通过 HTTP 调用后端 |
| `scripts/clean_model_inputs.py` | 批量清洗 CLI，与接口共用同一隐私实现，输出 `cleaning_report.json` 供本地审计 |

## 输出状态说明

- **质控状态（`qc_status`）**：`supported`（关键维度证据充分且无重要冲突）、`contradicted`（存在明确重要反对证据或内部冲突）、`insufficient_evidence`（无明确冲突但关键证据不足）、`unable_to_assess`（存在无法可靠解释的歧义或评价失败降级）。
- **评价依据（`assessment_basis`）**：`local_guideline_and_general_model_knowledge`（有本地适用规范）或 `general_model_knowledge`（仅一般医学知识）。
- **评价范围（`evaluation_scope`）**：`current_encounter` / `out_of_current_encounter` / `unknown`，既往手术等事件不当作本次住院已实施。
- **引用定位状态**：`matched`（唯一命中）、`ambiguous`（多位置候选）、`not_found`（未定位到），未定位不代表临床结论错误，但需人工核对。
- **P0 报告（`consistency_report.status`）**：`completed` / `not_applicable`（纯文本输入）；“P0 已执行”不等于“P0 全部通过”，报告可包含问题条目。

完整接口字段与数据流见 [docs/model_contract.md](docs/model_contract.md)、[docs/schemas.md](docs/schemas.md) 与 [docs/structured_qc_pipeline.md](docs/structured_qc_pipeline.md)。

## 测试

```bash
uv run pytest
```

测试全部使用本地 Mock LLM，不需要模型密钥或网络；合成病历样例与合成规范样例不会发送至任何模型服务。

## 引用与声明

- **医疗免责声明**：本系统输出仅为基于模型一般医学知识与本地规范条文的**初步辅助质控建议**，所有结论均标记 `provisional=true`，不构成正式临床诊断、治疗或处方审核依据，必须由医生、外科医生或药师结合完整病历与适用规范复核。药品评价不能替代处方审核、药师核对或患者用药指令，系统不给出可直接执行的停药、换药或调量指令。
- **隐私与合规声明**：真实病历属于敏感数据，默认禁止外发；仅在取得相应授权并完成去标识化与受控复核后，方可将病例提交至外部模型服务。仓库内不存放真实病历、密钥与本地运行产物。
- **规范时效声明**：使用历史病例时应注意医学规范的时间适用性；当前仓库未装载人工核实的完整规范库，缺少本地规范时仅作保守初筛并明确标注依据。

---

## Docker 部署与跨机器迁移

参考 `Text-to-ICD` 和 `copy-graph-query` 的部署方式：**镜像只包含运行环境依赖，业务代码通过挂载方式提供**（不打入镜像）。迁移到新机器时，只需携带「镜像包 + 项目代码 + `.env` + 启动脚本」即可直接启动。

### 1. 文件说明

| 文件 | 说明 |
|---|---|
| `Dockerfile` | 基于 `python:3.11-slim`（可通过 `BASE_IMAGE` 覆盖），使用 `uv` 配合 `pyproject.toml` + `uv.lock` 安装锁定依赖（`--frozen --no-dev --no-install-project`），设置 `PYTHONPATH=/app/src` |
| `.dockerignore` | 构建时忽略 `.venv`、`.env`、`data`、`logs`、`outputs`、`backups`、`tests` 等 |
| `docker-compose.yml` | 定义 `api`（`8010`）和 `ui`（`7865`）两个服务，镜像 `medical-qualityv1:env`；`./src` 与 `./frontend` 以只读挂载（`:ro`）进入容器，`./data`、`./logs`、`./outputs` 持久化挂载 |
| `docker_start.sh` | 一键管理脚本（`build` / `up` / `down` / `restart` / `logs` / `status` / `save`） |

### 2. 构建环境镜像

```bash
# 默认使用 python:3.11-slim + 清华源
bash docker_start.sh build

# 如需使用离线基础镜像（例如 /data/juronghui/saved_images/python3.14-slim.tar）：
docker load -i /data/juronghui/saved_images/python3.14-slim.tar
BASE_IMAGE=python:3.14-slim bash docker_start.sh build
```

### 3. 启动与管理服务

确保当前目录已配置 `.env`（可参考 `.env.example`）：

```bash
# 启动 API (8010) 和 Gradio UI (7865)
bash docker_start.sh up

# 查看状态 / 日志
bash docker_start.sh status
bash docker_start.sh logs

# 重启 / 停止
bash docker_start.sh restart
bash docker_start.sh down
```

启动后访问地址：
- API 接口：`http://<服务器IP>:8010`（健康检查：`GET /health`）
- Gradio 页面：`http://<服务器IP>:7865`

### 4. 跨机器迁移

在**源机器**导出环境镜像：

```bash
bash docker_start.sh save medical-qualityv1-env.tar
```

将镜像包与项目代码目录（含 `src/`、`frontend/`、`docker-compose.yml`、`docker_start.sh`、`Dockerfile`、`pyproject.toml`、`uv.lock`、`.env`）复制到**目标机器**同一目录，执行：

```bash
docker load -i medical-qualityv1-env.tar
bash docker_start.sh up
```
