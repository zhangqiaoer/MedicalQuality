from __future__ import annotations

import json
import re
from typing import Any

from .schemas import ClinicalExtraction

def unwrap_structured_result(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    current = value
    # Batch files and workflow responses can wrap the actual result several times.
    for _ in range(4):
        if isinstance(current.get("structured_result"), dict):
            current = current["structured_result"]
            continue
        if isinstance(current.get("outputs"), dict) and isinstance(current["outputs"].get("text"), str):
            try:
                current = json.loads(current["outputs"]["text"])
                continue
            except json.JSONDecodeError:
                break
        break
    return current if isinstance(current, dict) else None


def _source_value(root: dict[str, Any], source_path: str) -> Any:
    value: Any = root
    tokens = [token.strip("[]") for token in re.findall(r"[^.\[\]]+|\[\d+\]", source_path)]
    for key in tokens:
        if isinstance(value, dict):
            if key not in value:
                return None
            value = value[key]
        elif isinstance(value, list):
            try:
                value = value[int(key)]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return value


def validate_source_quote(root: dict[str, Any], source_path: str | None, quote: str) -> bool:
    if not source_path:
        return False
    value = _source_value(root, source_path)
    if value is None:
        return False
    if isinstance(value, str):
        return quote == value or quote in value
    if isinstance(value, (dict, list)):
        return quote in json.dumps(value, ensure_ascii=False) or quote == str(value)
    return quote == str(value)


def assign_evidence_ids(extracted: ClinicalExtraction) -> ClinicalExtraction:
    for index, item in enumerate(extracted.evidence):
        item.evidence_id = index
    return extracted
