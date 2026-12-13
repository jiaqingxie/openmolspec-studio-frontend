"""Compare peak-count choices in sparse spectra on the same validation partition."""

import json
import numpy as np
from scripts.select_precision_sites import previous, validation, quality, NAMES
from scripts.cache_precision_sites import DIR, WEAK, ROOT, digest
from scripts.fit_precision_sites import load
from online_api.proton_sites import signals, read_models, spectrum


def main():
    spec = json.loads((DIR / "second_choice.json").read_text())
    x, n, truth = validation()
    a, b, anchor, _, _, _, _ = load("val", spec["suffix"])
    vals, counts = signals(read_models(DIR, spec), a, b, anchor, n)
    with np.load(DIR / "neighbors.npz") as data:
        index, similarity, curve, prior = [
            data[k] for k in ("index", "similarity", "curve", "prior")
        ]
        assert str(data["source"]) == digest(WEAK.parent / "ensemble.json")
    model = previous()
    lib = model.base.library
    lib.nearest = lambda i: (index[i], similarity[i])
    args = list(zip(vals, counts, curve, prior))
    report = json.loads((ROOT / "results/precision_sites_counts.json").read_text())
    small = np.where(n <= 8)[0]

    def evaluate(opts, indices):
        rows = [
            lib.adjust(
                spectrum(*args[i], **opts), i, model.base.config["training_analogs"]
            )
            for i in indices
        ]
        return quality(rows, [truth[i] for i in indices]).mean(0)

    comparisons = []
    for name in ("unchanged", "bounded", "structural", "equivalent", "single"):
        opts = dict(spec["params"], small_mode=name)
        stats = evaluate(opts, small)
        print(name, len(small), stats, flush=True)
        comparisons.append(dict(name=name, stats=dict(zip(NAMES, stats.tolist()))))
    result = comparisons[0]["stats"]
    acceptable = [
        t for t in comparisons if t["stats"]["count_mae"] <= result["count_mae"] + 0.02
    ]
    chosen = min(acceptable, key=lambda t: t["stats"]["penalized_ppm"])
    spec["params"]["small_mode"] = chosen["name"]
    stats = evaluate(spec["params"], np.arange(len(n)))
    for i, name in enumerate(NAMES):
        report["metrics"][name]["candidate"] = float(stats[i])
    report.update(params=spec["params"], small_n=len(small), small_trials=comparisons)
    (DIR / "ensemble.json").write_text(json.dumps(spec, indent=2) + "\n")
    report["sha256"] = digest(DIR / "ensemble.json")
    (ROOT / "results/precision_sites_validation.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )
    print("selected", spec["params"], stats, flush=True)


if __name__ == "__main__":
    main()
