"""MedicalQuality debugging UI. Calls backend exclusively over HTTP."""
import json
import os
import time
from html import escape
from pathlib import Path

import gradio as gr
import httpx

ROOT = Path(__file__).resolve().parents[1]
BASE = os.getenv('MEDICAL_API_BASE_URL', 'http://127.0.0.1:8010').rstrip('/')
SAMPLES = ROOT / 'data/model_inputs_clean_complete10_20261030'
CONFLICT_SAMPLES = ROOT / 'data/p0_conflict_tests'
MODES = {'内容逻辑质控': '/qc/internal-consistency', '诊断证据质控': '/qc/diagnosis', '手术证据质控': '/qc/surgery', '药品证据质控': '/qc/medication', '完整证据质控': '/qc/medical-record'}


def sample_names():
    return sorted(p.name for p in SAMPLES.glob('*.json') if p.name[:3].isdigit())


def conflict_names():
    return sorted(p.name for p in CONFLICT_SAMPLES.glob('C*.json'))


def load_sample(name):
    if name in sample_names():
        path = SAMPLES / name
    elif name in conflict_names():
        path = CONFLICT_SAMPLES / name
    else:
        raise gr.Error('请选择有效样例')
    value = json.loads(path.read_text(encoding='utf-8'))
    return value.get('case_id', 'DEBUG-001'), json.dumps(value, ensure_ascii=False, indent=2)


def request_body(case_id, raw):
    if not case_id or not case_id.strip():
        raise ValueError('病例关联号不能为空')
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError('JSON 顶层必须是对象')
    # Normalize existing API requests, cleaned samples and workflow wrappers.
    if 'structured_result' in value:
        record = value['structured_result']
    elif 'structured_input' in value:
        record = value['structured_input']
    else:
        record = value
    if not isinstance(record, dict) or not record:
        raise ValueError('structured_result 必须为非空对象')
    return {'case_id': case_id.strip(), 'record_type': 'structured_inpatient_record', 'structured_result': record}


def post_request(mode, body):
    if mode not in MODES:
        raise ValueError('无效任务')
    with httpx.Client(timeout=httpx.Timeout(900, connect=10), trust_env=False) as client:
        response = client.post(BASE + MODES[mode], json=body)
    if response.status_code >= 400:
        # Do not echo validation inputs, which can include patient data.
        raise RuntimeError(f'API HTTP {response.status_code}，请检查输入格式及后端状态。')
    return response.json()


def views(data):
    report = data.get('consistency_report') or {}
    counts = report.get('severity_counts') or {}
    summary = '<div class="metrics">' + ''.join(f'<div><b>{escape(str(v))}</b><span>{label}</span></div>' for label, v in [('记录提示', report.get('total_issues', 0)), ('高优先级', counts.get('high', 0)), ('需复核', counts.get('medium', 0)), ('临床目标', len(data.get('evaluation_targets') or []))]) + '</div>'
    findings = [[x.get('rule_id'), x.get('severity'), x.get('category'), x.get('description'), '\n'.join(x.get('source_paths') or [])] for x in report.get('issues') or []]
    clinical = []
    for kind, key in [('诊断', 'diagnosis_results'), ('手术/操作', 'surgery_results'), ('用药', 'medication_results')]:
        for x in data.get(key) or []:
            clinical.append([kind, x.get('entity'), x.get('qc_status'), x.get('reason'), x.get('suggestion')])
    evidence = []
    for key in ['diagnosis_results', 'surgery_results', 'medication_results']:
        for target in data.get(key) or []:
            for x in target.get('patient_evidence') or []:
                evidence.append([target.get('entity'), x.get('relation', ''), x.get('source_path', ''), x.get('quote', ''), x.get('reason', '')])
    return summary, findings, clinical, evidence


def run(mode, case_id, raw):
    start = time.perf_counter()
    try:
        body = request_body(case_id, raw)
        data = post_request(mode, body)
        summary, findings, clinical, evidence = views(data)
        return f'完成 · {time.perf_counter()-start:.2f} 秒 · {MODES[mode]}', summary, findings, clinical, evidence, data.get('cleaning_summary', {}), data.get('structured_result', data.get('clinical_record', {})), data
    except (ValueError, json.JSONDecodeError):
        return '输入错误：请检查 JSON、结构化病历与病例关联号。', '', [], [], [], {}, {}, {}
    except (httpx.HTTPError, RuntimeError):
        return '请求失败：请检查后端连接、输入校验及模型服务状态。', '', [], [], [], {}, {}, {}


