# 模型输入清洗

先从批量结果文件中取 structured_result；summary、input_metadata、workflow_response 不进入模型输入。随后按临床章节白名单投影，患者基本信息仅保留性别、年龄及新生儿相关体重。删除身份联系方式、真实标识、医务人员姓名、住院费用、机构行政信息、病案质量信息，以及其他诊疗信息中的诊断符合情况。

删除字段前，先在内存中收集其中的身份值，再扫描保留的叙事文本：替换已知姓名、地址及标识；结合标签识别、电话、身份证、邮箱、详细地址和签名模式清洗。不会保存身份映射。保留临床日期、剂量、检验值和单位，不对所有数字一律替换。

输出每例只有新生成的 case_id 和 structured_result。原始文件不修改；已存在输出目录拒绝覆盖。输出文件权限受 umask 077 约束。cleaning_report.json 仅供本地审计，含输入散列、替换计数、残留检查及日期保留检查，不包含身份原值，也不作为模型输入。病例顺序对应排序后的输入文件。

在项目根目录运行：

```bash
uv run python scripts/clean_model_inputs.py \
  --input-dir data/workflow_structured_complete10_20261029/results \
  --output-dir data/model_inputs_clean_complete10_20261030
uv run pytest tests/test_clean_model_inputs.py
```

单份清洗结果用于下游 structured_result 输入；model_inputs.jsonl 是十份清洗结果的逐行合集，不是单个 HTTP 请求。

自动检查通过仅说明已知身份值及当前模式未检出残留，不代表完成不可逆匿名化。无法可靠识别未知、无标签的姓名、隐晦地址或文本中嵌入的全部行政内容；模型调用前仍应在受控环境复核。保留日期和临床详情也可能存在再识别风险。现已接入 API 的发送路径，详见 privacy_p0_pipeline.md。结构化模型请求仅包含清洗后临床字段，不附送原始 content 或外层工作流文本。
