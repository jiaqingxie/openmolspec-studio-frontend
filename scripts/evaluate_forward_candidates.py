"""Paired evaluation. Resample whole scaffolds, retaining all rows per scaffold."""
from __future__ import annotations

import json

import numpy as np

from scripts.forward_benchmark_data import OUT, ROOT, TASKS, digest


def interval(delta, groups, repetitions=5000):
    _, inv = np.unique(groups, return_inverse=True)
    counts = np.bincount(inv)
    sums = np.bincount(inv, weights=delta)
    rng = np.random.default_rng(81109)
    estimates = []
    for i in range(0, repetitions, 100):
        idx = rng.integers(len(counts), size=(min(100, repetitions-i), len(counts)))
        estimates.extend(sums[idx].sum(1) / counts[idx].sum(1))
    return np.quantile(estimates, [.025, .975]).tolist()


def summarize(task, data, idx, pred):
    from scipy.stats import spearmanr

    y = data["y"][idx]
    group = data["scaffold"][idx]
    summary = dict(n=len(y), scaffolds=len(set(group)))
    errors = {}
    for name, p in [("web", data["current"][idx]), ("no_defaults", data["clean"][idx]),
                    ("candidate", pred[idx])]:
        if name == "no_defaults" and task != "rt":
            continue
        if p.shape != y.shape or not np.isfinite(p).all():
            raise ValueError("Invalid prediction")
        errors[name] = e = np.abs(y-p).mean(axis=1)
        metrics = dict(mae=float(e.mean()), median=float(np.median(e)), p90=float(np.quantile(e, .9)),
                       rmse=float(np.sqrt(np.mean((p-y)**2))))
        if task == "rt":
            metrics["spearman"] = float(spearmanr(y[:, 0], p[:, 0]).statistic)
        if task == "uv":
            metrics["within_15nm"] = float((e <= 15).mean())
        if task == "j":
            metrics["per_quantile_mae"] = np.abs(y-p).mean(0).tolist()
        summary[name] = metrics
    for name in errors.keys() - {"candidate"}:
        gain = errors[name] - errors["candidate"]
        summary["gain_vs_"+name] = dict(mean=float(gain.mean()),
            percent=float(100*gain.mean()/errors[name].mean()), ci95=interval(gain, group),
            improved_fraction=float((gain>0).mean()))
    return summary


def evaluate(task):
    from online_api.forward_ensemble import Candidate
    from scripts.fit_forward_candidates import load

    candidate = Candidate(OUT / task)
    data, x = load(task)
    if str(data["data_sha256"]) != candidate.config["data_sha256"]:
        raise ValueError("Data changed since fit")
    pred = np.full_like(data["current"], np.nan)
    idx = data["split"] != "train"
    pred[idx] = candidate.batch(x[idx], data["clean"][idx])
    result = {"selection": candidate.config, "manifest_sha256": digest(OUT / task / "model.json"),
              "file_prefix": TASKS[task][1], "n_train": int((~idx).sum())}
    np.savez_compressed(OUT / f"{task}_paired.npz", ik14=data["ik14"][idx], split=data["split"][idx],
                        y=data["y"][idx], current=data["current"][idx], clean=data["clean"][idx],
                        candidate=pred[idx], scaffold=data["scaffold"][idx])
    for part in ["val", "test", "extra"]:
        mask = data["split"] == part
        if not mask.any():
            continue
        stats = summarize(task, data, mask, pred)
        if part == "val" and abs(stats["candidate"]["mae"]-candidate.config["validation"]["candidate"]) > 1e-7:
            raise ValueError("Replayed model differs from selection")
        if task == "rt":
            stats["by_missing_fields"] = {
                str(k): summarize(task, data, mask & (data["missing"] == k), pred)
                for k in range(3) if (mask & (data["missing"] == k)).any()
            }
        if task == "uv":
            stats["by_solvent_supplied"] = {
                str(k): summarize(task, data, mask & (data["solvent"] == k), pred)
                for k in (True, False) if (mask & (data["solvent"] == k)).any()
            }
        result[part] = stats
        print(task, part, stats["n"], stats["web"]["mae"], stats["candidate"]["mae"],
              stats["gain_vs_web"], flush=True)
    return result


if __name__ == "__main__":
    results = {task: evaluate(task) for task in TASKS}
    path = ROOT / "results/forward_candidates_20261213.json"
    path.write_text(json.dumps(results, allow_nan=False, indent=2, sort_keys=True) + "\n")
