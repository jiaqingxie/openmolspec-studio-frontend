"""Reproduce Simply2D's published scoring on complete predictions and document support."""

import gzip
import csv
import json
import sys
import zipfile
import types
from functools import lru_cache
from pathlib import Path
import numpy as np
from rdkit import Chem, RDLogger
from scripts.forward_benchmark_data import ROOT, digest

WORK = ROOT / ".runtime/precision/hc2"
WORK.mkdir(parents=True, exist_ok=True)
PUBLIC = WORK.parent / "multi/simply"
DATA = PUBLIC / "data"
FILES = {"OL500": "OL500_13C", "OL500_1H": "OL500_1H", "NP400": "NP400"}
REF = {"OL500": "simply2d", "OL500_1H": "simply2d_1h", "NP400": "simply2d"}


@lru_cache(1)
def checksums():
    path = PUBLIC / "SHA256SUMS.txt"
    if (
        digest(path)
        != "64ea640532d3789b7df59bd47ed385c22c83eee402b3538f29254a6a07e278bd"
    ):
        raise ValueError("Invalid benchmark checksums")
    return {
        s.split()[1]: s.split()[0] for s in path.read_text().splitlines() if s.strip()
    }


def checked(path):
    if digest(path) != checksums()[str(path.relative_to(PUBLIC))]:
        raise ValueError(path.name)
    return path


@lru_cache(1)
def author():
    # Only the published metric functions, from the pinned MIT distribution.
    path = PUBLIC / "simply2d_code.zip"
    if (
        digest(path)
        != "7be4108322dacd38b28630a3177a8d13d7f0574d056f03d386019392786e30f8"
    ):
        raise ValueError("Invalid author source")
    with zipfile.ZipFile(path) as z:
        src = z.read("simply2d/benchmarks/score.py")
    module = types.ModuleType("simply2d_metrics")
    exec(compile(src, "simply2d/benchmarks/score.py", "exec"), module.__dict__)
    return module


@lru_cache(3)
def panel(label):
    fn = checked(DATA / "benchmarks" / (FILES[label] + ".csv"))
    with fn.open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len({r["id"] for r in rows})
    for r in rows:
        mol = Chem.MolFromSmiles(r["smiles"])
        r["key"] = Chem.MolToInchiKey(mol)[:14]
        assert len(r["key"]) == 14
        r["solvent"] = r.get("solvent", r.get("h1_solvent")) or None
        r["group"] = r.get("doi") or r["id"].split("-")[0]
    return rows


def predictions(label, name):
    path = checked(DATA / "predictions" / label / (name + ".jsonl"))
    channel = "h1" if label == "OL500_1H" else "c13"
    out = {}
    for r in map(json.loads, path.read_text().splitlines()):
        assert r["id"] not in out
        if channel in r:
            out[r["id"]] = {int(k): v for k, v in r[channel].items()}
        elif "peaks" in r:
            out[r["id"]] = r["peaks"]
    return out


def score(label, row, pred, lines=False):
    m = author()
    if pred is None:
        return None
    if label == "OL500_1H":
        return m.score_h1(row["smiles"], json.loads(row["h1_signals"]), pred)
    if label == "NP400" and not lines:
        return (
            None
            if isinstance(pred, list)
            else m.score_per_atom(
                {int(i): v for i, v in json.loads(row["assigned"]).items()}, pred
            )
        )
    bounds = m.parse_lines(row["c13_list"])
    if isinstance(pred, list):
        return m.score_peaks(bounds, pred)
    return m.score_c13(
        row["smiles"],
        bounds,
        pred,
        [int(i) for i in row.get("split_atoms", "").split(",") if i],
    )


def benchmark(label, lines=False):
    import pandas as pd

    rows = panel(label)
    assert sorted(
        f.name for f in (DATA / "predictions" / label).glob("*.jsonl")
    ) == sorted(
        Path(n).name
        for n in checksums()
        if n.startswith("data/predictions/" + label + "/") and n.endswith(".jsonl")
    )
    scores = {}
    for file in sorted((DATA / "predictions" / label).glob("*.jsonl")):
        pred = predictions(label, file.stem)
        d = {r["id"]: score(label, r, pred.get(r["id"]), lines) for r in rows}
        s = pd.Series(d, dtype=float).dropna()
        if len(s):
            scores[file.stem] = s
    ref = scores[REF[label]]
    report = {}
    for name, x in scores.items():
        paired = author().paired(x, ref)
        report[name] = dict(
            n=len(x), mae=float(x.mean()), median=float(x.median()), paired=paired
        )
    dest = label + ("_lines" if lines else "")
    print(
        dest,
        len(rows),
        [
            (k, r["n"], round(r["mae"], 4))
            for k, r in sorted(report.items(), key=lambda t: t[1]["mae"])[:6]
        ],
        flush=True,
    )
    print(
        {
            k: round(r["mae"], 4)
            for k, r in report.items()
            if k in ["csp5", "nmrnetpp", "nmrnet", REF[label]]
        },
        flush=True,
    )
    (WORK / (dest + "_public.json")).write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )
    pd.DataFrame(scores).to_csv(WORK / (dest + "_public.csv"))


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    for label in FILES:
        benchmark(label)
        if label == "NP400":
            benchmark(label, True)
