"""Predict a separate unassigned list under NMRGym's repeated-peak convention."""

import numpy as np
from rdkit import Chem

from openmolspec.nmrgym_proton import (
    FP_SIZE,
    NMRGymProtonPredictor,
    adapter_outputs,
    proton_features,
    resample,
)


class ProtonEnsemble:
    def __init__(self, folder, reference, spec):
        self.base = NMRGymProtonPredictor(reference)
        self.parts = []
        for c in spec["components"]:
            with np.load(folder / c["file"], allow_pickle=False) as ds:
                self.parts.append(dict(ds))
        self.spec = spec

    def outputs(self, x, n):
        baseline, _ = adapter_outputs(x, n, self.base.position_weights)
        _, counts = adapter_outputs(x, n, self.base.weights)
        predictions = [adapter_outputs(x, n, weights) for weights in self.parts]
        curve = np.mean([c for c, k in predictions], axis=0)
        count = np.mean([k for c, k in predictions], axis=0)
        return baseline, counts, curve, count

    def predict(self, smiles):
        mol = Chem.MolFromSmiles(smiles)
        features = proton_features(mol, self.base.weak) if mol is not None else None
        if features is None:
            raise ValueError("No 1H sites for the unassigned spectrum")
        x, n = features
        a, b, c, d = self.outputs(x[None, :], [n])
        w = self.spec["positions"]
        q = self.spec["counts"]
        size = max(1, int(np.rint((1 - q) * b[0] + q * d[0])))
        values = resample(a[0] * (1 - w) + c[0] * w, size)
        return self.base.library.adjust(
            values, x[:FP_SIZE], self.base.config["training_analogs"]
        ).tolist()
