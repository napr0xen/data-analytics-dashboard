"""Check that numbers in a written answer can be traced to computed results."""

import math
import re

NUMBER = re.compile(r"(?<![\w.])[-+−]?[$€£₹]?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s?(%|[kKmMbB](?![a-zA-Z])|thousand|million|billion)?")
DATES = re.compile(r"\b\d{4}-\d{2}(-\d{2})?\b|\b\d{4}Q[1-4]\b|\b(19|20)\d{2}\b")
LIST_MARKER = re.compile(r"(?m)^\s*\d{1,2}[.)]\s")
SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}


def _parse(match) -> tuple[float, float, str]:
    """Return the value, half a unit of its last shown digit, and its suffix."""
    whole, decimals, suffix = match.group(1), match.group(2) or "", (match.group(3) or "").lower()
    scale = SCALE.get(suffix, 1)
    value = float(whole.replace(",", "") + decimals)
    precision = 10 ** -(len(decimals) - 1) if decimals else 1
    return value * scale, 0.5 * precision * scale, suffix


def _collect(node, out: set[float]) -> None:
    if isinstance(node, dict):
        for child in node.values():
            _collect(child, out)
    elif isinstance(node, list):
        for child in node:
            _collect(child, out)
    elif isinstance(node, str):
        for match in NUMBER.finditer(DATES.sub(" ", node)):
            out.add(abs(_parse(match)[0]))
    elif isinstance(node, (int, float)) and not isinstance(node, bool) and math.isfinite(node):
        out.add(abs(float(node)))


def unverified_numbers(answer: str, evidence: list) -> list[str]:
    known: set[float] = set()
    _collect(evidence, known)
    missing = []
    text = LIST_MARKER.sub("", DATES.sub(" ", answer))
    for match in NUMBER.finditer(text):
        value, slack, suffix = _parse(match)
        if not suffix and value == int(value) and value <= 12:
            continue  # small counts such as "top 3" or "2 regions"
        candidates = [value, value / 100] if suffix == "%" else [value]
        slacks = [slack, slack / 100] if suffix == "%" else [slack]
        if not any(abs(k - c) <= s + 1e-9 for c, s in zip(candidates, slacks) for k in known):
            missing.append(match.group(0).strip())
    return list(dict.fromkeys(missing))
