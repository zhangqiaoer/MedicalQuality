> 更新：结构化主流程已改为记录块直传与分批评价，本文件中旧 extract_narrative / evidence_id / 单项字段映射描述仅供历史参考；当前接口以 [Schema数据流](schemas.md) 为准。

# 清洗与 P0 一致性接口数据流

请求进入 /qc/medical-record 或 /qc/diagnosis 后，首先解开 structured_input 或 structured_result 的外层包装，只读取临床结构化对象。原始 content、工作流响应和真实 case_id 不进入模型请求。结构化输入现在允许不传 content；同时提交两种结构化参数会返回 422。纯文本兼容请求先清洗，再通过 clinical_text 提交清洗文本；P0 需要结构化字段，因此纯文本返回 not_applicable。

第一步由 clinical_qc/privacy.py 执行字段白名单和叙事身份替换。scripts/clean_model_inputs.py 复用同一实现。身份残留或临床日期保留的自动核验失败会阻止模型调用。无法可靠发现的未知无标签身份仍需受控复核，不能把规则检查通过视为完全匿名化。

第二步由 clinical_qc/consistency.py 执行 P0，不调用模型、不使用医学知识。基本信息只比较患者的明确性别/年龄表述，排除历史、家属、入院前或出院后记录。年龄差异仅作为计算时点待核对提示，不推断出生日期或把数字差直接判错。

时间检查比较入院/出院、申请/检查/报告顺序。只有两侧均有时分时才比较时分，否则按日比较，避免将缺少时间的日期强行当成零点。检查、病程、查房时间分别标记 before_admission、during_encounter、after_discharge、unknown；入院前资料不直接判错，出院后报告也仅提示核对。住院天数按日历日期差比较，差异保留为计数口径提示。

出院字段检查比较主要诊断加其他诊断的集合，与出院信息.出院诊断的集合。统一全半角、大小写、空白、序号、展示标点；保留括号中的分型分期、侧别和待查文字，不做医学同义词推断。只报告字段差异，不生成诊断医学结论。

第三步才进行叙事抽取和临床评价。模型获得清洗后的临床片段、上下文、对象和证据目录；不再附带原始 content、病例标识或工作流外壳。P0 报告单独返回，不让其取代患者证据。来源核验在清洗后的结构化数据上执行；source_path 保持原字段路径，quote 指向清洗后的值。

两个原接口新增 cleaning_summary 和 consistency_report。只做第一阶段时使用 POST /qc/internal-consistency，返回 case_id、structured_result、cleaning_summary、consistency_report；这一接口完全不依赖模型服务。

## 请求示例

```json
{
  "case_id": "DEMO-001",
  "record_type": "structured_medical_record",
  "structured_result": {
    "患者基本信息": {"性别": "男", "年龄": "28岁"},
    "住院信息": {"入院时间": "2017-06-01", "出院时间": "2017-06-03", "实际住院天数": "2"},
    "病史信息": {"现病史": "患者男，28岁。"},
    "诊断信息": {"出院主要诊断": {"诊断名称": "虚构示例诊断甲"}},
    "出院信息": {"出院诊断": ["虚构示例诊断甲"]}
  }
}
```

## 执行与复测

在项目根目录运行：

```bash
uv run pytest
uv run python scripts/internal_consistency_check.py
uv run python scripts/test_clean_pipeline.py
uv run python scripts/test_clean_pipeline.py --live --endpoint diagnosis --workers 2
```

十例测试读取原始 results 目录，先通过 P0 接口清洗和检查，再调用完整接口。测试包装器审计每次模型请求的字段和已知身份值；Mock 仅验证工程流程，不代表医学结论。输出保存在 outputs/clean_pipeline_时间_mock 或 _live，包含每例 prepared、model_request、response 及 summary。只使用 model_request 文件调用接口；prepared 中的报告不必再提交。

```bash
uv run uvicorn clinical_qc.api:app --host 127.0.0.1 --port 8001
curl -sS http://127.0.0.1:8001/qc/internal-consistency \
  -H 'Content-Type: application/json' \
  --data-binary @outputs/具体测试目录/001_model_request.json
```

同一个 model_request 也可提交到 /qc/diagnosis 或 /qc/medical-record。真实模型不可达时，P0 仍正常运行；临床抽取接口返回 503，不伪造质控结论。输出目录使用 0700，结果文件 0600，已存在目录拒绝覆盖。
