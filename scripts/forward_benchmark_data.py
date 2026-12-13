"""Prepare the paired WanJuan benchmarks using the unmodified web worker."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / ".runtime/v7_expansion/datasets"
OUT = ROOT / ".runtime/accuracy-20261213"
# File prefix lengths reconstructed from the benchmark sizes. Later records
# are reserved for replication, never for model selection or fitting.
TASKS = {
    "rt": ("wj_hplc_rt", 25000, (18714, 2746, 3540)),
    "uv": ("wj_exp_uvvis", 9725, (7574, 924, 1227)),
    "j": ("wj_1H_j", 20000, (15521, 1743, 2728)),
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def target(task, row):
    if task == "j":
        values = [x for x in row["j_all"] if 0.2 <= x <= 22]
        if len(values) < 2:
            return None
        return np.quantile(values, [0, .25, .5, .75, 1])
    return [row["rt_min" if task == "rt" else "lambda_max_nm"]]


def records(task):
    name, limit, sizes = TASKS[task]
    rows = []
    previous = set()
    owners = {"ik14": {}, "scaffold": {}}
    with (DATA / f"{name}.jsonl").open() as source:
        for i, line in enumerate(source):
            row = json.loads(line)
            if i < limit:
                previous.add(row["scaffold"])
            elif row["split"] != "test" or row["scaffold"] in previous:
                continue
            else:
                row["split"] = "extra"
            y = target(task, row)
            if y is None:
                continue
            for key, mapping in owners.items():
                if not row[key] or mapping.setdefault(row[key], row["split"]) != row["split"]:
                    raise ValueError(f"Missing or overlapping {task} {key}")
            rows.append((row, y))
    if tuple(sum(r["split"] == s for r, _ in rows) for s in ("train", "val", "test")) != sizes:
        raise ValueError(f"Unexpected split sizes for {task}")
    return rows


def web_prediction(task, row):
    from online_api import v7_tasks as web

    if task == "rt":
        args = {k: row[k] for k in ("smiles", "column", "mobile_phase")}
        current = web._task_hplc_rt(args)["retention_time_min"]
        # The worker applies defaults before stripping whitespace. This lets us
        # evaluate the same frozen network with all unknown flags left at zero.
        clean = {k: v or " " for k, v in args.items()}
        missing = web._task_hplc_rt(clean)["retention_time_min"] if args != clean else current
        return [current], [missing]
    if task == "uv":
        result = web._task_uvvis_forward({"smiles": row["smiles"], "solvent": row["solvent"]})
        pred = [result["experimental_lambda_max_nm"]]
    else:
        result = web._task_jcoupling({"smiles": row["smiles"]})
        pred = [result["j_quantiles_hz"][k] for k in ("j_min", "j_q25", "j_median", "j_q75", "j_max")]
    return pred, pred


def prepare(task):
    from online_api import v7_tasks as web

    web.torch.set_num_threads(1)
    rows = records(task)
    print(task, len(rows), flush=True)
    current = np.full((len(rows), len(rows[0][1])), np.nan)
    clean = current.copy()
    for i, (row, _) in enumerate(rows):
        if row["split"] != "train":
            current[i], clean[i] = web_prediction(task, row)
        if (i+1) % 5000 == 0:
            print(task, i+1, flush=True)
    scores = {k: np.array([row[k] for row, _ in rows]) for k in ("split", "ik14", "scaffold")}
    scores.update(current=current, clean=clean, y=np.asarray([y for _, y in rows]),
                  data_sha256=digest(DATA / (TASKS[task][0] + ".jsonl")),
                  worker_sha256=digest(Path(web.__file__)))
    OUT.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(OUT / f"{task}_worker.npz", **scores)
    val = scores["split"] == "val"
    for label, p in [("worker", current), ("no_defaults", clean)]:
        print(task, label, "validation MAE", np.abs(p[val] - scores["y"][val]).mean(), flush=True)


if __name__ == "__main__":
    for task_name in TASKS:
        prepare(task_name)
