"""Paired comparison on a second, untouched block and two previously measured panels."""

import argparse
import gzip
import hashlib
import json
import time

import numpy as np
import torch
from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold

from online_api.hc_ensemble import HCEnsemble
from online_api.proton_sites import SiteProtons
from scripts.cache_precision_sites import GRAPH, WEAK, DATA, DIR, ROOT, digest
from scripts.choose_proton_positions import fresh
from scripts.evaluate_forward_candidates import interval
from scripts.select_precision_hc import excluded
from scripts.select_precision_sites import NAMES, previous, quality

OUT = ROOT / "results"


def panel():
    pool, counts = fresh()
    print(len(pool), counts, time.ctime(), flush=True)
    with np.load(DIR.parent / "proton_cpu/fresh.npz") as prior:
        assert [r[0] for r in pool[:1500]] == prior["ik14"].astype(str).tolist()
    assert len(pool) == 8874
    rows = pool[1500:3000]
    with gzip.open(DIR / "second.jsonl.gz", "wt") as f:
        for key, smiles, truth in rows:
            f.write(json.dumps([key, smiles, np.asarray(truth).tolist()]) + "\n")


def report(keys, smiles, truth, predictions):
    groups = [
        MurckoScaffold.MurckoScaffoldSmiles(mol=Chem.MolFromSmiles(s)) or k
        for k, s in zip(keys, smiles)
    ]
    assert len(set(keys)) == len(keys)
    results = {}
    matrix = {}
    for name, preds in predictions.items():
        assert len(preds) == len(keys) and all(
            len(p) and np.isfinite(p).all() for p in preds
        )
        matrix[name] = quality(preds, truth)
        results[name] = {
            key: float(val) for key, val in zip(NAMES, matrix[name].mean(0))
        }
    diff = matrix["sites"] - matrix["previous"]
    delta = {
        k: interval(diff[:, i] * (-1 if i in (0, 4) else 1), groups, 2000)
        for i, k in enumerate(NAMES[:-1])
    }
    return dict(
        n=len(keys),
        groups=len(set(groups)),
        target_count=float(np.mean(list(map(len, truth)))),
        anomalies_over_50ppm=sum(int(np.any(np.abs(y) > 50)) for y in truth),
        key_digest=hashlib.sha256("\n".join(keys).encode()).hexdigest(),
        scores=results,
        gain_ci95=delta,
    )


def evaluate(replay=False):
    spec = json.loads((DIR / "ensemble.json").read_text())
    assert (
        digest(GRAPH / "1H.json") == spec["graph"]
        and digest(WEAK.parent / "ensemble.json") == spec["previous"]
    )
    assert (
        digest(DATA / "train.jsonl") == spec["training"]
        and digest(DATA / "val.jsonl") == spec["validation"]
    )
    assert all(digest(DIR / c["file"]) == c["sha256"] for c in spec["components"])
    specs = json.loads((GRAPH / "1H.json").read_text())["components"]
    assert all(digest(GRAPH / c["file"]) == c["sha256"] for c in specs)
    hc = HCEnsemble(GRAPH, specs)
    old = previous()
    from scripts.fast_precision_sites import accelerate

    accelerate(old)
    new = SiteProtons(DIR, spec, old, hc)
    stats = dict(
        previous=spec["previous"],
        sha256=digest(DIR / "ensemble.json"),
        graph=spec["graph"],
        panels={},
    )
    for name in ["published_980", "additional_1000"] if replay else ["second"]:
        models = {}
        if name == "second":
            with gzip.open(DIR / "second.jsonl.gz", "rt") as f:
                keys, smiles, truth = zip(*map(json.loads, f))
            assert len(keys) == 1500 and not set(keys).intersection(
                np.load(DIR.parent / "proton_cpu/fresh.npz")["ik14"].astype(str)
            )
            for role in ("train", "val"):
                assert not set(keys).intersection(
                    np.load(DIR / (role + ".npz"))["keys"].astype(str)
                )
        else:
            path = DATA.parent / "1H-source-v4" / (name + ".jsonl.gz")
            prior = json.loads((OUT / "nmrgym_proton_source_refit.json").read_text())[
                "test"
            ][name]
            assert digest(path) == prior["replay_sha256"]
            used = excluded()
            with gzip.open(path, "rt") as f:
                data = [r for r in map(json.loads, f) if r["connectivity"] not in used]
            keys, smiles, truth = zip(
                *[(r["connectivity"], r["smiles"], r["reference"]) for r in data]
            )
            if name == "published_980":
                for model in ("nmrnet", "nmrnetpp"):
                    models[model] = [r[model] for r in data]
        models.update(previous=[], sites=[])
        records = []
        for i, (k, s) in enumerate(zip(keys, smiles)):
            assert Chem.MolToInchiKey(Chem.MolFromSmiles(s)).split("-")[0] == k
            for label, predictor in (("previous", old), ("sites", new)):
                models[label].append(predictor.predict(s))
            records.append(
                dict(
                    key=k,
                    smiles=s,
                    previous=models["previous"][-1],
                    sites=models["sites"][-1],
                )
            )
            if i % 250 == 0:
                print(name, i, time.ctime(), flush=True)
        with gzip.open(DIR / (name + "-predictions.jsonl.gz"), "wt") as f:
            for row in records:
                f.write(json.dumps(row) + "\n")
        result = report(keys, smiles, truth, models)
        print(name, result, flush=True)
        stats["panels"][name] = result
    path = OUT / (
        "precision_sites_replay.json" if replay else "precision_sites_fresh.json"
    )
    path.write_text(json.dumps(stats, indent=2) + "\n")


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    p = argparse.ArgumentParser()
    p.add_argument("--prepare", action="store_true")
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.prepare:
        panel()
    else:
        evaluate(args.replay)
