from fastapi.testclient import TestClient
import pytest
from clinical_qc.api import app, get_service
from clinical_qc.service import MedicalRecordQC
from clinical_qc.llm import LLMError
from clinical_qc.schemas import BlockAssessments

BODY = {'case_id':'SYNTHETIC','record_type':'structured','structured_result':{
    '病历类型':'住院','诊断信息':{'出院主要诊断':{'诊断名称':'示例诊断'}},
    '手术及操作记录':[{'手术及操作名称':'示例操作'}],
    '用药记录':[{'药品名称':'示例药品'}]}}

class Model:
    def __init__(self): self.tasks=[]
    def complete(self,task,prompt,payload,schema):
        self.tasks.append(task)
        return BlockAssessments(results=[dict(target_id=t['target_id'],qc_status='insufficient_evidence',reason='虚构测试信息不足',suggestion='人工复核') for t in payload['targets']])

class Knowledge:
    def search(self,name):return []

@pytest.mark.parametrize('route,kind', [('/qc/diagnosis','diagnosis'),('/qc/surgery','surgery'),('/qc/medication','medication')])
def test_single_kind_routes_are_isolated(route,kind):
    model=Model();service=MedicalRecordQC(model,Knowledge())
    app.dependency_overrides[get_service]=lambda:service
    try:
        r=TestClient(app).post(route,json=BODY)
        assert r.status_code==200,r.text
        data=r.json()
        assert data[kind+'_results']
        for other in {'diagnosis','surgery','medication'}-{kind}:
            assert not data.get(other+'_results',[])
        assert all(t['entity_type']==kind for t in data['evaluation_targets'])
        assert model.tasks==['assess_'+kind+'_blocks']
    finally:app.dependency_overrides.clear()

@pytest.mark.parametrize('route',['/qc/surgery','/qc/medication'])
def test_routes_report_safe_503(route):
    class Broken:
        def run(self,*args,**kwargs):raise LLMError('private')
    app.dependency_overrides[get_service]=lambda:Broken()
    try:
        r=TestClient(app).post(route,json=BODY)
        assert r.status_code==503 and 'private' not in r.text
    finally:app.dependency_overrides.clear()


def test_five_ui_task_mappings():
    from frontend.gradio_app import MODES
    assert list(MODES)==['内容逻辑质控','诊断证据质控','手术证据质控','药品证据质控','完整证据质控']
