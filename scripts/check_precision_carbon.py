"""Replay the single-process carbon ensemble against the five-process reference."""

import json
import resource
import time

import numpy as np

from online_api.carbon_ensemble import ROOT, engine
from scripts.replay_fresh_carbon import OUT, matching_errors, sample


def main():
    rows = sample()
    old = np.load(OUT / "carbon_fresh_errors.npz")
    assert np.array_equal(old["ik14"], [r["ik14"] for r in rows])
    start = time.monotonic()
    model = engine()
    load = time.monotonic() - start
    predictions, durations = [], []
    for r in rows:
        start = time.monotonic()
        record = model.predict(r["smiles"])["records"][0]
        durations.append(time.monotonic() - start)
        assert len(record["atom_indices"]) == len(record["peaks"]) > 0
        predictions.append(record["prediction_ppm"])
        if len(durations) % 12 == 0:
            print(len(durations), np.median(durations), flush=True)
    errors = matching_errors(predictions, [r["c_shifts"] for r in rows], 10)
    delta = float(np.max(np.abs(old["candidate"] - errors)))
    info = dict(
        n=len(rows),
        archived=float(old["candidate"].mean()),
        replay=float(errors.mean()),
        web=float(old["web"].mean()),
        max_abs_delta_ppm=delta,
        init_seconds=load,
        p50_seconds=float(np.median(durations)),
        p95_seconds=float(np.quantile(durations, 0.95)),
        max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    print(info)
    assert delta < 0.001
    (ROOT / "results/precision_carbon_replay.json").write_text(
        json.dumps(info, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
