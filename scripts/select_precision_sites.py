"""Select the new proton decoder by count-penalized error on validation only."""

import json
import time
from functools import lru_cache
import numpy as np
from scipy.optimize import linear_sum_assignment
from online_api.proton_ensemble import ProtonEnsemble
from online_api.proton_sites import (
    prior_spectrum,
    read_models,
    signals,
    spectrum,
    split_rows,
)
from openmolspec.nmrgym_proton import resample
from openmolspec_bench.peak_evaluation import matching_errors
from openmolspec_bench.nmr_cosine import peak_profile_cosine
from scripts.cache_precision_sites import DIR, DATA, WEAK, digest, ROOT
from scripts.fit_precision_sites import load


def previous():
    folder = WEAK.parent
    spec = json.loads((folder / "ensemble.json").read_text())
    assert digest(WEAK / "model.json") == spec["base"]
    assert all(digest(folder / c["file"]) == c["sha256"] for c in spec["components"])
    return ProtonEnsemble(folder, WEAK, spec)


def validation():
    z = np.load(DIR / "val.npz")
    keys = np.load(DATA / "val-keys.npy").astype(str)
    n = z["n"]
    idx = {k: i for i, k in enumerate(keys)}
    order = [idx[k] for k in z["keys"].astype(str)]
    x = np.load(DATA / "val-x.npy")[order]
    assert np.array_equal(n, np.load(DATA / "val-counts.npy")[order, 0])
    return x, n, split_rows(z["y"], z["m"])


def analogs():
    model = previous()
    x, n, _ = validation()
    curve, prior = prior_spectrum(model, x, n)
    lib = model.base.library
    start = time.time()
    neighbors = []
    for i, row in enumerate(x):
        neighbors.append(lib.nearest(row[:512]))
        if (i + 1) % 500 == 0:
            print(
                "training neighbors", i + 1, round(time.time() - start, 2), flush=True
            )
    index, similarity = zip(*neighbors)
    np.savez(
        DIR / "neighbors.npz",
        index=index,
        similarity=similarity,
        curve=curve,
        prior=prior,
        source=digest(WEAK.parent / "ensemble.json"),
    )


def quality(peaks, truth):
    set_similarity = []
    cosine = []
    vector = []
    for u, v in zip(peaks, truth):
        distance = np.abs(np.subtract.outer(u, v))
        i, j = linear_sum_assignment(distance)
        set_similarity.append(np.exp(-distance[i, j].mean()))
        cosine.append(peak_profile_cosine(u, v, 0.05))

        def overlap(a, b):
            return np.exp(-np.square(np.subtract.outer(a, b) / 0.6)).sum()

        vector.append(overlap(u, v) / np.sqrt(overlap(u, u) * overlap(v, v)))
    return np.column_stack(
        (
            matching_errors(peaks, truth, 1.0),
            set_similarity,
            vector,
            cosine,
            [abs(len(u) - len(v)) for u, v in zip(peaks, truth)],
            [len(u) for u in peaks],
        )
    )


NAMES = [
    "penalized_ppm",
    "set_similarity",
    "vector_similarity",
    "cosine_fwhm_005",
    "count_mae",
    "predicted_count",
]


def select():
    spec = json.loads((DIR / "training.json").read_text())
    assert all(digest(DIR / c["file"]) == c["sha256"] for c in spec["components"])
    model = previous()
    x, n, truth = validation()
    a, b, anchor, sizes, _, _, _ = load("val", spec["suffix"])
    assert np.array_equal(sizes, n)
    values, counts = signals(read_models(DIR, spec), a, b, anchor, n)
    with np.load(DIR / "neighbors.npz") as data:
        index, similarity, curve, prior = [
            data[k] for k in ("index", "similarity", "curve", "prior")
        ]
        assert str(data["source"]) == digest(WEAK.parent / "ensemble.json")
    lib = model.base.library
    # Identical library adjustment, with Tanimoto neighbors cached once per validation item.
    lib.nearest = lambda i: (index[i], similarity[i])

    def adjust(rows):
        return [
            lib.adjust(peaks, i, model.base.config["training_analogs"])
            for i, peaks in enumerate(rows)
        ]

    baseline = [resample(c, max(1, int(np.rint(s)))) for c, s in zip(curve, prior)]
    print("val previous", quality(adjust(baseline), truth).mean(0), flush=True)
    args = list(zip(values, counts, curve, prior))

    def make(opts):
        return [spectrum(*item, **opts) for item in args]

    trials = []
    reference_counts = np.array(list(map(len, truth)))
    baseline_mae = np.abs(np.array(list(map(len, baseline))) - reference_counts).mean()

    @lru_cache(None)
    def score(items):
        opts = dict(items)
        rows = make(opts)
        result = float(matching_errors(rows, truth, 1.0).mean())
        mae = float(np.abs(np.array(list(map(len, rows))) - reference_counts).mean())
        trials.append(dict(params=opts, validation=result, count_mae=mae))
        return result + 0.04 * (mae - baseline_mae) + 0.5 * max(mae - baseline_mae, 0)

    defaults = dict(
        count_weight=0.0,
        shift_weight=1.0,
        spread_scale=1.0,
        curve_weight=0.0,
        graph_weight=0.0,
        size_scale=1.0,
        limit_pairs=False,
        exchange=1.0,
    )
    best = defaults.copy()
    for turn in range(2):
        for name, values_here in (
            ("count_weight", [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.75, 1.0]),
            ("size_scale", [0.90, 0.94, 0.97, 1.0, 1.03, 1.06]),
            ("limit_pairs", [True, False]),
            ("exchange", [0.1, 0.25, 0.5, 0.75, 1.0, 1.25]),
            ("graph_weight", [-0.5, 0.0, 0.5, 1.0]),
            ("shift_weight", [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0]),
            ("spread_scale", [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0]),
            ("curve_weight", [0.0, 0.2, 0.4, 0.6, 0.8]),
        ):
            best[name] = min(
                values_here, key=lambda v: score(tuple(dict(best, **{name: v}).items()))
            )
            print(turn, name, best[name], score(tuple(best.items())), flush=True)
    before = quality(adjust(baseline), truth)
    after = quality(adjust(make(best)), truth)
    chosen = {
        k: dict(previous=float(u), candidate=float(v))
        for k, u, v in zip(NAMES, before.mean(0), after.mean(0))
    }
    report = dict(
        n=len(n),
        metrics=chosen,
        params=best,
        initial=defaults,
        trial_count=len(trials),
        trials=trials,
        anomalies_over_50ppm=sum(int(np.any(abs(z) > 50)) for z in truth),
        target_count=float(np.mean(list(map(len, truth)))),
    )
    spec.update(
        params=best,
        previous=digest(WEAK.parent / "ensemble.json"),
        validation=digest(DATA / "val.jsonl"),
    )
    (DIR / "ensemble.json").write_text(json.dumps(spec, indent=2) + "\n")
    (DIR / "second_choice.json").write_bytes((DIR / "ensemble.json").read_bytes())
    report["sha256"] = digest(DIR / "ensemble.json")
    (ROOT / "results/precision_sites_counts.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )
    (ROOT / "results/precision_sites_validation.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )
    print("selected", best, chosen, flush=True)


if __name__ == "__main__":
    import sys

    if "--neighbors" in sys.argv:
        analogs()
    else:
        select()
