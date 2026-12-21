# Clinical Evidence QC

临床病历信息抽取与诊断、手术/操作、药品证据链的辅助质控 MVP。输出是模型一般医学知识支持的初步建议，不代替医生或药师判断。

## 目录

- `src/clinical_qc/api.py`：FastAPI 接口
- `schemas.py`：Pydantic 请求、抽取和响应结构
- `llm.py`：OpenAI-compatible JSON 调用、超时、校验和错误处理
- `knowledge.py`：本地 TXT/Markdown 规范与来源元数据检索
- `service.py`：抽取、分类型评价、引用核验及失败降级
- `prompts.py`：当前结构化批次的公共规则和三类专属提示词
- `legacy_prompts.py`：仍可调用的纯文本兼容提示词
- `block_qc.py`：目标构建、并行批次评价和证据定位
- `data/cases/`：虚构示例病例
- `data/guidelines/`：人工核实的本地规范（未添加真实规范时为空）
- `data/patient_medicalrecord_2017_06.xls`：本地源数据，不应提交或发送给外部模型
- `scripts/extract_test_cases.py`：本地去标识化抽样工具
- `tests/fixtures/patient_records/records.jsonl`：从源表抽取的 12 条去标识化测试记录
- `tests/`：Mock LLM 离线测试

## 安装与配置

```bash
export PATH="$HOME/.local/bin:$PATH"
uv sync
cp .env.example .env
```

在 `.env` 设置 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`。默认禁止外发病例；仅在取得相应授权后设置 `ALLOW_EXTERNAL_LLM=true`。可设置 `LLM_TIMEOUT_SECONDS`，默认 60 秒。不要提交密钥或原始病历。

测试数据可由源 XLS 在本机重新抽样：

```bash
uv run python scripts/extract_test_cases.py --count 12
```

默认拒绝覆盖已有样本；需明确传入 `--force` 才覆盖。输出应先由数据管理人员复核去标识化效果。

## 启动与调用

```bash
uv run uvicorn clinical_qc.api:app --host 127.0.0.1 --port 8001
curl http://127.0.0.1:8001/health
curl -X POST http://127.0.0.1:8001/qc/medical-record \
  -H 'Content-Type: application/json' \
  --data-binary @data/cases/full_e2e_synthetic.json
```

`POST /qc/medical-record` 对结构化输入返回清洗后病历、评价目标及`diagnosis_results`、`surgery_results`、`medication_results`。`POST /qc/diagnosis` 保留诊断专用响应。
每项评价包含 `qc_status`、病历原文引用、可选本地规范引用、`assessment_basis`、`provisional`、理由和建议。状态为 supported / contradicted / insufficient_evidence / unable_to_assess。

## 测试

```bash
uv run pytest
```

测试使用本地 mock，不需要模型密钥或网络；源表抽样记录不会发送到模型服务。

## 限制

模型配置以部署环境为准，当前本地规范库未装载人工核实的医学规范；一般模型知识判断均标记为 provisional，需医生/药师复核。引用核验只能确认文本片段存在，不能证明判断正确、规范权威或适用。药物评价不能替代处方审核、药师核对或患者用药指令。不得在未获授权时将真实病历发送至外部服务。

结构化输入直接进入三类批次评价，不经过模型二次抽取。默认每批6个目标、最多4路并发，可用 QC_BATCH_TARGETS / QC_MAX_PARALLEL 配置。

模型只返回 quote / relation / 可选 reason，不生成证据路径。程序逐字检索临床字段，定位结果为 matched / ambiguous / not_found；定位不到或有歧义不降级临床评价，也不代表引用已核实。结构错误、目标集合不一致、确定结论缺少对应方向证据等检查仍保留。

模型输入、输出、接口结果和字段来源见 [当前模型契约](docs/model_contract.md)。完整性与值域检查由上游负责，本服务不扩展该范围。P0 报告目前不注入模型输入。

纯文本 content 输入暂保留兼容流程：模型抽取后按证据编号评价，提示词隔离在 legacy_prompts.py；其抽取引用不合法时最多纠正重试一次。不要将这条兼容流程与当前结构化批次机制混用。
