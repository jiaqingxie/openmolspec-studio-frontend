"""Optional loopback candidate for heteronuclear solution shifts. No client-side model selection."""

from __future__ import annotations
import hashlib
import json
from pathlib import Path
from functools import lru_cache

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MANIFEST = json.loads((HERE / "multi_models.json").read_text())
TASKS = {"nmr.forward." + n for n in MANIFEST}
DOI = "https://doi.org/10.48436/3grjr-bv496"


@lru_cache(maxsize=1)
def version():
    from online_api.precision import REVISION

    files = [
        Path(__file__),
        HERE / "multi_models.json",
        HERE / "simply_model.py",
        HERE / "warm_worker.py",
        HERE / "multi_shifts.py",
        HERE / "multi_local.py",
    ]
    return hashlib.sha256(
        REVISION.encode() + b"".join(p.read_bytes() for p in files)
    ).hexdigest()[:16]


@lru_cache(maxsize=4)
def networks(nuc):
    from online_api.simply_model import SRC, NAMES, load, digest

    spec = MANIFEST[nuc]
    if not 0 <= spec["weight"] <= 1 or bool(spec["weight"]) != (
        "scratch" in spec["sha256"]
    ):
        raise ValueError("Inconsistent model selection")
    result = {}
    for key, expected in spec["sha256"].items():
        path = SRC / "models/heteronuclei" / (NAMES[nuc] + "_" + key + ".pt")
        if digest(path) != expected:
            raise ValueError("Checkpoint mismatch")
        result[key] = load(nuc, key)
    return result


def predict(nuc, inputs):
    from online_api.simply_model import forward

    nets = networks(nuc)
    w = MANIFEST[nuc]["weight"]
    first = forward(nets["finetune"], inputs)
    if w == 0:
        return first
    other = forward(nets["scratch"], inputs)
    return [
        x.astype(float) * (1 - w) + y.astype(float) * w for x, y in zip(first, other)
    ]


def revise(base, nuc):
    from rdkit import Chem
    import numpy as np
    from openmolspec.solution_shifts import analyte, NUCLEI

    if (
        base["task"] != "nmr.forward." + nuc
        or base["unit"] != "ppm"
        or len(base["records"]) != 1
    ):
        raise ValueError("Wrong request")
    rec = base["records"][0]
    if rec["nucleus"] != nuc or not rec["environments"]:
        raise ValueError("Mismatched nucleus")
    mol, idx = analyte(rec["smiles"], nuc)
    if mol.GetNumAtoms() > 256 or mol.GetNumAtoms() != Chem.RemoveHs(mol).GetNumAtoms():
        raise ValueError("Unsupported atom count")
    smi = Chem.MolToSmiles(mol)
    order = list(mol.GetPropsAsDict(True, True)["_smilesAtomOutputOrder"])
    target = {
        idx[a.GetIdx()] for a in mol.GetAtoms() if a.GetAtomicNum() == NUCLEI[nuc]
    }
    mapping = {idx[i]: j for j, i in enumerate(order)}
    groups = [i for env in rec["environments"] for i in env["atom_indices"]]
    if sorted(target) != sorted(groups) or sorted(target) != sorted(
        rec["atom_indices"]
    ):
        raise ValueError("Site map mismatch")
    if MANIFEST[nuc].get("multi_trees") and len(rec["environments"]) > 1:
        from online_api.multi_local import correct

        return correct(base, smi, mapping, MANIFEST[nuc]["multi_trees"], version())
    pred = predict(nuc, [(smi, rec.get("solvent"))])[0]
    if len(pred) != len(idx) or not np.isfinite(pred).all():
        raise ValueError("Invalid shifts")
    envs = [
        dict(
            e,
            prediction_ppm=float(
                np.mean([pred[mapping[i]] for i in e["atom_indices"]])
            ),
        )
        for e in rec["environments"]
    ]
    by_atom = {i: e["prediction_ppm"] for e in envs for i in e["atom_indices"]}
    row = dict(
        rec,
        environments=envs,
        prediction_ppm=[by_atom[i] for i in rec["atom_indices"]],
        training_domain="Simply2D experimental solution shifts. Predicted atom assignments require experimental verification.",
    )
    spec = MANIFEST[nuc]
    label = "Simply2D" + (" ensemble" if spec["weight"] else "") + " · " + nuc
    component = spec["sha256"]
    return dict(
        base,
        records=[row],
        model=label,
        prediction_profile="multi",
        prediction_revision=version(),
        multi_requested=True,
        component_sha256=component,
        checkpoint_sha256=(
            hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
            if spec["weight"]
            else component["finetune"]
        ),
        base_checkpoint_sha256=base["checkpoint_sha256"],
        scratch_fraction=spec["weight"],
        model_credit="Kratena, Gartlgruber, Fröschl & Gärtner (2026), Simply2D. CC BY 4.0. "
        + DOI
        + ". MindSpec CPU inference, ensemble weighting where indicated, and symmetry averaging.",
    )


def dispatch(payload, handler):
    from online_api import precision

    nuc = payload["nucleus"]
    if nuc not in MANIFEST or payload.get("prediction_profile") != "multi":
        raise ValueError("Unknown candidate")
    clean = {
        k: v
        for k, v in payload.items()
        if k not in ("prediction_profile", "prediction_revision")
    }
    base = handler(clean)

    def previous():
        return precision.dispatch(
            base["task"],
            dict(
                clean,
                prediction_profile="precision",
                prediction_revision=precision.REVISION,
            ),
            lambda _: base,
        )

    if payload.get("prediction_revision") != version():
        return dict(
            previous(),
            multi_requested=True,
            prediction_fallback="candidate_revision_mismatch",
        )
    if MANIFEST[nuc]["multi_only"] and len(base["records"][0]["environments"]) == 1:
        return previous()
    try:
        return revise(base, nuc)
    except (
        ValueError,
        RuntimeError,
        OSError,
        ImportError,
        IndexError,
        KeyError,
    ) as exc:
        return dict(
            previous(),
            multi_requested=True,
            prediction_fallback="candidate_" + type(exc).__name__,
        )


def preview():
    from online_api.serve import Service, main

    class Candidate(Service):
        def __init__(self, args, key):
            if (
                args.port != 18725
                or args.database.resolve()
                != (ROOT / ".runtime/precision/preview.sqlite").resolve()
                or args.prediction_profile != "precision"
            ):
                raise ValueError("Requires isolated preview configuration")
            super().__init__(args, key)
            for task in TASKS:
                self._profile_options[task] = dict(
                    prediction_profile="multi", prediction_revision=version()
                )

    main(Candidate)


if __name__ == "__main__":
    preview()
