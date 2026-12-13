"""Additional HPLC check on separate source windows. No training or model selection."""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import numpy as np
from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold

from scripts.evaluate_forward_candidates import summarize
from scripts.forward_benchmark_data import DATA, OUT, ROOT, digest, web_prediction

TIME = re.compile(r"(\d+(?:\.\d+)?)\s*(min(?:ute)?s?|s|sec(?:ond)?s?)\.?", re.I)
WINDOWS = 20
WIDTH = 16_000_000


def minutes(value):
    match = TIME.fullmatch(str(value).strip())
    if not match:
        return None
    scale = 60 if match[2].lower().startswith("s") else 1
    t = float(match[1])/scale
    return t if .2 <= t <= 60 else None


def extract(path):
    RDLogger.DisableLog("rdApp.*")
    ids, scaffolds = set(), set()
    with (DATA / "wj_hplc_rt.jsonl").open() as source:
        for row in map(json.loads, source):
            ids.add(row["ik14"])
            scaffolds.add(row["scaffold"])
    size = path.stat().st_size
    count = Counter()
    with path.open("rb") as source, (OUT / "rt_independent.jsonl").open("w") as out:
        for window in range(WINDOWS):
            start = int((window+.5)*size/WINDOWS)
            source.seek(start)
            source.readline()
            while source.tell() < start + WIDTH:
                line = source.readline()
                if not line:
                    break
                if b'"HPLC"' not in line:
                    continue
                for mol in json.loads(line).get("compounds", []):
                    h = next((sp for sp in mol.get("spectra") or [] if sp.get("spectrum_type") == "HPLC"), None)
                    if not h:
                        continue
                    count["hplc"] += 1
                    rt = minutes(h.get("retention_time") or h.get("measured_value"))
                    if rt is None:
                        continue
                    count["single_explicit_time"] += 1
                    smi = (mol.get("smiles_std") or mol.get("smiles") or "").strip()
                    if not smi or len(smi) > 350:
                        continue
                    m = Chem.MolFromSmiles(smi)
                    if not m or m.GetNumAtoms() < 2 or m.GetNumHeavyAtoms() > 100:
                        continue
                    key = Chem.MolToInchiKey(m).split("-")[0]
                    if not key or key in ids:
                        continue
                    smi = Chem.MolToSmiles(m)
                    scaf = MurckoScaffold.MurckoScaffoldSmiles(mol=m, includeChirality=False) or smi
                    if scaf in scaffolds:
                        continue
                    row = dict(smiles=smi, ik14=key, scaffold=scaf, window=window, rt_min=rt,
                               column=str(h.get("column") or "")[:50].strip(),
                               mobile_phase=str(h.get("mobile_phase") or "")[:60].strip())
                    ids.add(key)
                    count["selected"] += 1
                    out.write(json.dumps(row)+"\n")
            print(window, count, flush=True)
    return dict(source=path.name, size=size, windows=WINDOWS, width=WIDTH, counts=count)


def evaluate():
    from online_api import v7_tasks as web
    from online_api.forward_ensemble import Candidate

    web.torch.set_num_threads(1)
    model = Candidate(OUT / "rt")
    rows = list(map(json.loads, (OUT / "rt_independent.jsonl").read_text().splitlines()))
    if not rows:
        raise ValueError("No independent HPLC records")
    current, clean, pred = [], [], []
    for i, row in enumerate(rows):
        x, y = web_prediction("rt", row)
        current.append(x)
        clean.append(y)
        pred.append([model.predict(row)["retention_time_min"]])
        if i % 1000 == 0:
            print("scored", i, flush=True)
    group = np.array([("column" if r["column"] else "")+("phase" if r["mobile_phase"] else "")
                      or "neither" for r in rows])
    data = dict(current=np.array(current), clean=np.array(clean), y=np.array([[r["rt_min"]] for r in rows]),
                scaffold=np.array([r["scaffold"] for r in rows]))
    np.savez_compressed(OUT / "rt_independent_paired.npz", **data, candidate=pred, group=group)
    result = {"manifest_sha256": digest(OUT / "rt/model.json"),
              "data_sha256": digest(OUT / "rt_independent.jsonl")}
    for name in ["all", *np.unique(group)]:
        mask = group == name if name != "all" else np.ones(len(rows), bool)
        result[name] = stats = summarize("rt", data, mask, np.asarray(pred))
        print(name, stats["n"], stats["web"]["mae"], stats["candidate"]["mae"], stats["gain_vs_web"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    meta = extract(args.source)
    result = dict(extraction=meta, **evaluate())
    (ROOT / "results/hplc_replication_20261213.json").write_text(json.dumps(result, indent=2, allow_nan=False)+"\n")
