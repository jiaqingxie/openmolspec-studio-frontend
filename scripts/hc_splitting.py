"""Test scaling the geminal 1H separation, with shifts held constant. Choose on validation alone."""

import json
import numpy as np
from scripts.hc_crosspeaks import measure, load, DEST
from scripts.evaluate_forward_candidates import interval


def scale(x, ids, w):
    xy = np.asarray(x)
    idx = np.array(ids)
    centers = {k: xy[idx == k].mean(0) for k in set(ids)}
    d = xy - np.array([centers[k] for k in ids])
    return xy + d * np.array([0, w - 1])


def evaluate(split, weights):
    rows = load(split)
    a = np.array(
        [
            [
                measure(scale(r["precision"], r["ids"], w), np.asarray(r["target"]))
                for w in weights
            ]
            for r in rows
        ]
    )
    groups = [r["group"] for r in rows]
    paired = [len(r["ids"]) > len(set(r["ids"])) for r in rows]
    pick = int(a.mean(0)[:, 0].argmax()) if split == "val" else 1
    details = dict(
        n=len(a),
        paired=int(sum(paired)),
        groups=len(set(groups)),
        selected=weights[pick],
        grid=weights,
        f1=a.mean(0)[:, 0].tolist(),
        cosine=a.mean(0)[:, 1].tolist(),
        summary={},
    )
    for j, metric in enumerate(("F1", "cosine", "recall")):
        delta = a[:, pick, j] - a[:, 0, j]
        details["summary"][metric] = dict(
            previous=float(a[:, 0, j].mean()),
            selected=float(a[:, pick, j].mean()),
            gain=float(delta.mean()),
            interval=interval(delta, groups),
        )
    print(
        split,
        details["selected"],
        details["paired"],
        details["summary"]["F1"],
        details["summary"]["cosine"],
        flush=True,
    )
    return details


if __name__ == "__main__":
    data = {}
    data["val"] = evaluate(
        "val", [1.0, 0.25, 0.50, 0.75, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0]
    )
    for split in ("test", "external"):
        data[split] = evaluate(split, [1.0, data["val"]["selected"]])
    (DEST / "splitting.json").write_text(json.dumps(data, indent=2) + "\n")
