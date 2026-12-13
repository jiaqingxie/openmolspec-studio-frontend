"""WanJuan inference shared by the offline benchmark and opt-in web worker."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from online_api import forward_features as ff

WORKER = Path(__file__).with_name("v7_tasks.py")
SERVE = WORKER.parents[1] / ".runtime/v7_expansion/serving"
CHECKPOINT = {"rt": "hplc_rt", "uv": "exp_uvvis_lmax", "j": "jcoupling_1h_exp"}


def dependencies(task):
    files = [
        WORKER,
        Path(ff.__file__),
        SERVE / "checkpoints_cpu" / f"mindspec_{CHECKPOINT[task]}.pt",
    ]
    if task == "uv":
        files.append(SERVE / "v7_meta.json")
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}


def transform(task, raw):
    if task == "rt":
        return np.expm1(raw.clip(0, 4.2))
    if task == "j":
        return np.sort(raw.clip(0.2, 22), axis=1)
    return raw.clip(180, 950)


def blend(task, predictions, weights):
    prediction = sum(w * p for w, p in zip(weights, predictions))
    return np.round(prediction, 1 if task == "uv" else 2)


class Candidate:
    """Load a frozen candidate from a local experiment directory."""

    def __init__(self, directory: Path):
        import lightgbm as lgb

        self.config = json.loads((directory / "model.json").read_text())
        self.task = self.config["task"]
        if self.config["hashes"] != dependencies(self.task):
            raise ValueError("Model inputs or web worker changed since validation")
        self.groups = [
            [lgb.Booster(model_file=str(directory / name)) for name in group]
            if weight
            else []
            for group, weight in zip(self.config["trees"], self.config["weights"][1:])
        ]

    def batch(self, x, neural):
        predictions = [neural]
        for group in self.groups:
            if group:
                raw = np.column_stack(
                    [tree.predict(x, num_threads=1) for tree in group]
                )
                predictions.append(transform(self.task, raw))
            else:
                predictions.append(np.zeros_like(neural))
        return blend(self.task, predictions, self.config["weights"])

    def predict(self, row, base=None, dense=None):
        from online_api import v7_tasks as web

        if self.task == "rt":
            inp = dict(smiles=row["smiles"])
            for key in ("column", "mobile_phase"):
                inp[key] = (row.get(key) or "").strip() or "unspecified"
            field = "retention_time_min"
            neural = [(base if base is not None else web._task_hplc_rt(inp))[field]]
        elif self.task == "uv":
            field = "experimental_lambda_max_nm"
            neural = [
                (base if base is not None else web._task_uvvis_forward(row))[field]
            ]
        else:
            field = "j_quantiles_hz"
            q = (base if base is not None else web._task_jcoupling(row))[field]
            names = ["j_min", "j_q25", "j_median", "j_q75", "j_max"]
            neural = [q[k] for k in names]
        x = np.concatenate(ff.features(self.task, row))[None, :]
        values = self.batch(x, np.array([neural]))
        if dense is not None:
            if self.task == "rt" and dense.config.get("method_features"):
                from online_api.hplc_features import method_features

                tags, method = method_features(row)
                x = np.column_stack([x, method[None, :], tags[None, :]])
            values = dense.predict(x, values)
        pred = values[0].tolist()
        return {field: dict(zip(names, pred)) if self.task == "j" else pred[0]}
