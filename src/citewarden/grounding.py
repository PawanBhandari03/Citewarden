"""Grounding: the model proposes a claim with a supporting quote; code checks the quote.

A claim survives only if its quote appears (after normalising whitespace, case, quotes
and dashes) in the source text the model was shown. Otherwise it is dropped and the drop
is logged. This is how "every claim in a note is checked against the source by code".
"""

from __future__ import annotations

import re
import unicodedata

_QUOTES = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"}


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    for a, b in _QUOTES.items():
        text = text.replace(a, b)
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text.strip(" .\"'")


def verify_quote(quote: str, source: str, min_chars: int = 20) -> bool:
    q = normalise(quote)
    if len(q) < min_chars:
        return False
    return q in normalise(source)


def check_claims(claims: list[dict], source: str) -> tuple[list[dict], list[dict]]:
    """Split claims into (verified, rejected). Each claim: {"claim": str, "quote": str}."""
    ok, bad = [], []
    for c in claims:
        (ok if verify_quote(c.get("quote", ""), source) else bad).append(c)
    return ok, bad
