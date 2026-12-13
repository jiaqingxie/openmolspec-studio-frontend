"""Column, flow and eluent descriptors from user-supplied HPLC conditions."""

from __future__ import annotations

import hashlib
import re
from collections import Counter

import numpy as np

DURATION = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*(min(?:utes?)?\b|秒|分钟|sec(?:onds?)?\b)", re.I
)
FLOW = re.compile(r"(\d+(?:\.\d+)?)\s*(ml|μl|ul)\s*/\s*min", re.I)
DIMS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:mm)?\s*[x×*]\s*(\d+(?:\.\d+)?)")
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def method_features(row):
    col = (row.get("column") or "").lower().strip()
    phase = (row.get("mobile_phase") or "").lower().strip()
    duration = [
        float(x) / (60 if unit.startswith(("s", "秒")) else 1)
        for x, unit in DURATION.findall(phase)
    ]
    flow = [
        float(x) / (1 if unit == "ml" else 1000)
        for x, unit in FLOW.findall(phase + " " + col)
    ]
    dims = DIMS.search(col)
    percentages = [float(v) for v in PERCENT.findall(phase) if 1 <= float(v) <= 100]
    aliases = {
        "acetonitrile": "mecn",
        "ch3cn": "mecn",
        "acn": "mecn",
        "methanol": "meoh",
        "ch3oh": "meoh",
        "water": "h2o",
        "trifluoroacetic acid": "tfa",
        "formic acid": "hcooh",
        "c-18": "c18",
        "ods": "c18",
        "reverse phase": "rp",
    }
    vector = np.zeros(1024, dtype=np.float32)
    for i, text in enumerate([col, phase]):
        if not text:
            continue
        for source, target in aliases.items():
            text = text.replace(source, target)
        tokens = re.findall(r"[a-z]+\d*|\d+(?:\.\d+)?%?|[\u4e00-\u9fff]", text)
        for token, n in Counter(
            tokens + [u + " " + v for u, v in zip(tokens, tokens[1:])] + [text]
        ).items():
            key = (
                int.from_bytes(
                    hashlib.blake2s(token.encode(), digest_size=4).digest(), "little"
                )
                % 512
            )
            vector[512 * i + key] += min(n, 2)
    desc = [
        len(col),
        len(phase),
        bool(duration),
        max(duration, default=0),
        min(duration, default=0),
        bool(flow),
        float(np.mean(flow)) if flow else 0,
        float(dims[1]) if dims else 0,
        float(dims[2]) if dims else 0,
        min(percentages, default=0),
        max(percentages, default=0),
        any(x in col for x in ("chiral", "ad-h", "od-h", "amylose", "cellulose")),
        any(x in col for x in ("uplc", "uhplc", "acquity", "beh", "1.7")),
        any(x in col for x in ("prep", "semi-prep", "preparative")),
        any(x in phase for x in ("gradient", "over", " to ", "→", "梯度")),
    ]
    return vector.clip(max=3), np.array(desc, dtype=np.float32)
