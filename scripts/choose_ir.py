"""Compare the IR peak lists a user receives. One-to-one matching within tolerance."""

from __future__ import annotations

import argparse
import json
from itertools import product

import numpy as np

from online_api.ir_peaks import GRID, get_peaks
from scripts.forward_benchmark_data import digest
from scripts.precision_data import WORK, rows


def f1(target, peaks, tol):
    left = right = count = 0
    while left < len(target) and right < len(peaks):
        delta = target[left] - peaks[right]
        if abs(delta) <= tol:
            count += 1
            left += 1
            right += 1
        elif delta < 0:
            left += 1
        else:
            right += 1
    return 2 * count / (len(target) + len(peaks))


def select(stage, source):
    folder = WORK / stage / "ir"
    config = json.loads((folder / "training.json").read_text())
    data = np.load(folder / "val.npz")
    scores, ids, domains = data["preds"].mean(0), data["ik14"], data["domain"]
    index = np.concatenate(
        [np.where(domains == d)[0][:1500] for d in np.unique(domains)]
    )
    truth = {
        r["ik14"]: sorted(r["peaks_cm1"])
        for _, r, d in rows("ir", WORK / source, {"val"})
    }
    refs = [truth[k] for k in ids[index]]
    best = (-1.0, None)
    for height, distance in product(
        [0.05, 0.08, 0.12, 0.16, 0.20, 0.24, 0.30, 0.36], [3, 5, 7, 9]
    ):
        peaks = [
            np.sort(GRID[get_peaks(s, height, distance)]).tolist()
            for s in scores[index]
        ]
        values = np.asarray([f1(a, b, 20) for a, b in zip(refs, peaks)])
        metric = [float(values[domains[index] == d].mean()) for d in np.unique(domains)]
        if np.mean(metric) > best[0]:
            best = (float(np.mean(metric)), dict(height=height, distance=distance))
            validation = metric
    config.update(
        weight=1.0, peak_params=best[1], validation=dict(f1_20=validation, n=len(index))
    )
    output = folder / "ensemble.json"
    output.write_text(json.dumps(config, indent=2) + "\n")
    print("ir", best, validation, digest(output))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--stage", default="stage1")
    p.add_argument("--source", default="stage1.jsonl")
    args = p.parse_args()
    select(args.stage, args.source)
