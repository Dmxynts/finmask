# -*- coding: utf-8 -*-
"""Base recognizer interface."""

from __future__ import annotations

from abc import ABC, abstractmethod

from finmask.models import Detection, MaskMode


class BaseRecognizer(ABC):
    """Abstract base class for PII and financial entity recognizers."""

    name: str = "base"

    @abstractmethod
    def detect(self, text: str, mode: MaskMode) -> list[Detection]:
        """Detect sensitive spans in `text` for the given `mode`."""
        raise NotImplementedError
