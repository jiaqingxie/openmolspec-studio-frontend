"""Collect additional, disjoint measured HPLC, coupling and IR labels from WanJuan."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold

from scripts.forward_benchmark_data import DATA, OUT, ROOT
from scripts.replicate_hplc import minutes

DEST = ROOT / ".runtime/precision"
TASK = {"rt": "wj_hplc_rt", "j": "wj_1H_j", "ir": "wj_exp_ir"}
PEAK = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:-\s*\d+(?:\.\d+)?)?\s*\(([^)]{1,95})\)"
)
COUPLING = re.compile(
    r"\bJ\s*=\s*(\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?)*)\s*(?:Hz\b|[,)]|$)", re.I
)


def labels(spectra):
    selected = {}
    for sp in spectra:
        name = sp.get("spectrum_type")
        if name == "HPLC" and "rt" not in selected:
            t = minutes(sp.get("retention_time") or sp.get("measured_value"))
            if t is not None:
                selected["rt"] = dict(
                    rt_min=t,
                    column=str(sp.get("column") or "")[:50].strip(),
                    mobile_phase=str(sp.get("mobile_phase") or "")[:60].strip(),
                )
        elif name == "1H NMR" and "j" not in selected:
            text = str(sp.get("chemical_shift") or "")
            if "J" not in text:
                continue
            values = []
            for peak in PEAK.finditer(text):
                if float(peak[1]) > 16:
                    continue
                m = COUPLING.search(peak[2])
                if m:
                    values.extend(
                        v for v in map(float, m[1].split(",")) if 0.2 <= v <= 22
                    )
            if len(values) >= 2:
                selected["j"] = dict(j_all=values[:40])
        elif (
            name in ("IR", "FTIR")
            and "ir" not in selected
            and isinstance(sp.get("peaks"), list)
        ):
            vals = set()
            for value in sp["peaks"]:
                if isinstance(value, dict):
                    value = value.get("wavenumber") or value.get("value")
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    continue
                if 400 <= value <= 4000:
                    vals.add(value)
            if len(vals) >= 3:
                selected["ir"] = dict(peaks_cm1=sorted(vals)[:50])
    return selected


def scaffold_key(mol):
    return MurckoScaffold.MurckoScaffoldSmiles(
        mol=mol, includeChirality=False
    ) or Chem.MolToSmiles(mol, isomericSmiles=False)


def partition(scaffold):
    d = hashlib.sha256(("precision-v1|" + scaffold).encode()).digest()
    h = int.from_bytes(d[:4], "big") % 100
    return "confirm" if h < 12 else "val" if h < 22 else "train"


def run(path, windows, width, name):
    RDLogger.DisableLog("rdApp.*")
    blocked, seen = {}, {}
    for task, stem in TASK.items():
        blocked[task], seen[task] = set(), set()
        files = [DATA / (stem + ".jsonl")]
        if task == "rt":
            files.append(OUT / "rt_independent.jsonl")
        for f in files:
            with f.open() as stream:
                for row in map(json.loads, stream):
                    seen[task].add(row["ik14"])
                    scaf = row["scaffold"]
                    if scaf == row["smiles"] and (
                        "@" in scaf or "/" in scaf or "\\" in scaf
                    ):
                        scaf = scaffold_key(Chem.MolFromSmiles(scaf))
                    blocked[task].add(scaf)
    print("excluded", {k: len(v) for k, v in blocked.items()}, flush=True)
    DEST.mkdir(exist_ok=True, parents=True)
    size = path.stat().st_size
    counts = Counter()
    with path.open("rb") as source, (DEST / (name + ".jsonl.partial")).open("w") as out:
        for window in range(windows):
            # Start at partition boundaries, avoiding the earlier mid-window sample.
            start = window * size // windows
            source.seek(start)
            if start:
                source.readline()
            while source.tell() < min(start + width, size):
                pos = source.tell()
                line = source.readline()
                if not line:
                    break
                if not any(
                    k in line for k in (b'"HPLC"', b'"IR"', b'"FTIR"', b"J=", b"J =")
                ):
                    continue
                for comp in json.loads(line).get("compounds") or []:
                    smi = (comp.get("smiles_std") or comp.get("smiles") or "").strip()
                    if not smi or len(smi) > 350 or "." in smi:
                        continue
                    targets = labels(comp.get("spectra") or [])
                    if not targets:
                        continue
                    mol = Chem.MolFromSmiles(smi)
                    if not mol or not 2 <= mol.GetNumHeavyAtoms() <= 100:
                        continue
                    key = Chem.MolToInchiKey(mol).split("-")[0]
                    if not key or all(key in seen[k] for k in targets):
                        continue
                    scaffold = scaffold_key(mol)
                    split = partition(scaffold)
                    for task, target in targets.items():
                        if key in seen[task] or scaffold in blocked[task]:
                            continue
                        seen[task].add(key)
                        record = dict(
                            task=task,
                            split=split,
                            ik14=key,
                            scaffold=scaffold,
                            smiles=Chem.MolToSmiles(mol),
                            source_pos=pos,
                            **target,
                        )
                        out.write(json.dumps(record, ensure_ascii=False) + "\n")
                        counts[task + "/" + split] += 1
            print(window + 1, dict(counts), flush=True)
            out.flush()
    (DEST / (name + ".jsonl.partial")).replace(DEST / (name + ".jsonl"))
    (DEST / (name + ".json")).write_text(
        json.dumps(
            dict(size=size, windows=windows, width=width, counts=counts), indent=2
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("--windows", type=int, default=20)
    p.add_argument("--width", type=int, default=100_000_000)
    p.add_argument("--name", default="additional")
    a = p.parse_args()
    run(a.source, a.windows, a.width, a.name)
