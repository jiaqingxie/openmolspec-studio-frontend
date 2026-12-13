"""Predict 70 eV EI mass spectra using fragments and neutral losses."""

from pathlib import Path

import numpy as np
from rdkit import Chem
from rdkit.Chem import rdFingerprintGenerator, rdMolDescriptors

OUT = Path(__file__).resolve().parents[1] / ".runtime/accuracy-20261213"
GRID = np.arange(15, 515)
FP = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)


def unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-10)


def encode(smiles):
    mol = Chem.MolFromSmiles(smiles)
    return FP.GetCountFingerprintAsNumPy(mol).astype(
        np.float32
    ), rdMolDescriptors.CalcExactMolWt(mol)


def reindex(spectra, source, origin):
    idx = source - origin
    good = (idx >= 0) & (idx < spectra.shape[1])
    return np.where(
        good, np.take_along_axis(spectra, idx.clip(0, spectra.shape[1] - 1), axis=1), 0
    )


def peak_list(x, mass):
    # Match the web view's maximum count, cutoff and reporting precision.
    x = np.maximum(0, x) * (GRID <= mass[:, None] + 5)
    x /= np.maximum(x.max(axis=1, keepdims=True), 1e-10)
    strongest = np.argsort(-x, axis=1)[:, :35]
    peaks = np.zeros_like(x)
    np.put_along_axis(
        peaks, strongest, np.take_along_axis(x, strongest, axis=1), axis=1
    )
    return np.round(np.where(peaks >= 0.02, peaks, 0), 4)


def kernel(a, b):
    dot = a @ b.T
    return dot / np.maximum((a * a).sum(1)[:, None] + (b * b).sum(1) - dot, 1e-9)


def apply_kernel(output, query_mass):
    query_loss = np.rint(query_mass).astype(int)[:, None] - GRID
    return unit(output[:, :500].clip(min=0)), unit(
        reindex(output[:, 500:], query_loss, -5).clip(min=0)
    )


class EICandidate:
    def __init__(self, directory=OUT):
        with np.load(directory / "ei_model.npz", allow_pickle=False) as data:
            self.x = data["train_fp"].astype(float)
            self.coef = data["coef"]
            self.weights = data["weights"]

    def predict(self, row, base=None):
        from online_api import v7_tasks as web

        if base is None:
            base = web._task_eims_forward(row)
        fp, mw = encode(base["smiles"])
        mass = np.array([mw])
        absolute, neutral = apply_kernel(
            kernel(fp[None, :].astype(float), self.x) @ self.coef, mass
        )
        original = web._bin_peaks_1da(
            [(p["mz"], p["intensity"]) for p in base["peaks"]]
        )
        a, b, c = self.weights
        pred = peak_list(
            a * unit(original[None, :].astype(float)) + b * absolute + c * neutral, mass
        )[0]
        peaks = [
            {"mz": int(GRID[i]), "intensity": float(pred[i])}
            for i in np.argsort(-pred)
            if pred[i] > 0
        ]
        return {"peaks": peaks, "base_peak_mz": peaks[0]["mz"] if peaks else None}
