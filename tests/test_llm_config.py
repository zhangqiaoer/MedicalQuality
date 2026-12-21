from pydantic import BaseModel

from clinical_qc.llm import OpenAIClient


class DemoSchema(BaseModel):
    ok: bool


def make_client(monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return OpenAIClient()


def test_vendor_extras_sent_when_configured(monkeypatch):
    client = make_client(monkeypatch, LLM_MAX_TOKENS="2048", LLM_ENABLE_THINKING="false")
    request = client.build_request("t", "p", {"x": 1}, DemoSchema)
    assert request["max_tokens"] == 2048
    assert request["enable_thinking"] is False
    assert request["temperature"] == 0
    fmt=request["response_format"]
    assert fmt["type"]=="json_schema"
    assert fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["name"]=="DemoSchema"


def test_vendor_extras_omitted_when_unset(monkeypatch):
    monkeypatch.delenv("LLM_MAX_TOKENS", raising=False)
    monkeypatch.delenv("LLM_ENABLE_THINKING", raising=False)
    client = OpenAIClient()
    request = client.build_request("t", "p", {"x": 1}, DemoSchema)
    assert "max_tokens" not in request
    assert "enable_thinking" not in request


def test_invalid_extra_values_are_ignored(monkeypatch):
    client = make_client(monkeypatch, LLM_MAX_TOKENS="abc", LLM_ENABLE_THINKING="yes")
    request = client.build_request("t", "p", {"x": 1}, DemoSchema)
    assert "max_tokens" not in request
    assert "enable_thinking" not in request
