"""Prepare external TU Wien panels and predictions, with structure- and rank-level checks."""

from __future__ import annotations
import csv
import gzip
import json
import sys
import hashlib
from collections import Counter
from rdkit import Chem, RDLogger
import numpy as np
import torch
from openmolspec.solution_shifts import analyte, site_features, solvent_id
from scripts.data_precision_multi import WORK, base, digest
from scripts.cache_precision_multi import original, neural

SIMPLY = WORK / "simply"
RECENT = SIMPLY / "data/heteronuclei/recent"


def verified(path):
    sums = SIMPLY / "SHA256SUMS.txt"
    assert (
        hashlib.md5(sums.read_bytes()).hexdigest() == "61bd2e34dafa401612500b82b420cd29"
    )
    expected = {
        line.split()[1]: line.split()[0]
        for line in sums.read_text().splitlines()
        if line.strip()
    }
    assert digest(path) == expected[str(path.relative_to(SIMPLY))]
    with path.open() as fp:
        return list(csv.DictReader(fp))


def prepare(nuc):
    with gzip.open(base(nuc) / "identity-splits.tsv.gz", "rt") as f:
        known = {line.split()[0] for line in f}
    data = verified(RECENT / (nuc + "_set.csv"))
    models = {}
    for file in sorted((RECENT / nuc).glob("*.csv")):
        refs = verified(file)
        label = "Simply2D" if file.stem == "ours" else file.stem
        models[label] = {(r["smiles"], int(r["rank"])): float(r["pred"]) for r in refs}
        assert len(models[label]) == len(refs)
    rows = []
    skip = Counter()
    for entry in data:
        s = entry["smiles"]
        try:
            m, idx = analyte(s, nuc)
        except (ValueError, RuntimeError):
            skip["unsupported"] += 1
            continue
        key = Chem.MolToInchiKey(m)[:14]
        if key != entry["key"]:
            skip["identity_mismatch"] += 1
            continue
        if key in known:
            skip["known"] += 1
            continue
        sites = site_features(m, nuc)
        groups = [g for g, _, _ in sites]
        mol = Chem.MolFromSmiles(s)
        rank = Chem.CanonicalRankAtoms(mol, breakTies=False)
        ranks = [rank[idx[g[0]]] for g in groups]
        if len(set(ranks)) != len(groups) or len(groups) != int(entry["n_classes"]):
            skip["rank_mismatch"] += 1
            continue
        assert all(len({rank[idx[i]] for i in g}) == 1 for g in groups)
        values = {k: [d.get((s, r)) for r in ranks] for k, d in models.items()}
        if any(
            v is None or not np.isfinite(v) for pred in values.values() for v in pred
        ):
            skip["incomplete_common_predictions"] += 1
            continue
        peaks = json.loads(entry["peaks"])
        windows = [
            (float(q.get("lo", q.get("v"))), float(q.get("hi", q.get("v"))))
            for q in peaks
        ]
        assert 0 < len(windows) == int(entry["n_lines"]) <= len(groups)
        assert all(lo <= hi for lo, hi in windows)
        sol = solvent_id(
            {"DMSO": "DMSO-d6", "acetone": "acetone-d6"}.get(
                entry["solvent"], entry["solvent"]
            )
        )
        graph = [key, s, entry["si"], groups, sol, [0.0] * len(groups), "recent"]
        rows.append(
            dict(
                graph=graph,
                windows=windows,
                refs=values,
                solvent=entry["solvent"],
                ranks=ranks,
            )
        )
    assert len({r["graph"][0] for r in rows}) == len(rows)
    report = dict(
        doi="10.48436/3grjr-bv496",
        nucleus=nuc,
        total=len(data),
        eligible=len(rows),
        multi=sum(len(r["graph"][3]) > 1 for r in rows),
        skip=skip,
        models=list(models),
        source=digest(RECENT / (nuc + "_set.csv")),
        excluded_split=digest(base(nuc) / "identity-splits.tsv.gz"),
    )
    print(report, flush=True)
    folder = WORK / nuc
    dest = folder / "recent.jsonl"
    dest.write_text("".join(json.dumps(r) + "\n" for r in rows))
    report["sha256"] = digest(dest)
    (folder / "recent.json").write_text(json.dumps(report, indent=2) + "\n")
    return [r["graph"] for r in rows]


def main(nuc):
    rows = prepare(nuc)
    folder = WORK / nuc
    path = WORK.parent / "solution" / nuc
    cfg = json.loads((path / "ensemble.json").read_text())
    assert cfg["baseline"] == digest(base(nuc) / "model.json")
    web = original(nuc, rows)
    prior = neural(path, cfg, rows)
    np.savez_compressed(
        folder / "recent_base.npz",
        web=web,
        prior=prior,
        rows=digest(folder / "recent.jsonl"),
        neural=digest(path / "ensemble.json"),
        base=cfg["baseline"],
    )


if __name__ == "__main__":
    torch.set_num_threads(1)
    RDLogger.DisableLog("rdApp.*")
    for nuc in sys.argv[1:]:
        main(nuc)
