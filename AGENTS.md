# AGENTS.md

## 1. 项目目标

项目名称：Clinical Evidence QC（临床证据链质控引擎）

项目目录：`/home/zhangyuan/mywork/Medical`

开发服务器：`Medicaltrain`（通过现有 SSH 配置连接）

实现一个最小可运行的医疗质控 API 服务。

核心流程：

**病例 JSON → 临床信息抽取 → 医学规范检索 → 临床证据分析 → 质控 JSON**

当前 MVP 实现诊断、手术/操作、药品三类证据链，并对完整病历进行信息抽取。质控仅为基于模型一般医学知识的初步辅助判断，必须标记为 provisional；真实规范可作为补充依据。

系统仅提供辅助质控建议，不代替医生作出临床判断。

## 2. 技术要求

- Python 3.11+
- FastAPI：HTTP 接口
- Pydantic：JSON 输入输出校验
- uv：依赖管理
- OpenAI-compatible API：调用 LLM
- 本地医学规范文件：提供知识依据
- pytest：基础测试

优先使用简单实现，不要过度设计。

## 3. MVP 功能

只实现以下流程：

1. **病例输入**：接收包含中文病历文本的 JSON。
2. **信息抽取**：使用 LLM 提取诊断、症状、体征和检查结果。
3. **知识检索**：对诊断、手术/操作和药品从本地医学规范中按关键词查找条款。
4. **合理性分析**：将病历证据与检索结果提供给 LLM；缺少本地规范时，可用模型一般医学知识进行保守初筛，并明确标记依据和 provisional。
5. **结果输出**：通过 API 返回完整抽取内容及诊断、手术/操作、药品三类结构化质控结果。

每项诊断的结果至少包含：

- 诊断名称
- 质控状态
- 病例证据
- 医学规范依据
- 分析理由
- 质控建议

质控状态使用：

- `supported`
- `contradicted`
- `insufficient_evidence`
- `unable_to_assess`

## 4. API 设计

使用 FastAPI，至少提供：

- `GET /health`：服务健康检查
- `POST /qc/medical-record`：完整病历抽取和诊断、手术/操作、药品三类证据链质控
- `POST /qc/diagnosis`：诊断专用兼容接口

接口接收 JSON，返回 JSON。

MVP 输入结构：

- `case_id`
- `record_type`
- `content`：中文完整病历文本

使用 Pydantic 定义请求和响应模型。

不需要前端，也不需要额外开发 CLI。

## 5. 医学知识与模型

模型通过 OpenAI-compatible API 调用。

配置使用 `.env`：

- `LLM_BASE_URL`
- `LLM_API_KEY`
- `LLM_MODEL`

医学规范存储于 `data/guidelines/`。

第一版支持少量人工核实的医学规范文本或 JSON，不需要完整知识库、向量数据库和复杂 RAG。

基本原则：

- 不编造患者病例内容。
- 不编造临床指南和医学规范。
- 诊断本身不能作为支持该诊断的唯一证据。
- 病例未记载不等于明确否定。
- 找不到规范时可基于模型一般医学知识作 provisional 初筛，但必须声明未使用本地规范；证据不足时返回无法评价。
- 输出应尽量包含可以核对的病历原文和医学规范出处。
- 使用历史病例时注意规范的时间适用性。
- 未经授权不得将真实患者病历发送至外部模型服务。

## 6. 项目结构

保持目录简洁：

- `src/clinical_qc/api.py`：FastAPI 接口
- `src/clinical_qc/schemas.py`：JSON 数据模型
- `src/clinical_qc/llm.py`：模型调用
- `src/clinical_qc/knowledge.py`：医学规范读取和检索
- `src/clinical_qc/service.py`：组织完整质控流程
- `src/clinical_qc/prompts.py`：LLM 提示词
- `data/cases/`：测试病例
- `data/guidelines/`：医学规范
- `tests/`：测试代码

根据实际情况可以调整文件，但不要创建大量空模块。

## 7. 开发与测试

- 优先保证 API 端到端可运行。
- 使用 `uv` 安装和管理依赖。
- 提供 `.env.example`，不要提交密钥。
- 使用 Mock LLM 测试完整流程；测试数据可从指定 XLS 抽取 10–20 条并在本地去标识化。
- 未获授权不得将真实病历发送给外部模型服务。
- 没有真实规范时，不得生成虚假医学结论。
- 编写必要的接口和流程测试。
- 运行 `uv run pytest`。
- README 只需说明项目功能、目录、安装、启动、接口及示例。
- 修改代码时保留现有用户文件和修改。

## 8. 当前不做

暂不实现：

- 数据库持久化
- 模型微调
- LangGraph / 多 Agent
- Neo4j / GraphRAG
- 大型向量知识库
- 数据库持久化
- 前端及用户系统
- Docker / 微服务
- 复杂的权限和任务系统

**优先完成诊断、手术/操作和药品证据链的最小闭环，并确认真实模型可在授权条件下运行。**
