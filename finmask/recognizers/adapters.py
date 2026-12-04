# -*- coding: utf-8 -*-
"""Optional deep NER adapters (GLiNER and strictly localhost Ollama)."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request

from finmask.models import Detection, EntityType, MaskMode
from finmask.recognizers.base import BaseRecognizer


class GLiNERRecognizer(BaseRecognizer):
    """Optional zero-shot NER adapter backed by `gliner` if installed."""

    name = "gliner"

    def __init__(self, model_name: str = "urchade/gliner_multi-v2.1"):
        try:
            from gliner import GLiNER  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "GLiNER backend is optional and not installed. "
                "Install it with: uv pip install gliner"
            ) from exc
        self._model = GLiNER.from_pretrained(model_name)

    def detect(self, text: str, mode: MaskMode) -> list[Detection]:
        labels = ["person", "organization", "financial product", "bank account"]
        preds = self._model.predict_entities(text, labels, threshold=0.45)
        type_map = {
            "person": EntityType.PERSON,
            "organization": EntityType.ORG,
            "financial product": EntityType.PRODUCT,
            "bank account": EntityType.SEC_ACCOUNT,
        }
        results: list[Detection] = []
        for item in preds:
            et = type_map.get(item.get("label", ""), EntityType.CUSTOM)
            results.append(
                Detection(
                    start=int(item["start"]),
                    end=int(item["end"]),
                    text=str(item["text"]),
                    entity_type=et,
                    source=self.name,
                    priority=65,
                )
            )
        return results


class OllamaRecognizer(BaseRecognizer):
    """Optional strictly-localhost Ollama NER adapter (loopback only)."""

    name = "ollama"

    def __init__(self, endpoint: str = "http://127.0.0.1:11434/api/generate", model: str = "qwen2.5:3b"):
        parsed = urllib.parse.urlparse(endpoint)
        if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError(f"Ollama endpoint must be loopback-only, got: {parsed.hostname}")
        self.endpoint = endpoint
        self.model = model

    def detect(self, text: str, mode: MaskMode) -> list[Detection]:
        prompt = (
            "Extract sensitive Chinese financial entities as JSON list of "
            '{"text": str, "type": "ORG|PERSON|PRODUCT"}. Text:\n' + text[:2000]
        )
        payload = json.dumps({"model": self.model, "prompt": prompt, "stream": False}).encode("utf-8")
        req = urllib.request.Request(
            self.endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        raw = data.get("response", "[]")
        try:
            items = json.loads(raw)
        except json.JSONDecodeError:
            return []
        results: list[Detection] = []
        for item in items:
            t = str(item.get("text", "")).strip()
            if not t:
                continue
            et_str = str(item.get("type", "CUSTOM")).upper()
            et = EntityType[et_str] if et_str in EntityType.__members__ else EntityType.CUSTOM
            idx = text.find(t)
            while idx != -1:
                results.append(Detection(idx, idx + len(t), t, et, self.name, priority=68))
                idx = text.find(t, idx + len(t))
        return results
