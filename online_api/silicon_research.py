"""Isolated multi-environment 29Si research adapter. Never imported by the standard worker."""

from __future__ import annotations
import hashlib
import json
from pathlib import Path
from functools import lru_cache

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORK = ROOT / ".runtime/precision/silicon"
TASK = "nmr.forward.29Si"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def version():
    from online_api.precision import REVISION

    paths = [
        HERE / "silicon_kernel.py",
        Path(__file__),
        WORK / "cv.json",
        WORK / "multisite.npz",
    ]
    return hashlib.sha256(
        (REVISION + "".join(map(digest, paths))).encode()
    ).hexdigest()[:16]


@lru_cache(maxsize=1)
def load_model():
    import numpy as np
    from online_api.silicon_kernel import SiliconKernel, encode_root, matrix
    from openmolspec.solution_shifts import analyte

    report = json.loads((ROOT / "results/precision_silicon_crossfit.json").read_text())
    if (
        digest(WORK / "cv.json") != report["sha256"]
        or digest(WORK / "multisite.npz") != report["correction"]
    ):
        raise ValueError("Wrong 29Si revision")
    spec = json.loads((WORK / "cv.json").read_text())
    for r in spec["components"]:
        if digest(WORK / r["file"]) != r["sha256"]:
            raise ValueError("Wrong 29Si component")
    prior = SiliconKernel(WORK, spec)
    with np.load(WORK / "multisite.npz", allow_pickle=False) as d:
        feats = [
            encode_root(analyte(str(s), "29Si")[0], int(i), int(sol))
            for s, i, sol in zip(d["smiles"], d["roots"], d["solvent"])
        ]
        coef, center = d["coef"], float(d["center"])
    blocks = [matrix(feat) for feat in zip(*feats)]
    return prior, blocks, coef, center, report["correction"]


def revise(base):
    import numpy as np
    from online_api.silicon_kernel import encode_root, affinity, matrix, distances
    from openmolspec.solution_shifts import analyte, solvent_id

    if base["task"] != TASK or len(base["records"]) != 1 or base["unit"] != "ppm":
        raise ValueError("Wrong 29Si request")
    rec = base["records"][0]
    envs = rec["environments"]
    if len(envs) < 2:
        return dict(
            base,
            prediction_profile="baseline",
            prediction_fallback="single_environment",
        )
    prior, blocks, coef, center, correction = load_model()
    if base["checkpoint_sha256"] != prior.spec["baseline"]:
        raise ValueError("Wrong baseline")
    mol, indices = analyte(rec["smiles"], "29Si")
    sol = solvent_id(rec["solvent"])
    q = [encode_root(mol, indices.index(e["atom_indices"][0]), sol) for e in envs]
    web = np.array([e["prediction_ppm"] for e in envs])
    first = web + prior.spec["weight"] * (prior.predict_encoded(q) - web)
    cross = []
    for features, (a, na, v) in zip(zip(*q), blocks):
        b, nb, _ = matrix(features, v)
        cross.append(distances(b, nb, a, na))
    p = first + center + affinity(cross, "rbf", 1.0) @ coef
    if not np.isfinite(p).all():
        raise ValueError("Invalid 29Si prediction")
    out = [dict(e, prediction_ppm=float(val)) for e, val in zip(envs, p)]
    by_atom = {i: e["prediction_ppm"] for e in out for i in e["atom_indices"]}
    row = dict(
        rec,
        environments=out,
        prediction_ppm=[by_atom[i] for i in rec["atom_indices"]],
        training_domain="Exploratory multi-environment 29Si. Atom assignments not verified.",
    )
    return dict(
        base,
        records=[row],
        model="MindSpec 29Si · experimental multi-environment",
        prediction_profile="silicon_research",
        prediction_revision=version(),
        checkpoint_sha256=correction,
        base_checkpoint_sha256=base["checkpoint_sha256"],
    )


def preview():
    from online_api.serve import Service, main
    import subprocess

    class Research(Service):
        def __init__(self, args, key):
            if (
                args.port != 18725
                or args.database.resolve()
                != (ROOT / ".runtime/precision/preview.sqlite").resolve()
            ):
                raise ValueError("Preview requires isolated database and port")
            super().__init__(args, key)
            self._profile_options[TASK] = dict(
                prediction_profile="silicon_research", prediction_revision=version()
            )

        def solution_shifts(self, task, inputs):
            base = super().solution_shifts(task, inputs)
            if task != TASK:
                return base
            p = subprocess.run(
                [
                    self.args.solution_python,
                    "-m",
                    "online_api.silicon_research",
                    "--apply",
                ],
                cwd=ROOT,
                input=json.dumps(base),
                text=True,
                capture_output=True,
                check=True,
                timeout=120,
            )
            return json.loads(p.stdout)

    main(Research)


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--apply"]:
        print(json.dumps(revise(json.load(sys.stdin)), allow_nan=False))
    else:
        preview()
