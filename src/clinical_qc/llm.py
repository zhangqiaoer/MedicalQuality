import json
import os
from typing import TypeVar
import httpx
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

class LLMError(Exception):
    """Safe model error without patient content or credentials."""

def _positive_int(value):
    try:
        parsed = int(value)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None

class OpenAIClient:
    def __init__(self):
        self.base_url = os.getenv("LLM_BASE_URL", "").rstrip("/")
        self.api_key = os.getenv("LLM_API_KEY", "")
        self.model = os.getenv("LLM_MODEL", "")
        self.enabled = os.getenv("ALLOW_EXTERNAL_LLM", "false").lower() == "true"
        self.max_tokens = _positive_int(os.getenv("LLM_MAX_TOKENS"))
        raw_thinking = os.getenv("LLM_ENABLE_THINKING", "").strip().lower()
        self.enable_thinking = True if raw_thinking == "true" else False if raw_thinking == "false" else None
        try:
            self.timeout = float(os.getenv("LLM_TIMEOUT_SECONDS", "60"))
            if self.timeout <= 0:
                raise ValueError
        except ValueError:
            self.timeout = 60.0

    @property
    def configured(self):
        return bool(self.base_url and self.api_key and self.model)

    def build_request(self, task, prompt, payload, schema):
        # Strict structured outputs require all declared properties to be required.
        # Pydantic defaults remain useful for local/backward-compatible parsing;
        # the wire schema instead requests explicit empty strings/lists.
        wire_schema = schema.model_json_schema()
        def make_strict(node):
            if isinstance(node, dict):
                node.pop("default", None)
                if node.get("type") == "object" and "properties" in node:
                    node["additionalProperties"] = False
                    node["required"] = list(node["properties"])
                for child in node.values(): make_strict(child)
            elif isinstance(node, list):
                for child in node: make_strict(child)
        make_strict(wire_schema)
        request = {"model": self.model, "temperature": 0,
                "response_format": {"type": "json_schema", "json_schema": {
                    "name": schema.__name__, "strict": True, "schema": wire_schema}},
                "messages": [
                    {"role": "system", "content": prompt + "\n返回顶层 JSON 对象，不得返回顶层数组。按以下响应 Schema 返回 JSON，所有字段显式返回；无证据级解释时 reason 填空字符串，无列表内容时填空数组。\nJSON schema:" + json.dumps(wire_schema, ensure_ascii=False)},
                    {"role": "user", "content": json.dumps({"task": task, "input": payload}, ensure_ascii=False)}]}
        if self.max_tokens is not None:
            request["max_tokens"] = self.max_tokens
        if self.enable_thinking is not None:
            if self.model in {"BW-Med", "BW-Med-dpo109"}:
                request["chat_template_kwargs"] = {"enable_thinking": self.enable_thinking}
            else:
                request["enable_thinking"] = self.enable_thinking
        return request

    def complete(self, task, prompt, payload, schema):
        def check_keys(value):
            if isinstance(value, dict):
                if {"content", "case_id", "summary", "workflow_response", "input_metadata"} & set(value):
                    raise LLMError("禁止向模型提交原始内容字段或工作流元信息")
                for child in value.values(): check_keys(child)
            elif isinstance(value, list):
                for child in value: check_keys(child)
        check_keys(payload)
        if not self.configured or not self.enabled:
            raise LLMError("模型未配置或未获外部调用授权")
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(self.base_url + "/chat/completions",
                    headers={"Authorization": "Bearer " + self.api_key},
                    json=self.build_request(task, prompt, payload, schema))
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]
                return schema.model_validate_json(content)
        except (httpx.HTTPError, ValidationError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError("模型请求失败或返回 JSON 无效") from exc
