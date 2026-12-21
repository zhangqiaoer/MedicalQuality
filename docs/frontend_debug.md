# MedicalQuality 前端调试与迁移说明

## 迁移

来源：Medicaltrain:/home/zhangyuan/mywork/Medical
目标：zhangyuan@172.16.40.32:/home/zhangyuan/mywork/MedicalQuality

源项目保留不动。源417个常规文件完成SHA256比对，无缺失。目标新增frontend、启动脚本、前端测试及Gradio依赖；pyproject.toml与uv.lock因此有预期变化。未复制机器相关的.venv、Python缓存和pytest缓存，目标使用uv重新创建环境。数据、原始CSV/XLS、样例、输出、文档及.env均已传输；.env未在页面或报告中显示。

## 访问与启动

前端：http://172.16.40.32:7865
后端默认只监听服务器本机：http://127.0.0.1:8010

```bash
cd /home/zhangyuan/mywork/MedicalQuality
uv sync --group dev --default-index https://pypi.tuna.tsinghua.edu.cn/simple
./start_api.sh
# 另一个终端
./start_ui.sh
```

前端为Gradio纯HTTP客户端，参考Text-to-ICD/icd10-icd9cm3-rag/frontend的布局和样式实现。API_HOST/API_PORT可覆盖后端地址；MEDICAL_API_BASE_URL设置前端访问的后端；GRADIO_SERVER_NAME/GRADIO_SERVER_PORT控制前端监听地址。当前进程由调试会话管理，不是开机自启动服务；重启机器后运行上述脚本。

## 功能

- 加载10条清洗样例（不加载原始含身份信息的样例）。
- 编辑结构化JSON，支持工作流包装、清洗后包装或直接结构化对象。
- P0内部一致性检查：调用/qc/internal-consistency，不使用LLM。
- 诊断证据质控：调用/qc/diagnosis。
- 完整质控：调用/qc/medical-record。
- 展示内部提示、评价结果、证据来源路径、清洗摘要、规范化病历及完整响应。
- 查询健康配置；健康配置不等于实际模型可用。

## 验证

2026-11-12：完整pytest 50 passed（包括4项新增前端测试）；实时前端函数通过HTTP调用后端，10/10清洗样例P0成功，当前源版本合计33条提示。统计采用迁移时的当前后端实现，不能与早期脚本版本的44条提示直接比较。

页面/与/config均HTTP200。自动化验证到页面和配置可达、组件构建、前后端HTTP流程；未进行浏览器截图或人工视觉验收。临床模式已连线但本次未执行真实模型推理；从源复制的模型地址（特别是127.0.0.1）在新服务器上可能需要调整，模型调用前核对.env。

验证输出：outputs/frontend_smoke_20261112.json

## 使用边界

前端监听局域网且尚未增加登录鉴权，仅在可信受控网络调试；不启用公开share链接。临床质控仅提交已授权病例。页面不主动将输入保存成病例文件，Gradio仍有运行缓存；不要将该页面作为受控存储或正式医疗系统。临床结果需人工复核。

部分历史批处理脚本仍保留源目录硬编码；本次迁移未批量改写这些历史脚本。新启动脚本、前端和API均按MedicalQuality项目根目录工作。
