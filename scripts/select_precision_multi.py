"""Choose a linear ensemble using validation-only, per-molecule unassigned shift MAE."""

from __future__ import annotations
import argparse
import json
import numpy as np
import lightgbm as lgb
import torch
from rdkit import RDLogger
from scripts.data_precision_multi import WORK, read, digest, base
from scripts.cache_precision_multi import neural, cache, original
from scripts.model_precision_multi import metrics
from scripts.trees_precision_multi import pack, prior_ppm
from scripts.evaluate_forward_candidates import interval


def candidates(nuc, rows, src, cached=None):
    folder = WORK / nuc
    old = WORK.parent / "solution" / nuc
    pconf = json.loads((old / "ensemble.json").read_text())
    assert pconf["baseline"] == digest(base(nuc) / "model.json")
    if cached is None:
        p = np.vstack((original(nuc, rows), neural(old, pconf, rows)))
    else:
        with np.load(cached) as d:
            assert (
                d["neural"] == digest(old / "ensemble.json")
                and d["base"] == pconf["baseline"]
            )
            assert d["rows"] == digest(folder / (cached.name.split("_")[0] + ".jsonl"))
            p = np.vstack((d["web"], d["prior"]))
    out = dict(web=p[0], prior=p[1:].mean(0))
    m = json.loads((folder / "trees.json").read_text())
    assert m["source"] == digest(folder / "data.json")
    assert m["pretrained"] == digest(old / "ensemble.json")
    feats = pack(nuc, rows, p)
    trees = []
    for part in m["components"]:
        f = folder / part["file"]
        assert part["sha256"] == digest(f)
        tree = lgb.Booster(model_file=str(f))
        trees.append(prior_ppm(p) + tree.predict(feats, num_threads=1))
    out["trees"] = np.mean(trees, axis=0)
    if src:
        path = folder if src == "gpu" else folder / "cpu"
        spec = json.loads((path / "trained.json").read_text())
        assert spec["data"] == m["source"] and spec["pretrained"] == m["pretrained"]
        out["tuned"] = neural(path, spec, rows).mean(axis=0)
    return out


def weights(n, total):
    if n == 1:
        yield [total]
    else:
        for i in range(total + 1):
            for rest in weights(n - 1, total - i):
                yield [i, *rest]


def mix(predictions, mix):
    return sum(predictions[k] * v for k, v in mix.items())


def choose(nuc, src=None):
    folder = WORK / nuc
    rows = read(nuc, "val")
    preds = candidates(nuc, rows, src, folder / "val_base.npz")

    def error(x):
        return float(metrics(rows, x)[1].mean())

    scores = {k: error(p) for k, p in preds.items()}
    grid = []
    for ws in weights(len(preds), 10):
        w = {k: t / 10 for k, t in zip(preds, ws) if t}
        grid.append((error(mix(preds, w)), w))
    grid.sort(key=lambda item: item[0])
    score, w = grid[0]
    model_path = folder if src == "gpu" else folder / "cpu"
    spec = dict(
        nucleus=nuc,
        src=src,
        weight=w,
        tree_sha=digest(folder / "trees.json"),
        trained_sha=digest(model_path / "trained.json") if src else None,
        validation=scores,
        selected=score,
        candidates=len(grid),
    )
    dest = folder / ("chosen_" + (src or "tree") + ".json")
    dest.write_text(json.dumps(spec, indent=2) + "\n")
    print(nuc, spec, flush=True)


def summary(rows, pred, selected):
    keys, a = metrics(rows, pred["web"])
    scaffold = {r[0]: r[2] for r in rows}
    sc = [scaffold[k] for k in keys]
    b = metrics(rows, selected)[1]

    def stats(v):
        return dict(
            mean=float(v.mean()),
            median=float(np.median(v)),
            p90=float(np.quantile(v, 0.9)),
        )

    res = dict(
        n=len(keys),
        scaffolds=len(set(sc)),
        spectra=len(rows),
        sites=sum(len(r[3]) for r in rows),
        web=stats(a),
        selected=stats(b),
        gain=float((a - b).mean()),
        improved=int(sum(a - b > 1e-6)),
        worse=int(sum(b - a > 1e-6)),
        ci95=interval(a - b, keys),
        scaffold_ci95=interval(a - b, sc),
        comparators={},
    )
    for k, p in pred.items():
        values = metrics(rows, p)[1]
        res["comparators"][k] = dict(
            mean=float(values.mean()), gain_ci=interval(values - b, keys)
        )
    return res


def subgroup(rows, pred, selected, mask):
    which = np.repeat(mask, [len(r[3]) for r in rows])
    return summary(
        [r for i, r in enumerate(rows) if mask[i]],
        {k: x[which] for k, x in pred.items()},
        selected[which],
    )


def evaluate(nuc, src):
    folder = WORK / nuc
    path = folder / ("chosen_" + (src or "tree") + ".json")
    cfg = json.loads(path.read_text())
    assert cfg["src"] == src and cfg["tree_sha"] == digest(folder / "trees.json")
    if src:
        assert cfg["trained_sha"] == digest(
            (folder if src == "gpu" else folder / "cpu") / "trained.json"
        )
    records = json.loads((folder / "data.json").read_text())
    report = dict(config=cfg, decision=digest(path), data=records, groups={})
    rows = read(nuc, "test")
    modelpath = folder / "test_base.npz"
    if not modelpath.exists():
        cache(nuc, "test")
    pred = candidates(nuc, rows, src, modelpath)
    chosen = mix(pred, cfg["weight"])
    report["groups"]["test"] = summary(rows, pred, chosen)
    np.savez_compressed(
        folder / ("pred_" + (src or "tree") + ".npz"), **pred, selected=chosen
    )
    sc = {r[2] for r in read(nuc, "train")}
    masks = {
        "new_multi_scaffold": [r[2] not in sc for r in rows],
        "two": [len(r[3]) == 2 for r in rows],
        "more": [len(r[3]) > 2 for r in rows],
    }
    masks.update({s: [r[6] == s for r in rows] for s in ["NMRexp", "WanJuan"]})
    for k, mask in masks.items():
        if sum(mask):
            report["groups"][k] = subgroup(rows, pred, chosen, mask)
    print(nuc, "test", report["groups"]["test"], flush=True)
    (folder / ("result_" + (src or "tree") + ".json")).write_text(
        json.dumps(report, indent=2) + "\n"
    )


if __name__ == "__main__":
    torch.set_num_threads(1)
    RDLogger.DisableLog("rdApp.*")
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", choices=["cpu", "gpu"])
    parser.add_argument("--test", action="store_true")
    parser.add_argument("nuclei", nargs="+")
    args = parser.parse_args()
    for name in args.nuclei:
        (evaluate if args.test else choose)(name, args.src)
