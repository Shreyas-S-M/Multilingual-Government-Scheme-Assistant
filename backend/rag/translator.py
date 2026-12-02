"""
Lightweight, zero-dependency, cached runtime translator for Indic languages.
Translates dynamic English scheme fields (benefits, documents, criterion reasons)
into Kannada (kn), Telugu (te), Tamil (ta), and Malayalam (ml) when deterministic
generation is active, with in-memory caching and graceful fallback.
"""
import json
import os
import threading
import urllib.parse
import urllib.request
from typing import Dict, List, Tuple

SUPPORTED_TARGET_LANGS = {"kn", "te", "ta", "ml"}
_CACHE: Dict[Tuple[str, str], str] = {}
_CACHE_LOCK = threading.Lock()
_MAX_CACHE_SIZE = 4096
_BATCH_SEP = "\n|||\n"


def _fetch_translation(text: str, target_lang: str, timeout: float = 3.5) -> str:
    """Calls the public Google Translate endpoint with a short timeout."""
    encoded = urllib.parse.quote(text)
    url = (
        f"https://translate.googleapis.com/translate_a/single"
        f"?client=gtx&sl=en&tl={target_lang}&dt=t&q={encoded}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if isinstance(data, list) and data and isinstance(data[0], list):
        return "".join(seg[0] for seg in data[0] if isinstance(seg, list) and seg and seg[0])
    return text


def translate_text(text: str, target_lang: str) -> str:
    """Translates a single string from English to target_lang, using cache and safe fallback."""
    if not text or not text.strip() or target_lang not in SUPPORTED_TARGET_LANGS:
        return text
    if os.getenv("DISABLE_RUNTIME_TRANSLATION", "").lower() == "true":
        return text
    if os.getenv("PYTEST_CURRENT_TEST") and os.getenv("FORCE_TRANSLATION", "").lower() != "true":
        return text

    key = (target_lang, text)
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
    if cached is not None:
        return cached

    try:
        translated = _fetch_translation(text, target_lang).strip() or text
    except Exception:
        return text

    with _CACHE_LOCK:
        if len(_CACHE) >= _MAX_CACHE_SIZE:
            _CACHE.clear()
        _CACHE[key] = translated
    return translated


def translate_batch(texts: List[str], target_lang: str) -> List[str]:
    """Translates a list of strings in minimal HTTP requests with per-string caching."""
    if not texts or target_lang not in SUPPORTED_TARGET_LANGS:
        return texts
    if os.getenv("DISABLE_RUNTIME_TRANSLATION", "").lower() == "true":
        return texts
    if os.getenv("PYTEST_CURRENT_TEST") and os.getenv("FORCE_TRANSLATION", "").lower() != "true":
        return texts

    results: List[str] = list(texts)
    missing_indices: List[int] = []
    missing_unique: List[str] = []
    seen_missing = set()

    with _CACHE_LOCK:
        for idx, t in enumerate(texts):
            if not t or not t.strip():
                continue
            cached = _CACHE.get((target_lang, t))
            if cached is not None:
                results[idx] = cached
            else:
                missing_indices.append(idx)
                if t not in seen_missing:
                    seen_missing.add(t)
                    missing_unique.append(t)

    if not missing_unique:
        return results

    # Translate uncached unique strings in chunks to minimize round-trips
    translated_map: Dict[str, str] = {}
    chunk: List[str] = []
    chunk_len = 0

    def flush_chunk(items: List[str]):
        if not items:
            return
        if len(items) == 1:
            translated_map[items[0]] = translate_text(items[0], target_lang)
            return
        joined = _BATCH_SEP.join(items)
        try:
            raw = _fetch_translation(joined, target_lang, timeout=4.5)
            parts = [p.strip() for p in raw.split("|||")]
            if len(parts) == len(items):
                for orig, trans in zip(items, parts):
                    val = trans or orig
                    translated_map[orig] = val
                    with _CACHE_LOCK:
                        if len(_CACHE) >= _MAX_CACHE_SIZE:
                            _CACHE.clear()
                        _CACHE[(target_lang, orig)] = val
                return
        except Exception:
            pass
        # Fallback to individual calls if batch delimiter split didn't align
        for orig in items:
            translated_map[orig] = translate_text(orig, target_lang)

    for item in missing_unique:
        if chunk and chunk_len + len(item) + len(_BATCH_SEP) > 2200:
            flush_chunk(chunk)
            chunk = []
            chunk_len = 0
        chunk.append(item)
        chunk_len += len(item) + len(_BATCH_SEP)
    flush_chunk(chunk)

    for idx in missing_indices:
        orig = texts[idx]
        results[idx] = translated_map.get(orig, orig)

    return results

