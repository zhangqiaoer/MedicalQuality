from clinical_qc.llm import OpenAIClient
from clinical_qc.schemas import BlockAssessments


def test_response_format_uses_strict_schema_not_prompt_schema():
    request=OpenAIClient().build_request('test','规则',{},BlockAssessments)
    fmt=request['response_format']
    assert fmt['type']=='json_schema'
    assert fmt['json_schema']['strict'] is True
    assert fmt['json_schema']['name']=='BlockAssessments'
    schema=fmt['json_schema']['schema']
    def check(node):
        if isinstance(node,dict):
            assert 'default' not in node
            if node.get('type')=='object':
                assert node['additionalProperties'] is False
                assert set(node['required'])==set(node['properties'])
            for value in node.values():check(value)
        elif isinstance(node,list):
            for value in node:check(value)
    check(schema)
    assert 'JSON schema:' in request['messages'][0]['content']
    assert 'source_path' not in schema['$defs']['ModelEvidence']['properties']
    assert 'reason' in schema['$defs']['ModelEvidence']['required']


def test_build_request_does_not_mutate_local_model_defaults():
    client=OpenAIClient()
    client.build_request('test','规则',{},BlockAssessments)
    original=BlockAssessments.model_json_schema()
    assert 'reason' not in original['$defs']['ModelEvidence']['required']
