"""Compare frozen predictions on independent, never-fitted WanJuan scaffolds."""

from __future__ import annotations

import argparse
import json
from collections import Counter

import numpy as np

from online_api import v7_tasks as web
from online_api.dense_ensemble import Ensemble
from online_api.forward_ensemble import Candidate
from online_api.forward_features import features
from online_api.ir_peaks import GRID, get_peaks
from scripts.choose_ir import f1
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import OUT, ROOT, digest, target, web_prediction
from scripts.precision_data import WORK, rows
from scripts.score_precision import augmented


def compare(values, group, mask, sign=1):
    use = {k: v[mask] for k, v in values.items()}
    out = {"n": int(mask.sum()), "n_scaffolds": len(set(group[mask]))}
    for key, v in use.items():
        rec = dict(mean=float(v.mean()))
        if key != "stage2":
            diff = sign * (v - use["stage2"])
            rec.update(
                gain=float(diff.mean()),
                ci95=interval(diff, group[mask], repetitions=3000),
            )
        out[key] = rec
    return out


def run(task, limit):
    data = [r for _, r, d in rows(task, WORK / "additional.jsonl", {"confirm"}) if d]
    pool = len(data)
    if limit and pool > limit:
        data = [
            data[i]
            for i in np.sort(
                np.random.default_rng(88101).choice(pool, limit, replace=False)
            )
        ]
    group = np.asarray([r["scaffold"] for r in data])
    ids = [r["ik14"] for r in data]
    assert len(set(ids)) == len(ids)
    config = {}
    models = {}
    for stage in ["stage1", "stage2"]:
        folder = WORK / stage / task
        model = Ensemble(folder)
        assert all(
            digest(folder / s["file"]) == s["sha256"]
            for s in model.config["components"]
        )
        assert not set(ids) & set(np.load(folder.parent / (task + "_ids.npz"))["ik14"])
        models[stage] = model
        config[stage] = digest(folder / "ensemble.json")
    print(task, pool, len(data), Counter(r["split"] for r in data), flush=True)
    candidate = Candidate(OUT / task) if task != "ir" else None
    scores = []
    for i in range(0, len(data), 384):
        records = data[i : i + 384]
        x = np.stack(
            [
                np.concatenate(features("j" if task == "ir" else task, r))
                for r in records
            ]
        )

        def errors(pred):
            if task == "ir":
                return np.asarray(
                    [
                        f1(sorted(r["peaks_cm1"]), sorted(p), 20)
                        for p, r in zip(pred, records)
                    ]
                )
            y = np.stack([target(task, r) for r in records])
            return np.abs(pred - y).mean(1)

        if task == "ir":
            result = {
                "web": errors(
                    [web._task_exp_ir_forward(r)["peaks_cm1"] for r in records]
                )
            }
            for name, model in models.items():
                scores_ir = model.raw(x)
                result[name] = errors(
                    [
                        GRID[get_peaks(s, **model.config["peak_params"])]
                        for s in scores_ir
                    ]
                )
        else:
            web_p, clean = map(
                np.asarray, zip(*(web_prediction(task, r) for r in records))
            )
            previous = candidate.batch(x, clean)
            result = dict(web=errors(web_p), previous=errors(previous))
            if task == "rt":
                result["clean"] = errors(clean)
            for name, model in models.items():
                result[name] = errors(
                    model.predict(augmented(model, x, records), previous)
                )
        scores.append(result)
        if i % 1920 == 0:
            print(task, i, flush=True)
    values = {k: np.concatenate([s[k] for s in scores]) for k in scores[0]}
    summary = dict(
        pool=pool,
        model_sha256=config,
        overall=compare(
            values, group, np.ones(len(data), bool), -1 if task == "ir" else 1
        ),
    )
    if task == "rt":
        flags = np.array(
            [2 * bool(r["column"]) + bool(r["mobile_phase"]) for r in data]
        )
        summary.update(
            by_condition={
                k: compare(values, group, flags == i)
                for i, k in enumerate(["unknown", "phase", "column", "both"])
            }
        )
    print(task, summary["overall"], flush=True)
    np.savez_compressed(
        WORK / f"confirm_{task}.npz", ik14=ids, scaffold=group, **values
    )
    (ROOT / f"results/precision_confirm_{task}.json").write_text(
        json.dumps(summary, indent=2) + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tasks", nargs="+")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    web.torch.set_num_threads(1)
    for task in args.tasks:
        run(task, args.limit)
