"""Small pure helpers shared by the live adapters."""
from __future__ import annotations

import hashlib
import html
import re


def doc_id(key: str) -> str:
    return hashlib.sha1(key.encode()).hexdigest()[:16]


def strip_html(s: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s or "")).split())


def mentions(text: str, terms: list[str]) -> bool:
    """True if any term appears as a whole word (plural 's' allowed). Case-insensitive, except short
    all-caps terms such as STR, which must match exactly so 'str.' street names don't count."""
    for t in terms:
        flags = 0 if (t.isupper() and len(t) <= 3) else re.I
        if re.search(rf"(?<!\w){re.escape(t)}(?:s)?(?!\w)", text or "", flags):
            return True
    return False