def _medication_assessment(item):
    """Keep a raw model block authoritative, including empty/missing raw fields."""
    raw = item.get('model_assessment')
    if isinstance(raw, dict):
        return raw
    return {
        'qc_status': item.get('model_qc_status') or item.get('qc_status'),
        'reason': item.get('reason'),
        'suggestion': item.get('suggestion'),
        'missing_information': item.get('missing_information'),
        'guideline_ids': item.get('guideline_ids', [
            entry.get('guideline_id') for entry in item.get('guideline_evidence') or []
            if entry.get('guideline_id')
        ]),
    }


MEDICATION_HEADERS = ['目标', '药品', '模型判断', '模型原始依据', '模型原始建议', '模型待核对项', '候选数', '模型原始引用药品名']
MEDICATION_TABLE_CSS = """
.med-kb-table-wrap { max-height: 360px; overflow: auto; }
.med-kb-table { width: 100%; border-collapse: collapse; }
.med-kb-table th, .med-kb-table td { padding: .55rem .7rem; border-bottom: 1px solid var(--border-color-primary); vertical-align: top; text-align: left; white-space: pre-wrap; }
.med-kb-table th { position: sticky; top: 0; background: var(--background-fill-secondary); }
.med-kb-table td:last-child { min-width: 13em; }
.med-kb-table button { display: block; margin: 0 0 .3rem; color: var(--link-text-color, #1757a6); text-decoration: underline; cursor: pointer; white-space: normal; text-align: left; }
"""
MEDICATION_TABLE_JS = """
element.addEventListener('click', (event) => {
    const button = event.target.closest('button[data-med-token]');
    if (button && element.contains(button)) trigger('click', {med_token: button.dataset.medToken});
});
"""


def medication_views(data):
    """Build display rows and target-local details for the native MED selector."""
    rows, choices, details = [], [], {}
    for index, item in enumerate(data.get('medication_results') or []):
        assessment = _medication_assessment(item)
        target_id, entity = item.get('target_id', ''), item.get('entity', '')
        model_ids = assessment.get('guideline_ids') or []
        missing = assessment.get('missing_information') or []
        cited = item.get('guideline_evidence') or []
        candidates = item.get('retrieved_guidelines') or []
        cited_ids = {entry['guideline_id'] for entry in cited}
        documents = {entry['guideline_id']: entry for entry in cited}
        for entry in candidates:
            key = entry['guideline_id']
            documents[key] = {**documents.get(key, {}), **{k: v for k, v in entry.items() if v}}
        references = []
        rows.append([
            target_id, entity, assessment.get('qc_status') or '无可用记录',
            assessment.get('reason'), assessment.get('suggestion'),
            '\n'.join(missing), len(candidates or cited), references,
        ])
        for key in dict.fromkeys([*model_ids, *documents]):
            entry = documents.get(key)
            token = f'{index}:{key}'
            status = '已引用' if key in cited_ids else '候选（未引用）' if entry and key not in model_ids else '引用未核实'
            choices.append((f'{key} · {target_id} · {entity} · {status}', token))
            if not entry:
                if key in model_ids:
                    references.append((key, '药名未核实'))
                details[token] = f'{key} · {target_id}\n当前目标没有该编号对应的资料。'
                continue
            quote = entry.get('quote')
            try:
                content = json.loads(quote) if quote else None
            except (ValueError, TypeError):
                content = quote
            metadata = content if isinstance(content, dict) else {}
            name = entry.get('name') or metadata.get('药品名称') or metadata.get('名称')
            if key in model_ids:
                references.append((key, str(name) if name else '药名未标注'))
            source = entry.get('source') or metadata.get('source') or '未提供'
            version = entry.get('version') or metadata.get('version') or '未提供'
            if content is None or content == '':
                content = '响应未提供完整资料。'
            elif not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False, indent=2)
            details[token] = f'{key} · {entry.get("name", "")} · {status}\n来源：{source}\n版本：{version}\n\n{content}'
    return rows, choices, details


