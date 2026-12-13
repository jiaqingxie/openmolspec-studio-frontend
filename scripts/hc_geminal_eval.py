"""Select a split correction on HSQC validation and report untouched test and external outcomes."""

import json
import numpy as np
from rdkit import Chem, RDLogger
from online_api.hc_geminal import describe
from scripts.hc_crosspeaks import load, measure, DEST, WORK, SOLVENT_CLASS
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import digest

OUT = WORK / "geminal"


def predict(rows):
    from online_api.hc_geminal import tree_predict

    files = json.loads((OUT / "metrics.json").read_text())["models"]
    locs = []
    x = []
    for j, r in enumerate(rows):
        ids = np.array(r["ids"])
        mol = Chem.MolFromSmiles(r["smiles"])
        for i in set(r["ids"]):
            match = np.where(ids == i)[0]
            if len(match) != 2:
                continue
            xy = np.array([r["peaks"][int(k)]["ppm"] for k in match])
            c, h = xy.mean(0)
            diff = xy[1, 1] - xy[0, 1]
            locs.append((j, match, diff))
            x.append(describe(mol, i, SOLVENT_CLASS[r["solvent"]], c, h, abs(diff)))
    models = {}
    for obj, meta in files.items():
        path = OUT / (obj + ".json")
        assert digest(path) == meta["sha256"]
        val = tree_predict(json.loads(path.read_text()), x)
        models[obj] = val if obj != "binary" else 1 / (1 + np.exp(-val))
    return locs, models


def evaluate(split, settings):
    rows = load(split)
    locs, est = predict(rows)
    arr = []
    for mode, w in settings:
        pred = [np.array(r["precision"]) for r in rows]
        for k, (j, idx, d) in enumerate(locs):
            if mode == "fixed":
                gap = abs(d) * w
            elif mode == "conditional":
                gap = est["regression"][k] * est["binary"][k] * w
            else:
                gap = est[mode][k] * w
            val = abs(d) if mode == "fixed" and w == 1 else max(0.03, min(gap, 1.5))
            p = pred[j]
            p[idx, 1] = p[idx, 1].mean() + np.array([-0.5, 0.5]) * np.sign(d) * val
        arr.append([measure(x, np.array(r["target"])) for x, r in zip(pred, rows)])
    a = np.array(arr)
    groups = [r["group"] for r in rows]
    pos = int(a.mean(1)[:, 0].argmax()) if split == "val" else len(settings) - 1
    stat = dict(
        n=len(rows),
        pairs=len(locs),
        groups=len(set(groups)),
        selected=settings[pos],
        settings=settings,
        grid=a.mean(1).tolist(),
        scores={},
    )
    for i, name in enumerate(["F1", "cosine", "recall"]):
        delta = a[pos, :, i] - a[0, :, i]
        stat["scores"][name] = dict(
            old=float(a[0, :, i].mean()),
            candidate=float(a[pos, :, i].mean()),
            interval=interval(delta, groups),
            wins=int((delta > 1e-7).sum()),
            losses=int((delta < -1e-7).sum()),
        )
    print(split, settings[pos], stat["scores"], flush=True)
    return stat


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    variants = [("fixed", v) for v in [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0]]
    variants.extend(
        (mode, v)
        for mode in ("regression", "regression_l1", "conditional")
        for v in [0.5, 0.75, 1.0, 1.25, 1.5]
    )
    report = {"val": evaluate("val", variants)}
    for split in ("test", "external"):
        report[split] = evaluate(split, [variants[0], report["val"]["selected"]])
    (OUT / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
