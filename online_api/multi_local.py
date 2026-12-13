"""Canonical multi-environment 31P residual model. Preserve input atom numbering."""

from functools import lru_cache
from pathlib import Path
import numpy as np
import torch
from rdkit import Chem
from online_api import precision
from online_api.hc_ensemble import graph
from online_api.multi_shifts import features, prior_ppm
from openmolspec.solution_shifts import solvent_id


@lru_cache(maxsize=1)
def load(sha):
    from lightgbm import Booster

    path = Path(__file__).resolve().parents[1] / ".runtime/precision/multi/31P"
    spec = precision.verified_parts(path, "trees.json", sha)
    if (
        spec["nucleus"] != "31P"
        or spec["pretrained"] != precision.MANIFEST["solution"]["31P"]
    ):
        raise ValueError("Wrong residual model")
    prior, cfg = precision.solution_model("31P")
    trees = [Booster(model_file=str(path / c["file"])) for c in spec["components"]]
    return prior, cfg, trees, spec


@torch.inference_mode()
def correct(base, smi, mapping, sha, revision):
    row = base["records"][0]
    prior, cfg, trees, spec = load(sha)
    if base["checkpoint_sha256"] != cfg["baseline"] or row["nucleus"] != "31P":
        raise ValueError("Wrong base model")
    mol = Chem.MolFromSmiles(smi)
    # Fix ties in distance features in canonical atom order, independent of the caller's spelling.
    env = row["environments"]
    groups = [sorted(mapping[i] for i in e["atom_indices"]) for e in env]
    order = sorted(range(len(env)), key=lambda i: groups[i][0])
    gs = [groups[i] for i in order]
    web = np.array([env[i]["prediction_ppm"] for i in order])
    sol = solvent_id(row.get("solvent"))
    atoms, edges = graph(mol)
    args = (
        torch.as_tensor(atoms),
        torch.as_tensor(edges),
        torch.tensor([g[0] for g in gs]),
        torch.tensor([sol] * len(gs)),
    )
    nn = [
        (net(*args)[:, 0] * scale + center).numpy()
        for net, scale, center in prior.models
    ]
    p = np.vstack([web, *nn])
    x = features(smi, "31P", sol, gs, p)
    z = prior_ppm(p) + np.mean([t.predict(x, num_threads=1) for t in trees], axis=0)
    if len(z) != len(gs) or not np.isfinite(z).all():
        raise ValueError("Invalid residual prediction")
    updated = list(env)
    for i, val in zip(order, z):
        updated[i] = dict(env[i], prediction_ppm=float(val))
    by_atom = {i: e["prediction_ppm"] for e in updated for i in e["atom_indices"]}
    data = dict(
        row,
        environments=updated,
        prediction_ppm=[by_atom[i] for i in row["atom_indices"]],
        training_domain="Experimental solution shifts, unassigned multi-environment supervision. Atom labels require experimental confirmation.",
    )
    return dict(
        base,
        records=[data],
        model="MindSpec · 31P multisite",
        local_multisite=True,
        multi_requested=True,
        prediction_profile="multi",
        prediction_revision=revision,
        checkpoint_sha256=sha,
        base_checkpoint_sha256=base["checkpoint_sha256"],
        component_sha256=dict(
            prior=spec["pretrained"],
            **{x["file"]: x["sha256"] for x in spec["components"]},
        ),
    )
