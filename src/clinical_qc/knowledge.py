import json
import re
import unicodedata
import hashlib

from pathlib import Path
from pydantic import Field
from .schemas import Model, GuidelineEvidence

class Metadata(Model):
    name: str = Field(min_length=1)
    source: str = Field(min_length=1)
    version: str = Field(min_length=1)
    keywords: list[str] = Field(min_length=1)
    verified: bool = False
    synthetic: bool = False
    valid_from: str | None = None
    valid_to: str | None = None

class KnowledgeStore:
    def __init__(self, directory: Path, allow_synthetic: bool = False):
        self.directory = directory
        self.allow_synthetic = allow_synthetic
        self._medicine = None

    def search_medicine(self, name, limit=5):
        if self._medicine is None:
            entries = []
            for path in sorted((self.directory / "Medicine").glob("*_QC.json")):
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("药品字典必须为对象")
                entries.extend((path.name, key, value) for key, value in data.items()
                               if isinstance(key, str) and isinstance(value, dict))
            self._medicine = entries
        def normalize(value):
            return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value).casefold())
        query = normalize(name)
        if not query:
            return []
        keys = {normalize(key) for _, key, _ in self._medicine}
        exact = query in keys
        query_pairs = set(zip(query, query[1:]))
        scores = {}
        for key in keys:
            pairs = set(zip(key, key[1:]))
            score = (1.0 if key == query else 0.0) if exact else (
                2 * len(query_pairs & pairs) / (len(query_pairs) + len(pairs))
                if query_pairs and pairs else 0.0)
            if score >= (1.0 if exact else 0.30):
                scores[key] = score
        selected = set(sorted(scores, key=lambda key: (-scores[key], key))[:limit])
        results = []
        for source, key, value in self._medicine:
            normalized = normalize(key)
            if normalized in selected:
                identity = hashlib.sha256((source + "\0" + key).encode()).hexdigest()[:20]
                results.append({"guideline_id": "MED-" + identity, "entry": value,
                                "source": source, "key": key,
                                "match": "exact" if exact else "candidate",
                                "score": round(scores[normalized], 4)})
        return sorted(results, key=lambda item: (-item["score"], item["key"], item["source"]))

    def select_medicine(self, name):
        """Pass through retrieved entries and attach provenance for API results."""
        matches = self.search_medicine(name)
        for match in matches:
            version = re.search(r"(?:19|20)\d{2}(?:[^_]*?第\d+版)?", match["source"])
            match["version"] = version[0] if version else "版本未标注"
        return matches

    def search(self, diagnosis: str) -> list[GuidelineEvidence]:
        results = []
        for path in sorted(self.directory.glob("*")):
            if path.suffix.lower() not in {".txt", ".md"}:
                continue
            try:
                meta = Metadata.model_validate(json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8")))
                if not meta.verified or (meta.synthetic and not self.allow_synthetic):
                    continue
                if not any(k.strip() and (k in diagnosis or diagnosis in k) for k in meta.keywords):
                    continue
                content = path.read_text(encoding="utf-8").strip()
                if not content:
                    continue
                # Small local guideline documents; preserve exact source paragraphs.
                for index, paragraph in enumerate(content.split("\n\n")):
                    paragraph = paragraph.strip()
                    if paragraph:
                        results.append(GuidelineEvidence(guideline_id=f"{path.name}:{index}",
                            quote=paragraph, **meta.model_dump(exclude={"keywords", "verified"})))
            except (OSError, ValueError):
                # Missing/invalid metadata is never treated as authoritative evidence.
                continue
        return results[:20]
