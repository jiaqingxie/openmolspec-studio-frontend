"""Predict a consensus MS/MS spectrum on the calibrated mass grid."""

import numpy as np


def pool(peaks):
    bins = np.floor(peaks[:, 0] * (149999 / 1500)).astype(int) + 1
    valid = (bins >= 0) & (bins < 150000) & (peaks[:, 1] > 0)
    bins, peaks = bins[valid], peaks[valid]
    order = np.lexsort((-peaks[:, 1], bins))
    idx = order[np.unique(bins[order], return_index=True)[1]]
    return bins[idx], peaks[idx]


def align(a, b):
    raw = [pool(np.asarray(q).reshape(-1, 2)) for q in (a, b)]
    keys = np.union1d(raw[0][0], raw[1][0])
    mat = np.zeros((2, len(keys)))
    mz = np.zeros(len(keys))
    for i in (1, 0):
        bins, p = raw[i]
        ix = np.searchsorted(keys, bins)
        mat[i, ix] = p[:, 1]
        mz[ix] = p[:, 0]
        order = np.argsort(-mat[i], kind="stable")
        mat[i, order[100:]] = 0
        norm = np.linalg.norm(mat[i])
        if norm <= 1e-12:
            raise ValueError("Empty MS/MS prediction")
        mat[i] /= norm
    return mat[0], mat[1], mz


def combine(left, right, config):
    for field in ("smiles", "adduct", "collision_energy", "instrument", "precursor_mz"):
        if left[field] != right[field]:
            raise ValueError("Incompatible acquisitions")
    for result in (left, right):
        if [e["sha256"] for e in result["checkpoints"]] != config[result["model"]]:
            raise ValueError("Changed MS/MS weights")
    a, b, mz = align(left["predicted_peaks"], right["predicted_peaks"])
    w, novel, power, limit = config["settings"]
    scores = np.where(a == 0, novel, 1.0) * ((1 - w) * a + w * b)
    scores = scores**power
    keep = np.argsort(-scores, kind="stable")[:limit]
    keep = keep[scores[keep] > 0]
    peaks = np.stack([mz[keep], scores[keep]], axis=1)
    return dict(
        left,
        model="GLACIER + ICEBERG",
        predicted_peaks=peaks.tolist(),
        checkpoints=left["checkpoints"] + right["checkpoints"],
        inference_mode="calibrated_consensus",
        calibration=dict(
            glacier=left["calibration"],
            iceberg=right["calibration"],
            iceberg_weight=w,
            power=power,
            max_peaks=limit,
        ),
    )
