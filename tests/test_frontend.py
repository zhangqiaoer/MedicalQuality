import json
import pytest
from frontend import gradio_app as ui


def test_wrapper_normalization():
    root = {'住院信息': {}, '诊断信息': {}}
    for value in [root, {'structured_result': root}, {'structured_input': root}]:
        assert ui.request_body('CASE', json.dumps(value))['structured_result'] == root


def test_reject_bad_input():
    for value in ['[]', '{}', '{"structured_result": []}']:
        with pytest.raises(ValueError):
            ui.request_body('CASE', value)


def test_views_escape_and_evidence():
    data = {'consistency_report': {'total_issues': '<script>', 'issues': [{'source_paths': ['诊断信息.入院诊断[0]']}]}, 'diagnosis_results': [{'entity': '示例', 'patient_evidence': [{'source_path': '病史信息.现病史', 'quote': '示例描述'}]}]}
    metrics, findings, clinical, evidence = ui.views(data)
    assert '<script>' not in metrics and '&lt;script&gt;' in metrics
    assert findings[0][-1] == '诊断信息.入院诊断[0]'
    assert evidence[0][2] == '病史信息.现病史'


def test_failure_clears_previous_results(monkeypatch):
    monkeypatch.setattr(ui, 'post_request', lambda *args: (_ for _ in ()).throw(RuntimeError('private detail')))
    result = ui.run(next(iter(ui.MODES)), 'CASE', '{"住院信息": {}}')
    assert 'private detail' not in result[0]
    assert result[-1] == {} and result[2] == []


def test_medication_views_preserve_raw_model_assessment():
    item = {
        'target_id': 'T-1', 'entity': '示例药品',
        'model_assessment': {
            'qc_status': '通过', 'reason': '模型原始依据', 'suggestion': '模型原始建议',
            'missing_information': ['模型待核对项目'], 'guideline_ids': ['MED-RAW', 'MED-UNKNOWN'],
        },
        'model_qc_status': '无法判断', 'qc_status': '不通过',
        'reason': '经过后处理的依据', 'suggestion': '经过后处理的建议',
        'missing_information': ['经过后处理的待核对项目'], 'guideline_ids': ['MED-PROCESSED'],
        'downgrade_reason': '后端降级说明', 'evidence_validation_note': '资料核验说明',
    }
    rows, choices, details = ui.medication_views({'medication_results': [item]})
    assert rows == [[
        'T-1', '示例药品', '通过',
        '模型原始依据', '模型原始建议', '模型待核对项目', 0, [('MED-RAW', '药名未核实'), ('MED-UNKNOWN', '药名未核实')],
    ]]
    assert '经过后处理' not in str(rows)
    assert '不通过' not in str(rows) and '无法判断' not in str(rows)
    assert '后端降级说明' not in str(rows) and '资料核验说明' not in str(rows)
    assert '没有该编号对应的资料' in ui.medication_document('0:MED-UNKNOWN', details)


def test_medication_views_raw_empty_fields_do_not_fall_back_to_processed():
    rows, _, _ = ui.medication_views({'medication_results': [{
        'model_assessment': {'qc_status': '无法判断', 'reason': '', 'suggestion': '',
                             'missing_information': [], 'guideline_ids': []},
        'reason': '后处理依据', 'suggestion': '后处理建议',
        'missing_information': ['后处理待核对项目'], 'guideline_ids': ['MED-PROCESSED'],
    }]})
    assert rows[0][2] == '无法判断'
    assert rows[0][3:6] == ['', '', '']
    assert rows[0][-1] == []


def test_medication_views_fallback_without_raw_assessment():
    rows, _, _ = ui.medication_views({'medication_results': [
        {'target_id': 'T-1', 'model_qc_status': '模型判断', 'qc_status': '后端判断',
         'reason': '旧版依据', 'suggestion': '旧版建议', 'missing_information': ['补充信息'],
         'guideline_evidence': [{'guideline_id': 'MED-1'}]},
        {'target_id': 'T-2', 'qc_status': '仅旧版状态', 'guideline_ids': ['MED-2']},
    ]})
    assert rows[0][2] == '模型判断'
    assert rows[0][3:6] == ['旧版依据', '旧版建议', '补充信息']
    assert rows[0][-1] == [('MED-1', '药名未标注')]
    assert rows[1][2] == '仅旧版状态' and rows[1][-1] == [('MED-2', '药名未核实')]


