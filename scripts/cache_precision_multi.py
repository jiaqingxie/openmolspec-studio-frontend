"""Cache validation predictions for the installed model and the single-site transfer baseline."""

import json
import sys
import numpy as np
import torch
from rdkit import RDLogger
from openmolspec.solution_shifts import analyte, site_features
from online_api.solution_ensemble import SolutionEnsemble
from scripts.data_precision_multi import ROOT, WORK, read, base, digest
from scripts.model_precision_multi import prepare_rows, batches, shifts, metrics
from scripts.train_solution_precision import baseline


def original(nuc, rows):
    flat = []
    for k, s, sc, groups, sol, peaks, _ in rows:
        m, _ = analyte(s, nuc)
        sites = site_features(m, nuc)
        assert [g for g, c, d in sites] == groups
        flat.extend((k, s, g[0], sol, 0.0, None, (c, d)) for g, c, d in sites)
    return baseline(base(nuc), flat)


def neural(folder, spec, rows):
    assert all(digest(folder / c["file"]) == c["sha256"] for c in spec["components"])
    engine = SolutionEnsemble(folder, dict(spec, weight=1))
    batch = batches(prepare_rows(rows, spec["nucleus"]), "cpu", 192)
    return np.stack(
        [shifts((net, center, scale), batch) for net, scale, center in engine.models]
    ).astype(float)


def cache(nuc, role):
    folder = WORK / nuc
    rows = read(nuc, role)
    prior = WORK.parent / "solution" / nuc
    cfg = json.loads((ROOT / "online_api/precision_models.json").read_text())
    assert digest(prior / "ensemble.json") == cfg["solution"][nuc]
    spec = json.loads((prior / "ensemble.json").read_text())
    assert digest(base(nuc) / "model.json") == spec["baseline"]
    web = original(nuc, rows)
    nets = neural(prior, spec, rows)
    print(
        nuc,
        role,
        len(rows),
        [
            (name, metrics(rows, p)[1].mean())
            for name, p in (("web", web), ("frozen", nets.mean(0)))
        ],
        flush=True,
    )
    np.savez_compressed(
        folder / (role + "_base.npz"),
        web=web,
        prior=nets,
        base=spec["baseline"],
        neural=digest(prior / "ensemble.json"),
        rows=digest(folder / (role + ".jsonl")),
    )


if __name__ == "__main__":
    torch.set_num_threads(1)
    RDLogger.DisableLog("rdApp.*")
    for nuc in sys.argv[1:]:
        cache(nuc, "val")
