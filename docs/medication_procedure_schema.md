> 更新：结构化主流程已改为记录块直传与分批评价，本文件中旧 extract_narrative / evidence_id / 单项字段映射描述仅供历史参考；当前接口以 [Schema数据流](schemas.md) 为准。

# 药品、手术对象与 LLM 输入（2026-10-31）

输入 structured_result 先经过清洗，再按每条用药记录、手术及操作记录建立对象。字段值直接取源字段；空字符串转为 null。用药状态缺失时为“未记录”，其余原始中文状态原样保留。日期或给药途径不代表执行证据，不能据此推断已经给药。

药品名称映射 name；药品规格映射 specification；单次剂量、给药途径、用药频次分别映射 dose、route、frequency；开始时间、结束时间分别映射 start_time、end_time；用药状态映射 medication_status。保留 source_path、quote 和生成的 medication_order_id，后者只是本次输入中的内部编号，不是医院真实医嘱号。duration 和 indication 只接受明确记载，不根据起止日期、药名补算或推断。

删除重复的 product_name，以及当前数据没有直接提供的 formulation、strength、event_time。specification 保留完整规格字符串，不擅自拆分浓度和单剂量。

手术名称取“手术及操作名称”，同时兼容旧“手术名称/操作名称”。编码、日期、级别映射 procedure_code、event_time、procedure_level；术前/后诊断映射 preoperative_diagnosis、postoperative_diagnosis；麻醉、切口及愈合等级映射 anesthesia_method、incision_class、wound_healing_grade；经过、所见、并发症和耗材映射 procedure_description、intraoperative_findings、intraoperative_complications、consumables。保留来源引用。原字段未明确事件分类或实施状态时，event_type=other、event_status=unclear，不把所有操作自动当作已实施手术。术者、助手、麻醉医师的姓名在清洗阶段删除。

源对象的 quote 仍为字符串：内容是该条清洗后记录的 JSON，用于现有统一引用校验；并非再次调用模型生成。后续展示可按 source_path 读取结构化源字段，不必直接显示带反斜杠的序列化字符串。

## 接下来模型收到什么

模型不一次接收原始工作流文件。第一次任务 extract_narrative 的 input 只有 narrative_segments 和 structured_context：片段包含 source_path、source_section、record_time、text；上下文包含 encounter、patient、record_type，均来自清洗数据。

每项评价任务 assess_diagnosis / assess_surgery / assess_medication 的 input 包含 encounter_context、target、entity、extracted_information、patient_evidence_catalog、guideline_evidence_catalog。target 和 entity 当前是兼容性重复，均为本项对象。模型选证据编号，程序回填原文。P0 报告独立返回，不作为患者临床证据提交。

HTTP 外层为 model、temperature、response_format、messages。system 消息包含任务提示词和该任务输出 JSON Schema；user 消息是序列化的 task + input。messages[].content 是 OpenAI-compatible 协议必需字段；禁止的是业务 input 中附带原始病历 content。Authorization 密钥不保存到样例。

scripts/test_clean_pipeline.py --capture-first-case 可保存第一例每次实际构造的 HTTP JSON 请求体。未加 --live 时为 Mock 流程构造的请求样例，第一次抽取输入真实来自清洗数据，后续评价的叙事补充为空，不代表真实模型已经产生这些抽取结果。加 --live 才会调用配置的模型。

```bash
uv run python scripts/test_clean_pipeline.py --capture-first-case
# 模型服务可用时：
uv run python scripts/test_clean_pipeline.py --live --capture-first-case --endpoint medical-record
```
