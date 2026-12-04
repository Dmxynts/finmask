# -*- coding: utf-8 -*-
"""Offline jieba POS-based NER recognizer with surname and whitelist guards."""

from __future__ import annotations

import logging
import re

import jieba
import jieba.posseg as pseg

from finmask.models import Detection, EntityType, MaskMode
from finmask.recognizers.base import BaseRecognizer
from finmask.whitelist import COMMON_SURNAMES, NON_PERSON_FRAGMENTS, PUBLIC_WHITELIST

jieba.setLogLevel(logging.ERROR)

_CN_ONLY_RE = re.compile(r"^[\u4e00-\u9fa5]+$")


class JiebaRecognizer(BaseRecognizer):
    """Lightweight offline Chinese NER using jieba POS tags (`nr`, `nt`)."""

    name = "jieba"

    def detect(self, text: str, mode: MaskMode) -> list[Detection]:
        if not text:
            return []
        results: list[Detection] = []
        offset = 0
        for pair in pseg.cut(text):
            word = pair.word
            flag = pair.flag
            start = text.find(word, offset)
            if start == -1:
                start = offset
            end = start + len(word)
            offset = end

            if not word or word in PUBLIC_WHITELIST:
                continue

            if flag == "nr":
                if (
                    2 <= len(word) <= 4
                    and _CN_ONLY_RE.match(word)
                    and ((word[0] in COMMON_SURNAMES) or (len(word) >= 3 and word[:2] in COMMON_SURNAMES))
                    and not any(frag in word for frag in NON_PERSON_FRAGMENTS)
                ):
                    results.append(Detection(start, end, word, EntityType.PERSON, self.name, priority=50))
            elif flag == "nt":
                if len(word) >= 3 and _CN_ONLY_RE.match(word) and word not in PUBLIC_WHITELIST:
                    results.append(Detection(start, end, word, EntityType.ORG, self.name, priority=50))

        return results
