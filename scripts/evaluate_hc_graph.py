"""Measure assigned site errors, then evaluate peak counts on held-out molecules."""

from __future__ import annotations

import gzip
import json
from collections import defaultdict

import numpy as np
import torch
from rdkit import RDLogger

from online_api.hc_ensemble import HCEnsemble
from openmolspec.assigned_shifts import AssignedShiftPredictor
from openmolspec.solution_shifts import SOLVENTS
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import ROOT, digest
from scripts.train_hc_precision import ASSIGNED, DEST


def load(role):
    records = defaultdict(lambda: defaultdict(set))
    with gzip.open(ASSIGNED, "rt") as f:
        for key, split, smi, nuc, sol, values in map(json.loads, f):
            if role != split:
                continue
            for idx, shifts in values:
                records[key, smi, nuc, sol][idx].update(shifts)
    return records


def scores(records, nuc, graph, base):
    y, groups, web, net = [], [], [], []
    for (key, smi, name, sol), labels in records.items():
        if name != nuc:
            continue
        a = base.predict(smi, SOLVENTS[sol])
        b = graph.predict(smi, nuc, sol)
        assert len(a) == len(b)
        for ref, new in zip(a, b):
            assert ref["atom_indices"] == new["atom_indices"]
            values = {x for i in ref["atom_indices"] for x in labels.get(i, ())}
            if values:
                y.append(np.median(list(values)))
                groups.append(key)
                web.append(ref["shift_ppm"])
                net.append(new["shift_ppm"])
    return np.asarray(y), np.asarray(groups), np.asarray(web), np.asarray(net)


def main():
    torch.set_num_threads(1)
    RDLogger.DisableLog("rdApp.*")
    specs = json.loads((DEST / "training.json").read_text())
    assert len(specs) == 4 and all(
        digest(DEST / s["file"]) == s["sha256"] for s in specs
    )
    model = HCEnsemble(DEST, specs)
    summary = dict(components=specs)
    ratios = {}
    for role in ("val", "test"):
        records = load(role)
        summary[role] = {}
        for nuc in ("1H", "13C"):
            base = AssignedShiftPredictor(
                ROOT.parent / f"runs/forward-tuning/{nuc}-assigned"
            )
            y, groups, a, b = scores(records, nuc, model, base)
            if role == "val":
                grid = np.arange(21) / 20
                ratios[nuc] = float(
                    min(grid, key=lambda w: np.abs(y - ((1 - w) * a + w * b)).mean())
                )
                (DEST / "assigned.json").write_text(
                    json.dumps(dict(ratios=ratios, components=specs), indent=2) + "\n"
                )
            weight = ratios[nuc]
            prev = np.abs(y - a)
            error = np.abs(y - ((1 - weight) * a + weight * b))
            result = dict(
                n_sites=len(y),
                n_compounds=len(set(groups)),
                assigned=float(prev.mean()),
                graph=float(np.abs(y - b).mean()),
                chosen=float(error.mean()),
                weight=weight,
                ci95=interval(prev - error, groups),
            )
            summary[role][nuc] = result
            print(role, nuc, result, flush=True)
    (ROOT / "results/precision_hc_assigned.json").write_text(
        json.dumps(summary, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