def render_medication_table(rows):
    headers = ''.join(f'<th scope="col">{escape(header)}</th>' for header in MEDICATION_HEADERS)
    body = []
    for index, row in enumerate(rows):
        cells = ''.join(f'<td>{escape(str(value)) if value is not None else ""}</td>' for value in row[:-1])
        buttons = ''.join(
            f'<button type="button" data-med-token="{escape(f"{index}:{key}", quote=True)}" '
            f'title="{escape(key, quote=True)}" aria-label="{escape(f"{name}（{key}）", quote=True)}">{escape(name)}</button>'
            for key, name in row[-1]
        )
        body.append(f'<tr>{cells}<td>{buttons or "无"}</td></tr>')
    if not body:
        body.append(f'<tr><td colspan="{len(MEDICATION_HEADERS)}">暂无药品质控结果</td></tr>')
    return '<div class="med-kb-table-wrap"><table class="med-kb-table">' + f'<thead><tr>{headers}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def medication_document(selection, details):
    return (details or {}).get(selection, '')


def medication_table_selection(details, evt: gr.EventData):
    token = getattr(evt, 'med_token', None)
    if not isinstance(token, str) or token not in (details or {}):
        return gr.skip(), gr.skip()
    return gr.update(value=token), medication_document(token, details)


def run_with_medication_details(mode, case_id, raw):
    result = run(mode, case_id, raw)
    rows, choices, details = medication_views(result[-1])
    return (*result, render_medication_table(rows), gr.update(choices=choices, value=None, interactive=bool(choices)), details, '')


RESULT_TABS = {
    '内容逻辑质控': 'consistency',
    '诊断证据质控': 'diagnosis',
    '手术证据质控': 'surgery',
    '药品证据质控': 'medication',
    '完整证据质控': 'clinical',
}


def select_result_tab(mode):
    return gr.update(selected=RESULT_TABS[mode])


def run_task(mode, case_id, raw):
    result = run_with_medication_details(mode, case_id, raw)
    data = result[7]
    panels = []
    for key in ('diagnosis_results', 'surgery_results'):
        items = data.get(key) or []
        rows = [[item.get('target_id'), item.get('entity'), item.get('qc_status'),
                 item.get('reason'), item.get('suggestion'),
                 "\n".join(item.get('missing_information') or [])] for item in items]
        message = f'已返回 {len(rows)} 项结果。' if rows else (
            '本次任务未发现可评价的目标。'
            if data and RESULT_TABS[mode] in (key.split('_')[0], 'clinical')
            else '请选择对应任务并开始质控。')
        panels.extend([rows, message])
    return (*result, *panels, select_result_tab(mode))


def health():
    try:
        with httpx.Client(timeout=10, trust_env=False) as client:
            response = client.get(BASE + '/health')
            response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        return {'status': 'unavailable', 'message': '后端暂不可达'}


