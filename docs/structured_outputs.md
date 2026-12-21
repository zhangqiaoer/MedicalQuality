# JSON Schema 请求模式

当前所有模型调用使用 response_format.type=json_schema，json_schema 包含 name、strict:true 和由 Pydantic 生成的 schema。不静默回退 json_object。模型返回后仍调用 model_validate_json 校验，并保留目标集合及证据关系检查。

严格 wire schema 将每层对象的属性全部列为 required，禁止额外字段并移除 default。因此证据级 reason 在服务端输出中要求显式返回，无解释时为 ""；空 evidence/guideline_ids/missing_information 返回 []。本地 Pydantic 默认值仍保留以兼容历史解析。原始病历不受此转换影响。

Schema 同时保留在 system 消息，明确要求顶层对象。实际供应商在仅通过 response_format 传递 Schema 时，曾 HTTP 200 返回违反 Schema 的顶层数组；因此不能声称该端点始终严格执行约束解码。增加明确对象要求及 system Schema 后，MODEL-004 三类批次实测通过本地校验；这不是供应商严格遵循的普遍保证。

本次验证：81 项测试通过，MODEL-004 三类并发总耗时 22.7 秒，7 个目标返回结论，零结构性降级。引用定位统计与结构约束独立，不代表医学正确性。
