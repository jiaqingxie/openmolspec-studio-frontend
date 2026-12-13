"""Independent HSQC-Atlas comparison of TransPeakNet and mixed site coordinates."""

import argparse
import gzip
import hashlib
import json
from collections import Counter

import numpy as np
import torch
from rdkit import Chem, RDLogger

from online_api.precision import hmbc_model
from online_api.warm_worker import _run_transpeaknet
from openmolspec.solution_shifts import solvent_id
from openmolspec_bench.nmr_cosine import peak_profile_cosine
from openmolspec_bench.transpeaknet import SOLVENT_CLASS
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import DATA, ROOT, digest
from scripts.prepare_hsqc_benchmarks import identity, matched_count

SOURCE = ROOT / ".runtime/transpeaknet-source"
DIR = ROOT / ".runtime/precision/hc_2d"
CACHE = ROOT / ".runtime/forward-tuning/hsqc-paired.jsonl.gz"
ATLAS = DATA / "public_hsqc_atlas.jsonl"


def records():
    assert (
        digest(ATLAS)
        == json.loads((DIR / "ensemble.json").read_text())["datasets"][ATLAS.name]
    )
    meta = json.loads((ROOT / "results/hsqc_benchmarks/sources.json").read_text())
    assert digest(CACHE) == meta["sources"]["calibration_cache"]
    pools = {
        k: set(v)
        for k, v in json.loads((DIR / "hsqc_exclude.json").read_text()).items()
    }
    assert {k: len(v) for k, v in pools.items()} == meta["pool_unique_connectivities"]
    exclude = set.union(*pools.values())
    rows = [r for r in map(json.loads, ATLAS.open()) if r["split"] in ("test", "val")]
    test_scaffolds = {r["scaffold"] for r in rows if r["split"] == "test"}
    external = []
    with gzip.open(ROOT / "results/hsqc_benchmarks/2dnmrgym.jsonl.gz", "rt") as f:
        for r in map(json.loads, f):
            key = r["connectivity"]
            if key in exclude or r["listed_in"] or identity(r["smiles"]) != key:
                continue
            exclude.add(key)
            external.append(
                dict(
                    ik14=key,
                    smiles=r["smiles"],
                    solvent=r["solvent"],
                    scaffold=key,
                    peaks=[dict(c=c, h=h) for c, h in r["peaks_c_h_ppm"]],
                )
            )
    kept = {"test": [], "val": []}
    counts = Counter()
    for r in sorted(
        rows, key=lambda r: (r["split"], hashlib.sha256(r["spec_id"].encode()).digest())
    ):
        key = identity(r["smiles"])
        if not key or key != r["ik14"] or not r["peaks"]:
            counts["bad_record"] += 1
            continue
        if key in exclude or (r["split"] == "val" and r["scaffold"] in test_scaffolds):
            counts["overlap"] += 1
            continue
        mol = Chem.MolFromSmiles(r["smiles"])
        if (
            "." in r["smiles"]
            or Chem.AddHs(mol).GetNumAtoms() > 180
            or not any(
                a.GetAtomicNum() == 6 and a.GetTotalNumHs() for a in mol.GetAtoms()
            )
        ):
            counts["scope"] += 1
            continue
        exclude.add(key)
        kept[r["split"]].append(r)
    with gzip.open(ROOT / ".runtime/forward-tuning/hc-assigned.jsonl.gz", "rt") as f:
        assigned = {r[0] for r in map(json.loads, f)}
    unique = [r for r in external if r["ik14"] not in assigned]
    kept["external"] = [
        r
        for r in unique
        if "." not in r["smiles"]
        and Chem.AddHs(Chem.MolFromSmiles(r["smiles"])).GetNumAtoms() <= 180
    ]
    counts["external_scope"] = len(unique) - len(kept["external"])
    print("eligible", {k: len(v) for k, v in kept.items()}, dict(counts), flush=True)
    return kept, dict(counts)