def build_ui():
    with gr.Blocks(title='病历内容与证据质控', fill_width=True) as demo:
        logo_path = ROOT / 'frontend/assets/pku-logo.png'
        gr.HTML(f'<header class="icd-topbar"><div class="icd-brand"><img class="icd-brand-logo" src="gradio_api/file={logo_path}" alt="北京大学标志"><div><strong>病历质量与证据核查</strong><small>MEDICAL QUALITY · EVIDENCE REVIEW</small></div></div><div class="icd-top-status"><strong>内容逻辑与临床证据质控</strong><span>诊断证据　·　手术证据　·　药品证据</span><span>结构化病历 · 来源可追溯</span></div></header>', elem_id='icd-header')
        with gr.Column(elem_id='workspace'):
            gr.HTML('<div class="intro"><small>CLINICAL RECORD REVIEW</small><h1>病历内容与证据质控</h1><p>核查病历内容逻辑，分别审核诊断、手术与药品证据，追溯每项结论的记录来源。</p></div>')
            with gr.Row():
                with gr.Column(scale=4, min_width=330, elem_classes=['card']):
                    gr.Markdown('### 01　病例输入')
                    mode = gr.Radio(list(MODES), value=next(iter(MODES)), label='调试任务')
                    submit = gr.Button('开始质控', variant='primary')
                    gr.Markdown('内容逻辑质控不调用模型。诊断、手术、药品及完整证据质控调用后端模型，仅提交已授权病例。')
                    sample = gr.Dropdown(choices=sample_names(), label='清洗后的测试样例')
                    load = gr.Button('加载样例')
                    conflict_sample = gr.Dropdown(choices=conflict_names(), label='人工注入冲突的测试副本（非真实临床事实）')
                    load_conflict = gr.Button('加载冲突测试样例')
                    gr.Markdown('冲突样例用于验证前置规则：选择“内容逻辑质控”可不调用模型地检查；选择“完整证据质控”会同时返回规则报告和模型评价。规则命中不代表模型发现了该问题。')
                    case_id = gr.Textbox(value='DEBUG-001', label='病例关联号')
                    raw = gr.Code(language='json', label='结构化病历 / 工作流包装 JSON', lines=12, max_lines=12, elem_id='case-editor')
                with gr.Column(scale=7, min_width=450, elem_classes=['card']):
                    gr.Markdown('### 02　质控结果')
                    status = gr.Textbox(label='执行状态', interactive=False)
                    metrics = gr.HTML()
                    with gr.Tabs(selected="consistency") as result_tabs:
                        with gr.Tab('内部一致性', id='consistency'):
                            findings = gr.Dataframe(headers=['规则', '级别', '类别', '说明', '来源路径'], interactive=False, max_height=360)
                        with gr.Tab('临床评价', id='clinical'):
                            clinical = gr.Dataframe(headers=['类型', '对象', '状态', '依据', '建议'], interactive=False, max_height=360)
                        with gr.Tab('诊断质控', id='diagnosis'):
                            diagnosis_message = gr.Markdown('请选择诊断证据质控并开始。')
                            diagnoses = gr.Dataframe(headers=['目标', '诊断', '状态', '依据', '建议', '待核对项'], interactive=False, max_height=360)
                        with gr.Tab('手术质控', id='surgery'):
                            surgery_message = gr.Markdown('请选择手术证据质控并开始。')
                            surgeries = gr.Dataframe(headers=['目标', '手术/操作', '状态', '依据', '建议', '待核对项'], interactive=False, max_height=360)
                        with gr.Tab('药品质控', id='medication'):
                            medication = gr.HTML(render_medication_table([]), css_template=MEDICATION_TABLE_CSS,
                                                 js_on_load=MEDICATION_TABLE_JS, elem_id='med-kb-table')
                            gr.Markdown('点击「模型原始引用药品名」中的药名查看对应完整资料、来源和版本；也可用下拉框查看未引用的候选资料。')
                            medication_reference = gr.Dropdown(choices=[], label='药品资料（MED 编号）', interactive=False, elem_id='med-kb-selector')
                            medication_store = gr.State({})
                            medication_details = gr.Textbox(label='完整药品资料', lines=12, max_lines=24, interactive=False, elem_id='med-kb-document')
                        with gr.Tab('证据明细'):
                            evidence = gr.Dataframe(headers=['对象', '关系', '来源路径', '原文', '解释'], interactive=False, max_height=360)
                    with gr.Accordion('清洗摘要与规范化病历', open=False):
                        audit = gr.JSON(label='清洗摘要')
                        cleaned = gr.JSON(label='清洗后病历', elem_classes=['scroll-json'])
                    with gr.Accordion('完整 API 响应', open=False):
                        detail = gr.JSON(elem_classes=['scroll-json'])
                    with gr.Accordion('服务状态', open=False):
                        check = gr.Button('刷新后端状态')
                        state = gr.JSON()
                        gr.Markdown('健康接口反映配置与可达性，不代表模型推理成功。')
            gr.Markdown('内部一致性提示不等于医疗错误；临床评价仅供辅助审核。页面不主动保存输入。')
        load.click(load_sample, [sample], [case_id, raw], api_name=False)
        load_conflict.click(load_sample, [conflict_sample], [case_id, raw], api_name=False)
        mode.input(select_result_tab, mode, result_tabs, api_name=False, queue=False)
        submit.click(run_task, [mode, case_id, raw], [status, metrics, findings, clinical, evidence, audit, cleaned, detail, medication, medication_reference, medication_store, medication_details, diagnoses, diagnosis_message, surgeries, surgery_message, result_tabs], api_name=False)
        medication.click(medication_table_selection, [medication_store], [medication_reference, medication_details],
                         api_name=False, queue=False)
        medication_reference.input(medication_document, [medication_reference, medication_store], medication_details, api_name=False, queue=False)
        check.click(health, outputs=state, api_name=False)
    return demo


if __name__ == '__main__':
    os.environ['GRADIO_ANALYTICS_ENABLED'] = 'False'
    build_ui().queue(default_concurrency_limit=2).launch(server_name=os.getenv('GRADIO_SERVER_NAME', '0.0.0.0'), server_port=int(os.getenv('GRADIO_SERVER_PORT', '7865')), share=False, css_paths=str(Path(__file__).with_name('styles.css')), allowed_paths=[str(ROOT / 'frontend/assets/pku-logo.png')])
