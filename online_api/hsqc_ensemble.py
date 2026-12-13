"""Correct HSQC site centers while preserving TransPeakNet's paired methylene splitting."""

import numpy as np

from openmolspec.solution_shifts import solvent_id


def mixed_sites(base, net, weights):
    solvent = base["solvent"]
    atoms = {
        n: {
            i: s["shift_ppm"]
            for s in net.predict(base["smiles"], n, solvent_id(solvent))
            for i in s["atom_indices"]
        }
        for n in ("13C", "1H")
    }
    peaks = base["hsqc_predicted"]
    xy = np.asarray([p["ppm"] for p in peaks])
    ids = [p["carbon_atom_index"] for p in peaks]
    graph = np.array([[atoms[n][i] for n in ("13C", "1H")] for i in ids])
    centers = {i: xy[np.array(ids) == i].mean(0) for i in set(ids)}
    delta = graph - np.asarray([centers[i] for i in ids])
    values = xy + np.asarray(weights) * delta
    if not np.isfinite(values).all():
        raise ValueError("Invalid HSQC prediction")
    return values, ids


def revise(base, net, settings):
    from openmolspec_bench.transpeaknet import assign_peaks

    if (
        base["checkpoint_sha256"] != settings["base"]
        or base["calibration_sha256"] != settings["calibration"]
    ):
        raise ValueError("Changed TransPeakNet reference")
    values, ids = mixed_sites(base, net, settings["weights"])
    matches, unmatched = [], []
    if base["hsqc_measured"]:
        matches, unmatched = assign_peaks(
            np.asarray(base["hsqc_measured"]), values, ids
        )
    return dict(
        base,
        task="nmr.hsqc.transpeaknet",
        model="TransPeakNet + MindSpec HSQC",
        hsqc_predicted=[
            dict(p, ppm=pair.tolist())
            for p, pair in zip(base["hsqc_predicted"], values)
        ],
        hsqc_assignments=matches,
        unmatched_peak_indices=unmatched,
        graph_sha256=settings["graph"],
        graph_weights=settings["weights"],
    )
