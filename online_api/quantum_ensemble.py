"""Quantum prediction heads. Keep the two reference datasets separate."""

import numpy as np


def labels(dataset, task):
    if task == "props":
        return dataset["properties"]
    spectra = dataset["profiles"]
    return spectra / np.maximum(spectra.max(axis=1, keepdims=True), 1.0e-12)


def decode(task, scores, x, mean, sigma, ref):
    if task == "uv":
        return scores.sigmoid()
    y = scores * sigma + mean
    y[:, 1:2] += x[:, 2048:2073] @ ref
    return y.clamp(min=0)


class Quantum:
    def __init__(self, folder):
        import json

        import torch

        from online_api.dense_ensemble import network

        self.config = json.loads((folder / "training.json").read_text())
        self.models = []
        for component in self.config["components"]:
            data = torch.load(
                folder / component["file"], weights_only=True, map_location="cpu"
            )
            net = network(data["width"], data["outputs"], data["hidden"], 0.0)
            net.load_state_dict(data["net"])
            self.models.append((net.eval(), data))

    def predict(self, x):
        import torch

        from online_api.dense_ensemble import inputs

        x = torch.as_tensor(x, dtype=torch.float32)
        with torch.inference_mode():
            values = []
            for model, params in self.models:
                scores = model(
                    inputs(x, params["center"], params["scale"], params["binary"])
                )
                values.append(
                    decode(
                        self.config["task"],
                        scores,
                        x,
                        params["mean"],
                        params["sigma"],
                        params["reference"],
                    ).numpy()
                )
        return np.mean(values, axis=0)


def profile_peaks(values, grid):
    from scipy.signal import find_peaks

    loc, _ = find_peaks(values, height=0.2, distance=3)
    if not len(loc):
        loc = [int(np.argmax(values))]
    return sorted(
        [
            dict(
                energy_ev=round(float(grid[i]), 2),
                wavelength_nm=round(1239.84 / max(float(grid[i]), 0.5), 1),
                rel_intensity=round(float(values[i]), 3),
            )
            for i in loc
        ],
        key=lambda p: -p["rel_intensity"],
    )[:8]


def domain(smiles):
    """Fixed applicability policy for neutral closed-shell organic molecules."""
    from rdkit import Chem

    if not smiles or "." in smiles:
        return None
    mol = Chem.MolFromSmiles(smiles)
    if (
        mol is None
        or Chem.GetFormalCharge(mol)
        or any(a.GetNumRadicalElectrons() for a in mol.GetAtoms())
    ):
        return None
    symbols = {atom.GetSymbol() for atom in mol.GetAtoms()}
    if "C" not in symbols:
        return None
    size = mol.GetNumHeavyAtoms()
    if 3 <= size <= 9 and symbols <= {"H", "C", "N", "O", "F"}:
        return "qm9s"
    if 10 <= size <= 54 and symbols <= {"H", "C", "N", "O", "F", "S", "P", "Cl", "Br"}:
        return "chembl"
    return None


def mix(task, baseline, graph_values, weights):
    if task == "uv":
        return (1 - weights[2]) * baseline + weights[2] * graph_values[:, 2:]
    weight = np.array(weights[:2], dtype=np.float32)
    return (1 - weight) * baseline + weight * graph_values[:, :2]