def test_medication_details_merge_full_documents_and_mark_citations():
    full_drug = {'名称': '完整药品', '用法用量': {'成人': ['首剂完整说明', '维持剂量完整说明']},
                 '禁忌': {'特殊人群': '完整嵌套禁忌说明'}, 'source': '原始药品数据库', 'version': '2026.10'}
    data = {'medication_results': [{
        'target_id': 'T-1', 'entity': '完整药品',
        'model_assessment': {'qc_status': '通过', 'guideline_ids': ['MED-1', 'MED-3']},
        'retrieved_guidelines': [
            {'guideline_id': 'MED-1', 'name': '完整药品',
             'quote': json.dumps(full_drug, ensure_ascii=False)},
            {'guideline_id': 'MED-2', 'name': '候选药品', 'source': '候选库', 'version': 'v2',
             'quote': json.dumps({'完整候选条目': ['候选完整用量', '候选注意事项']}, ensure_ascii=False)},
        ],
        'guideline_evidence': [
            {'guideline_id': 'MED-1', 'quote': '摘要，不应替换完整检索条目'},
            {'guideline_id': 'MED-3', 'source': '引用库', 'version': 'v3', 'quote': '仅引用的完整资料'},
        ],
    }]}
    rows, choices, details = ui.medication_views(data)
    assert rows[0][-2:] == [2, [('MED-1', '完整药品'), ('MED-3', '药名未标注')]]
    assert len(choices) == 3
    assert sum('· 已引用' in label for label, _ in choices) == 2
    assert sum('候选（未引用）' in label for label, _ in choices) == 1
    details = '\n'.join(ui.medication_document(token, details) for _, token in choices)
    for text in ['首剂完整说明', '维持剂量完整说明', '完整嵌套禁忌说明',
                 '候选完整用量', '候选注意事项', '仅引用的完整资料',
                 '来源：原始药品数据库', '版本：2026.10', '来源：候选库', '版本：v2',
                 '来源：引用库', '版本：v3']:
        assert text in details
    assert '摘要，不应替换完整检索条目' not in details


def test_medication_details_keep_documents_target_local():
    _, choices, details = ui.medication_views({'medication_results': [
        {'target_id': 'T-A', 'entity': '目标甲', 'model_assessment': {'guideline_ids': ['MED-1']},
         'retrieved_guidelines': [{'guideline_id': 'MED-1', 'quote': '目标甲资料', 'source': '甲库', 'version': '甲版'}]},
        {'target_id': 'T-B', 'entity': '目标乙', 'model_assessment': {'guideline_ids': ['MED-1', 'MED-LOST']},
         'retrieved_guidelines': [{'guideline_id': 'MED-2', 'quote': '目标乙资料', 'source': '乙库', 'version': '乙版'}]},
    ]})
    assert len(choices) == 4
    assert '没有该编号对应的资料' in ui.medication_document('1:MED-1', details)
    assert '目标甲资料' in ui.medication_document('0:MED-1', details)
    assert '目标乙资料' in ui.medication_document('1:MED-2', details)
    assert ui.medication_document('stale', details) == ''


def test_medication_details_keep_markup_as_text():
    unsafe = '<script>alert("x")</script>&'
    _, choices, details = ui.medication_views({'medication_results': [{
        'retrieved_guidelines': [{'guideline_id': 'MED-1', 'quote': unsafe}],
    }]})
    text = ui.medication_document(choices[0][1], details)
    assert unsafe in text and '来源：未提供' in text and '版本：未提供' in text


@pytest.mark.parametrize('failure', [ValueError('bad input'), RuntimeError('private detail'), ui.httpx.ConnectError('private detail')])
def test_medication_wrapper_errors_clear_stale_rows_and_details(monkeypatch, failure):
    data = {'medication_results': [{
        'target_id': 'T-1', 'entity': '药品', 'qc_status': '通过',
        'guideline_evidence': [{'guideline_id': 'MED-OLD', 'quote': '旧药品资料'}],
    }]}
    monkeypatch.setattr(ui, 'post_request', lambda *args: data)
    previous = ui.run_with_medication_details(next(iter(ui.MODES)), 'CASE', '{"住院信息": {}}')
    assert len(previous) == 12 and 'data-med-token="0:MED-OLD"' in previous[8] and '旧药品资料' in previous[10]['0:MED-OLD']
    assert previous[9]['choices'] and previous[11] == ''
    monkeypatch.setattr(ui, 'post_request', lambda *args: (_ for _ in ()).throw(failure))
    result = ui.run_with_medication_details(next(iter(ui.MODES)), 'CASE', '{"住院信息": {}}')
    assert len(result) == 12 and result[7] == {} and 'data-med-token=' not in result[8]
    assert result[9]['choices'] == [] and result[10] == {} and result[11] == ''
    assert 'private detail' not in result[0]