def evaluate(r, net, weights):
    smi = r["smiles"]
    solvent = {
        "C5D5N": "pyridine-d5",
        "MeOD": "CD3OD",
        "methanol-d4": "CD3OD",
        "Methanol-d4": "CD3OD",
    }.get(r["solvent"], r["solvent"])
    if solvent not in SOLVENT_CLASS:
        solvent = "unknown"
    base = _run_transpeaknet(dict(smiles=smi, source=SOURCE, solvent=solvent))[
        "hsqc_predicted"
    ]
    coords = {
        n: {
            i: s["shift_ppm"]
            for s in net.predict(
                smi, n, solvent_id(solvent if solvent != "unknown" else "")
            )
            for i in s["atom_indices"]
        }
        for n in ("13C", "1H")
    }
    xy = np.array([p["ppm"] for p in base])
    ids = [p["carbon_atom_index"] for p in base]
    g = np.array([[coords[n][i] for n in ("13C", "1H")] for i in ids])
    # Preserve the two H head offsets for methylene sites.
    centers = {i: xy[np.array(ids) == i].mean(0) for i in set(ids)}
    delta = g - np.array([centers[i] for i in ids])
    y = np.array([[p["c"], p["h"]] for p in r["peaks"]])
    assert np.isfinite(y).all() and np.isfinite(g).all()
    values = []
    for w in weights:
        p = xy + w * delta
        hits = matched_count(p, y, [2.0, 0.2])
        values.append(
            [
                2 * hits / (len(p) + len(y)),
                peak_profile_cosine(p, y, [1.0, 0.05]),
                hits / len(y),
            ]
        )
    return values


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--external-only", action="store_true")
    args = parser.parse_args()
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    net, _ = hmbc_model()
    datasets, skipped = records()
    weights = [
        np.array([a, b])
        for a in (0, 0.15, 0.35, 0.6, 1.0)
        for b in (0, 0.15, 0.35, 0.6, 1.0)
    ]
    report = dict(
        skipped=skipped,
        atlas_sha=digest(ATLAS),
        pool_sha=digest(DIR / "hsqc_exclude.json"),
        criterion="mean val one-to-one F1 2C/0.2H",
    )
    if args.external_only:
        prior = json.loads((ROOT / "results/precision_hsqc.json").read_text())
        assert (
            prior["atlas_sha"] == report["atlas_sha"]
            and prior["pool_sha"] == report["pool_sha"]
        )
        report.update(val=prior["val"], test=prior["test"])
        weights = [weights[0], np.array(prior["val"]["selected"])]
    for split in ("external",) if args.external_only else ("val", "test", "external"):
        if not datasets[split]:
            continue
        groups, results, keys = [], [], []
        for i, r in enumerate(datasets[split]):
            value = evaluate(r, net, weights)
            groups.append(r["scaffold"])
            keys.append(r["ik14"])
            results.append(value)
            if i % 200 == 0:
                print(split, i, flush=True)
        a = np.array(results)
        if split == "val":
            idx = int(a.mean(0)[:, 0].argmax())
        else:
            idx = 1
        summary = dict(
            n=len(a), scaffolds=len(set(groups)), selected=weights[idx].tolist()
        )
        for j, metric in enumerate(("f1", "cosine", "recall")):
            summary[metric] = dict(
                web=float(a[:, 0, j].mean()),
                selected=float(a[:, idx, j].mean()),
                gain_ci95=interval(a[:, idx, j] - a[:, 0, j], groups),
            )
        print(split, summary, flush=True)
        np.savez_compressed(
            DIR / f"hsqc_{split}.npz",
            ik14=keys,
            scores=a,
            weights=weights,
            scaffolds=groups,
        )
        report[split] = summary
        (ROOT / "results/precision_hsqc.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )
        weights = [weights[0], weights[idx]]


if __name__ == "__main__":
    main()
