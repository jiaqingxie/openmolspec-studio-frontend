"""Compare a local candidate and the current worker on one supplied molecule."""
from __future__ import annotations

import argparse
import json

from online_api.forward_ensemble import Candidate
from scripts.benchmark_ei_spectra import EICandidate
from scripts.forward_benchmark_data import OUT


def preview(task, inputs):
    from online_api import v7_tasks as web

    tasks = {
        "rt": "chromatography.hplc_rt",
        "uv": "uvvis.forward",
        "j": "nmr.forward.jcoupling",
        "ei": "ms.eims.forward",
    }
    baseline = web.run_v7_task({"task": tasks[task], "inputs": inputs})
    model = EICandidate() if task == "ei" else Candidate(OUT / task)
    new = model.predict(inputs)
    result = dict(task=tasks[task], inputs=inputs, current={k: baseline[k] for k in new},
                  offline_candidate=new)
    if task == "rt":
        result["current_conditions"] = {k: baseline[k] for k in ("column", "mobile_phase")}
        result["candidate_conditions"] = {k: inputs.get(k) or None for k in ("column", "mobile_phase")}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=("rt", "uv", "j", "ei"))
    parser.add_argument("smiles")
    parser.add_argument("--solvent")
    parser.add_argument("--column")
    parser.add_argument("--mobile-phase")
    args = vars(parser.parse_args())
    name = args.pop("task")
    print(json.dumps(preview(name, {k: v for k, v in args.items() if v}), indent=2, allow_nan=False))
