import pytest
from clinical_qc.block_qc import compact_record
from clinical_qc.schemas import EvidenceReference

def test_compact_preserves_indices_and_nonempty_values():
    original={'items':[{'empty':''},{'name':'药品','zero':0,'flag':False,'text':' 原文 '}], 'blank':'', 'array':[]}
    result=compact_record(original)
    assert result['items'][0]=={}
    assert result['items'][1]=={'name':'药品','zero':0,'flag':False,'text':' 原文 '}
    assert 'blank' not in result and result['array']==[]
    assert original['items'][0]=={'empty':''}

def test_evidence_reason_optional_but_target_reason_required():
    from pydantic import ValidationError
    ref=EvidenceReference(source_path='a',quote='b',relation='supports')
    assert ref.reason==''
    with pytest.raises(ValidationError):
        BlockAssessments(results=[{'target_id':'D001','qc_status':'supported','suggestion':'复核'}])

from clinical_qc.prompts import BLOCK_PROMPTS
from clinical_qc.block_qc import run_blocks
from clinical_qc.schemas import CaseRequest, ConsistencyReport, BlockAssessments

class Knowledge:
    def search(self, name): return []
class Spy:
    def __init__(self): self.calls=[]
    def complete(self, task, prompt, payload, schema):
        self.calls.append((task,prompt,payload))
        return BlockAssessments(results=[dict(target_id=t['target_id'],qc_status='insufficient_evidence',reason='合成测试',suggestion='复核') for t in payload['targets']])

@pytest.mark.parametrize('kind',['diagnosis','surgery','medication'])
def test_specialized_prompt_routing(kind):
    from types import SimpleNamespace
    model=Spy()
    case=CaseRequest(case_id='TEST',record_type='structured',structured_result={
        '诊断信息':{'出院主要诊断':{'诊断名称':'示例'}},
        '用药记录':[{'药品名称':'示例药'}],
        '手术及操作记录':[{'手术及操作名称':'示例操作'}]})
    run_blocks(SimpleNamespace(llm=model,knowledge=Knowledge()),case,{},ConsistencyReport(),{kind})
    assert len(model.calls)==1
    assert model.calls[0][0]=='assess_'+kind+'_blocks'
    assert model.calls[0][1]==BLOCK_PROMPTS[kind]
    assert len(set(BLOCK_PROMPTS.values()))==3
