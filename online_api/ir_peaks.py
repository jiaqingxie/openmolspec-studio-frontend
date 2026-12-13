"""Extraction of experimental IR band locations from a 5 cm⁻¹ likelihood grid."""

import numpy as np
from scipy.signal import find_peaks

GRID = np.arange(400, 4001, 5)


def get_peaks(values, height, distance):
    idx, _ = find_peaks(values, height=height, distance=distance)
    if not len(idx):
        idx = np.array([values.argmax()])
    return idx[np.argsort(-values[idx], kind="stable")][:20]


def predict(row, ensemble):
    from online_api import v7_tasks as web
    from online_api.forward_features import features

    x = np.concatenate(features("j", row))[None, :]
    scores = ensemble.raw(x)[0]
    idx = get_peaks(scores, **ensemble.config["peak_params"])
    bands = [
        dict(
            wavenumber_cm1=float(GRID[k]),
            intensity=round(float(scores[k]), 3),
            assignment_region=web._ir_band_label(float(GRID[k])),
        )
        for k in idx
    ]
    return dict(
        major_bands=bands,
        peaks_cm1=[r["wavenumber_cm1"] for r in bands],
        intensity_note="Relative band scores from experimental peak lists.",
    )
