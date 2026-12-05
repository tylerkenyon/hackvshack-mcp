from __future__ import annotations

import os
from functools import lru_cache
from typing import Any, Optional

import requests


class GoogleTranslator:
    gtxUrl = "https://translate.googleapis.com/translate_a/single"
    cloudV2Url = "https://translation.googleapis.com/language/translate/v2"

    def __init__(
        self,
        apiKey: Optional[str] = None,
        defaultSource: str = "auto",
        defaultTarget: str = "en",
        enabled: bool = True,
        timeout: int = 15,
    ) -> None:
        self.apiKey = apiKey or os.getenv("GOOGLE_TRANSLATE_API_KEY") or None
        self.defaultSource = defaultSource
        self.defaultTarget = defaultTarget
        self.enabled = enabled
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                )
            }
        )

    def translate(
        self,
        text: str,
        targetLang: Optional[str] = None,
        sourceLang: Optional[str] = None,
    ) -> dict[str, Any]:
        if not text or not text.strip():
            return {"text": text, "translated": text, "detectedLang": None}

        target = targetLang or self.defaultTarget
        source = sourceLang or self.defaultSource
        if source == target:
            return {"text": text, "translated": text, "detectedLang": source}

        translated, detected = self.translateCached(text, source, target)
        return {
            "text": text,
            "translated": translated,
            "detectedLang": detected,
            "targetLang": target,
        }

    def translateText(
        self,
        text: str,
        targetLang: Optional[str] = None,
        sourceLang: Optional[str] = None,
    ) -> str:
        if not self.enabled or not text or not text.strip():
            return text
        target = targetLang or self.defaultTarget
        if target.lower() in ("off", "none", "raw"):
            return text
        try:
            return self.translate(text, targetLang=target, sourceLang=sourceLang)["translated"]
        except Exception:
            return text

    @lru_cache(maxsize=2048)
    def translateCached(self, text: str, source: str, target: str) -> tuple[str, Optional[str]]:
        if self.apiKey:
            return self.translateCloudV2(text, source, target)
        return self.translateGtxChunked(text, source, target)

    def translateCloudV2(self, text: str, source: str, target: str) -> tuple[str, Optional[str]]:
        payload: dict[str, Any] = {"q": text, "target": target, "format": "text"}
        if source and source != "auto":
            payload["source"] = source
        resp = self.session.post(
            self.cloudV2Url,
            params={"key": self.apiKey},
            json=payload,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()["data"]["translations"][0]
        return data["translatedText"], data.get("detectedSourceLanguage")

    def translateGtxChunked(self, text: str, source: str, target: str) -> tuple[str, Optional[str]]:
        maxLen = 3500
        if len(text) <= maxLen:
            return self.translateGtx(text, source, target)

        chunks: list[str] = []
        current: list[str] = []
        currentLen = 0
        for line in text.splitlines(keepends=True):
            if currentLen + len(line) > maxLen and current:
                chunks.append("".join(current))
                current = [line]
                currentLen = len(line)
            else:
                current.append(line)
                currentLen += len(line)
        if current:
            chunks.append("".join(current))

        outParts: list[str] = []
        detected: Optional[str] = None
        for chunk in chunks:
            tr, det = self.translateGtx(chunk, source, target)
            outParts.append(tr)
            if detected is None:
                detected = det
        return "".join(outParts), detected

    def translateGtx(self, text: str, source: str, target: str) -> tuple[str, Optional[str]]:
        resp = self.session.get(
            self.gtxUrl,
            params={
                "client": "gtx",
                "sl": source,
                "tl": target,
                "dt": "t",
                "q": text,
            },
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        translated = "".join(seg[0] for seg in (data[0] or []) if seg and seg[0])
        detected = data[2] if len(data) > 2 else None
        return translated, detected

    def translateFields(
        self,
        obj: Any,
        keys: tuple[str, ...] = (
            "title",
            "name",
            "description",
            "text",
            "content",
            "category",
            "snippet",
            "prefix",
            "status",
            "message",
            "tagline",
            "forumTitle",
            "role",
        ),
        targetLang: Optional[str] = None,
    ) -> Any:
        target = targetLang or self.defaultTarget
        if not self.enabled or target.lower() in ("off", "none", "raw"):
            return obj

        uniqueTexts: list[str] = []
        seen: set[str] = set()

        def collect(node: Any) -> None:
            if isinstance(node, list):
                for item in node:
                    collect(item)
            elif isinstance(node, dict):
                for k, v in node.items():
                    if k in keys and isinstance(v, str) and v.strip():
                        if v not in seen:
                            seen.add(v)
                            uniqueTexts.append(v)
                    elif isinstance(v, (dict, list)):
                        collect(v)

        collect(obj)
        if not uniqueTexts:
            return obj

        sep = "\n<|||>\n"
        mapping: dict[str, str] = {}
        batch: list[str] = []
        batchLen = 0

        def flushBatch() -> None:
            nonlocal batch, batchLen
            if not batch:
                return
            joined = sep.join(batch)
            try:
                translatedJoined = self.translateText(joined, targetLang=target)
                parts = translatedJoined.split("<|||>")
                if len(parts) == len(batch):
                    for orig, tr in zip(batch, parts):
                        mapping[orig] = tr.strip()
                    batch = []
                    batchLen = 0
                    return
            except Exception:
                pass
            for orig in batch:
                mapping[orig] = self.translateText(orig, targetLang=target)
            batch = []
            batchLen = 0

        for text in uniqueTexts:
            if len(text) > 2500:
                flushBatch()
                mapping[text] = self.translateText(text, targetLang=target)
                continue
            if batchLen + len(text) + len(sep) > 3000 and batch:
                flushBatch()
            batch.append(text)
            batchLen += len(text) + len(sep)
        flushBatch()

        def apply(node: Any) -> Any:
            if isinstance(node, list):
                return [apply(item) for item in node]
            if isinstance(node, dict):
                result = dict(node)
                for k in list(result.keys()):
                    v = result[k]
                    if k in keys and isinstance(v, str) and v.strip():
                        tr = mapping.get(v, v)
                        if tr != v:
                            result[f"{k}Original"] = v
                            result[k] = tr
                    elif isinstance(v, (dict, list)):
                        result[k] = apply(v)
                return result
            return node

        return apply(obj)
