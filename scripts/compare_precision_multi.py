"""Common-support prediction audit for the TU Wien recent panel and assigned nmrshiftdb2."""

import json
import sys
import numpy as np
from rdkit import RDLogger
import torch
from scipy.optimize import linear_sum_assignment
from scripts.data_precision_multi import WORK, digest
from scripts.evaluate_forward_candidates import interval
from scripts.select_precision_multi import candidates, mix
from scripts.infer_precision_reference import load, predict_rows


def decision(nuc):
    label = "cpu" if nuc == "11B" else "tree"
    folder = WORK / nuc
    path = folder / ("chosen_" + label + ".json")
    cfg = json.loads(path.read_text())
    assert cfg["tree_sha"] == digest(folder / "trees.json")
    return label, cfg, digest(path)


def scores(losses, groups, reference):
    x = np.array(losses[reference])
    return {
        k: dict(
            mean=float(np.mean(v)),
            median=float(np.median(v)),
            p90=float(np.quantile(v, 0.90)),
            over_two=float(np.mean(np.array(v) > 2)),
            gain_ci=interval(np.array(v) - x, groups, repetitions=4000),
        )
        for k, v in losses.items()
    }


def matched(v, bounds):
    values = np.asarray(v)[:, None]
    lo, hi = np.array(bounds).T
    cost = np.maximum(0, np.maximum(lo - values, values - hi))
    a, b = linear_sum_assignment(cost)
    return float(cost[a, b].mean())


def recent(nuc):
    folder = WORK / nuc
    source = json.loads((folder / "recent.json").read_text())
    assert digest(folder / "recent.jsonl") == source["sha256"]
    inputs = list(map(json.loads, (folder / "recent.jsonl").read_text().splitlines()))
    label, config, sha = decision(nuc)
    path = WORK.parent / "solution" / nuc / "ensemble.json"
    spec = json.loads(path.read_text())
    with np.load(folder / "recent_base.npz") as d:
        assert d["rows"] == source["sha256"] and d["neural"] == digest(path)
        web = d["web"]
        frozen = d["prior"].mean(0)
    multi = np.array([len(r["graph"][3]) > 1 for r in inputs])
    count = np.array([len(r["graph"][3]) for r in inputs])
    offsets = np.r_[0, np.cumsum(count)]
    rows = [r["graph"] for r in inputs if len(r["graph"][3]) > 1]
    pred = candidates(nuc, rows, config["src"])
    mask = np.repeat(multi, count)
    np.testing.assert_allclose(pred["web"], web[mask], atol=1e-3)
    single = web + spec["weight"] * (frozen - web)
    previous = np.where(mask, web, single)
    current = previous.copy()
    current[mask] = mix(pred, config["weight"])
    models = dict(web=web, previous=previous, local=current)
    for k in source["models"]:
        models[k] = np.concatenate([r["refs"][k] for r in inputs])
    groups = np.array([r["graph"][2] for r in inputs])
    ok = np.array([len(r["windows"]) == n for r, n in zip(inputs, count)])
    result = dict(source=source, decision=sha, panels={})
    losses = {}
    for k, x in models.items():
        losses[k] = np.array(
            [
                matched(x[offsets[i] : offsets[i + 1]], r["windows"])
                for i, r in enumerate(inputs)
            ]
        )
    for name, m in [
        ("all", count > 0),
        ("single", ~multi),
        ("multi", multi),
        ("multi_exact", multi & ok),
    ]:
        score = scores({k: v[m] for k, v in losses.items()}, groups[m], "local")
        result["panels"][name] = dict(
            n=int(sum(m)), sources=len(set(groups[m])), scores=score
        )
        print(
            nuc,
            name,
            sum(m),
            {k: round(v["mean"], 3) for k, v in score.items()},
            flush=True,
        )
    np.savez_compressed(folder / "recent_scores.npz", **models)
    (folder / "comparison.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n"
    )


def external():
    nuc = "19F"
    folder = WORK / nuc
    label, cfg, sha = decision(nuc)
    meta = json.loads((folder / "external.json").read_text())
    assert digest(folder / "external.jsonl") == meta["sha256"]
    rows = list(map(json.loads, (folder / "external.jsonl").read_text().splitlines()))
    pred = candidates(nuc, rows, cfg["src"])
    pred["local"] = mix(pred, cfg["weight"])
    ref = load(nuc)
    pred["Simply2D"] = predict_rows(ref, [dict(graph=r, solvent=None) for r in rows])
    keys, inv = np.unique([r[0] for r in rows], return_inverse=True)
    counts = np.array([len(r[3]) for r in rows])
    lens = np.cumsum(counts)[:-1]
    atom_count = [[len(g) for g in r[3]] for r in rows]
    sc = {r[0]: r[2] for r in rows}
    stats = {}
    for which in ["matched", "assigned_env", "assigned_atom"]:
        values = {}
        for k, p in pred.items():
            loss = []
            for x, r, w in zip(np.split(p, lens), rows, atom_count):
                y = r[5]
                if which == "matched":
                    e = abs(np.sort(x) - np.sort(y))
                else:
                    e = abs(x - y)
                loss.append(
                    np.average(e, weights=w if which == "assigned_atom" else None)
                )
            values[k] = np.bincount(inv, weights=loss) / np.bincount(inv)
        stats[which] = scores(values, [sc[k] for k in keys], "local")
        print(
            "external",
            which,
            len(keys),
            {k: round(v["mean"], 3) for k, v in stats[which].items()},
            flush=True,
        )
    np.savez_compressed(folder / "external_scores.npz", **pred)
    (folder / "external_scores.json").write_text(
        json.dumps(
            dict(source=meta, decision=sha, metrics=stats), indent=2, allow_nan=False
        )
        + "\n"
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    for n in sys.argv[1:]:
        if n == "external":
            external()
        else:
            recent(n)