def test_build_ui_preserves_callback_output_counts(monkeypatch):
    # Inspect the existing event wiring without launching Gradio or making calls.
    clicks, dataframes = [], []

    class Component:
        def __init__(self, *args, **kwargs):
            self.kwargs = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def click(self, fn, inputs=None, outputs=None, **kwargs):
            clicks.append((fn, outputs))

        input = click

    class Dataframe(Component):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            dataframes.append(self)

    for name in ['Blocks', 'HTML', 'Column', 'Markdown', 'Row', 'Radio', 'Button',
                 'Dropdown', 'Textbox', 'Code', 'Tabs', 'Tab', 'Accordion', 'JSON', 'State']:
        monkeypatch.setattr(ui.gr, name, Component)
    monkeypatch.setattr(ui.gr, 'Dataframe', Dataframe)
    monkeypatch.setattr(ui, 'sample_names', lambda: [])
    monkeypatch.setattr(ui, 'conflict_names', lambda: [])
    ui.build_ui()
    assert [len(outputs) if isinstance(outputs, list) else 1 for _, outputs in clicks] == [2, 2, 1, 17, 2, 1, 1]
    assert clicks[3][0] is ui.run_task
    assert clicks[4][0] is ui.medication_table_selection
    assert clicks[5][0] is ui.medication_document
    assert len(ui.MEDICATION_HEADERS) == 8
    assert ui.MEDICATION_HEADERS[-1] == '模型原始引用药品名'
    assert not any('后端' in name for name in ui.MEDICATION_HEADERS)


def test_medication_table_clicks_map_to_individual_documents():
    from types import SimpleNamespace
    rows, _, details = ui.medication_views({'medication_results': [
        {'target_id': 'M001', 'entity': '<script>', 'model_assessment': {'guideline_ids': ['MED-A', 'MED-B']},
         'guideline_evidence': [{'guideline_id': 'MED-A', 'name': '同名药', 'quote': '资料甲'}, {'guideline_id': 'MED-B', 'name': '同名药', 'quote': '资料乙'}]},
        {'target_id': 'M002', 'model_assessment': {'guideline_ids': ['MED-A', 'MED-UNKNOWN', 'MED-"<tag>']}},
    ]})
    html = ui.render_medication_table(rows)
    assert html.count('>同名药</button>') == 2
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert 'data-med-token="1:MED-&quot;&lt;tag&gt;"' in html
    for token, expected in [('0:MED-A', '资料甲'), ('0:MED-B', '资料乙'),
                            ('1:MED-A', '没有该编号'), ('1:MED-UNKNOWN', '没有该编号')]:
        assert f'data-med-token="{token}"' in html
        selection, content = ui.medication_table_selection(details, SimpleNamespace(med_token=token))
        assert selection['value'] == token and expected in content
    assert ui.medication_table_selection(details, SimpleNamespace(med_token='stale')) == (ui.gr.skip(), ui.gr.skip())

@pytest.mark.parametrize('mode,key,tab,index', [
    ('诊断证据质控', 'diagnosis_results', 'diagnosis', 12),
    ('手术证据质控', 'surgery_results', 'surgery', 14),
])
def test_single_task_displays_its_result_and_selects_panel(monkeypatch, mode, key, tab, index):
    def respond(selected_mode, body):
        assert selected_mode == mode
        return {key: [{'target_id': 'T1', 'entity': '示例', 'qc_status': 'insufficient_evidence'}]}
    monkeypatch.setattr(ui, 'post_request', respond)
    result = ui.run_task(mode, 'CASE', '{"住院信息": {}}')
    assert result[index][0][:3] == ['T1', '示例', 'insufficient_evidence']
    assert result[14 if index == 12 else 12] == []
    assert result[-1]['selected'] == tab
