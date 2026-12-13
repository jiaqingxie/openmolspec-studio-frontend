"""Paired replay on published splits. Keep additional confirmation labels sealed."""

import argparse
import json

import numpy as np

from online_api.dense_ensemble import Ensemble
from online_api.forward_features import features
from online_api.ir_peaks import GRID, get_peaks
from scripts.choose_ir import f1
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import DATA, OUT, ROOT, digest, records
from scripts.precision_data import WORK


def report(group, errors, subset=None):
    idx = slice(None) if subset is None else subset
    s = group[idx]
    res = dict(n=len(s), scaffolds=len(set(s)))
    for name, values in errors.items():
        res[name] = dict(
            mean=float(values[idx].mean()),
            median=float(np.median(values[idx])),
            p90=float(np.quantile(values[idx], 0.9)),
        )
        if name != "selected":
            gain = (values - errors["selected"])[idx]
            res[name]["error_reduction"] = float(gain.mean())
            res[name]["ci95"] = interval(gain, s)
    return res


def augmented(model, x, rows):
    if not model.config.get("method_features"):
        return x
    from online_api.hplc_features import method_features

    tags, method = zip(*[method_features(row) for row in rows])
    return np.column_stack([x, method, tags])


def regression(task, model):
    from scripts.fit_forward_candidates import load

    data, x = load(task)
    prev = np.load(OUT / f"{task}_paired.npz")
    result = {}
    for split in ["test", "extra"]:
        mask = data["split"] == split
        if not mask.any():
            continue
        subset = prev["split"] == split
        assert np.array_equal(prev["ik14"][subset], data["ik14"][mask])
        baseline = prev["candidate"][subset]
        matrix = x[mask].toarray()
        if task == "rt":
            query = [r for r, _ in records(task) if r["split"] == split]
            assert np.array_equal([r["ik14"] for r in query], data["ik14"][mask])
            matrix = augmented(model, matrix, query)
        selected = model.predict(matrix, baseline)
        y, group = data["y"][mask], data["scaffold"][mask]
        errors = {
            k: np.abs(y - v).mean(1)
            for k, v in [
                ("web", data["current"][mask]),
                ("previous", baseline),
                ("selected", selected),
            ]
        }
        result[split] = report(group, errors)
        if task == "uv":
            result[split]["within_15nm"] = {
                k: float((err <= 15).mean()) for k, err in errors.items()
            }
        if task == "j":
            result[split]["quantile_mae"] = np.abs(y - selected).mean(0).tolist()
        print(
            task,
            split,
            len(group),
            *[round(float(v.mean()), 5) for v in errors.values()],
            flush=True,
        )
    return result


def hplc(model):
    rows = list(
        map(json.loads, (OUT / "rt_independent.jsonl").read_text().splitlines())
    )
    data = np.load(OUT / "rt_independent_paired.npz")
    assert np.array_equal(data["scaffold"], [r["scaffold"] for r in rows])
    assert np.allclose(data["y"].reshape(-1), [r["rt_min"] for r in rows])
    x = np.stack([np.concatenate(features("rt", r)) for r in rows])
    selected = model.predict(augmented(model, x, rows), data["candidate"])
    conditions = np.array(
        [2 * bool(r["column"]) + bool(r["mobile_phase"]) for r in rows]
    )
    pred = dict(
        web=data["current"],
        clean=data["clean"],
        previous=data["candidate"],
        selected=selected,
    )
    errors = {k: np.abs(data["y"].reshape(-1) - v.reshape(-1)) for k, v in pred.items()}
    group = np.array([r["scaffold"] for r in rows])
    stats = report(group, errors)
    stats["by_condition"] = {
        k: report(group, errors, conditions == i)
        for i, k in enumerate(["unknown", "phase", "column", "both"])
    }
    print(
        "independent",
        len(group),
        *[round(float(v.mean()), 5) for v in errors.values()],
        flush=True,
    )
    return stats


def infrared(model):
    from online_api import v7_tasks as web

    web.torch.set_num_threads(1)
    rows = [
        r
        for r in map(json.loads, (DATA / "wj_exp_ir.jsonl").read_text().splitlines())
        if r["split"] == "test"
    ]
    groups = np.array([r["scaffold"] for r in rows])
    new, old = [], []
    for i in range(0, len(rows), 256):
        part = rows[i : i + 256]
        scores = model.raw(np.stack([np.concatenate(features("j", r)) for r in part]))
        new.extend(
            [
                np.sort(GRID[get_peaks(s, **model.config["peak_params"])]).tolist()
                for s in scores
            ]
        )
        old.extend([sorted(web._task_exp_ir_forward(r)["peaks_cm1"]) for r in part])
        if i % 1024 == 0:
            print("IR", i, flush=True)
    results = {}
    for tol in [10, 20, 30]:
        a, b = [
            np.asarray(
                [f1(sorted(row["peaks_cm1"]), p, tol) for row, p in zip(rows, peaks)]
            )
            for peaks in (old, new)
        ]
        results[str(tol)] = dict(
            n=len(rows),
            web=float(a.mean()),
            selected=float(b.mean()),
            gain=float((b - a).mean()),
            ci95=interval(b - a, groups),
        )
    print("IR", results, flush=True)
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("tasks", nargs="+")
    p.add_argument("--stage", default="stage1")
    args = p.parse_args()
    for k in args.tasks:
        task = "rt" if k == "replication" else k
        folder = WORK / args.stage / task
        model = Ensemble(folder)
        assert all(
            digest(folder / c["file"]) == c["sha256"]
            for c in model.config["components"]
        )
        if k == "replication":
            summary = hplc(model)
        elif k == "ir":
            summary = infrared(model)
        else:
            summary = regression(k, model)
        summary.update(
            config=model.config, model_sha256=digest(folder / "ensemble.json")
        )
        (ROOT / f"results/precision_{args.stage}_{k}.json").write_text(
            json.dumps(summary, indent=2) + "\n"
        )
