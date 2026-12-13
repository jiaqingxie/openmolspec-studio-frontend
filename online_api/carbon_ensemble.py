"""Run the five selected NMRNet++ folds in a single worker on one conformer."""

from __future__ import annotations

import argparse
import json
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem
from scipy.spatial import distance_matrix

from openmolspec.assigned_shifts import _annotate_nmr_integrals
from openmolspec_bench.carbon import group_carbon_shifts
from openmolspec_bench.data import sha256

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "src/openmolspec/assets/carbon-folds.json"
DEFAULT = ROOT / ".runtime/accuracy-20261213/inference-only"


class UnsupportedCarbon(ValueError):
    """Use the assigned model outside the conformer model's input domain."""


def conformer(smiles, dictionary):
    mol = Chem.MolFromSmiles(smiles)
    if mol is None or not any(a.GetAtomicNum() == 6 for a in mol.GetAtoms()):
        raise ValueError("Provide valid SMILES containing carbon")
    if len(Chem.GetMolFrags(mol)) != 1 or mol.GetNumHeavyAtoms() > 100:
        raise UnsupportedCarbon("multicomponent_or_large")
    full = Chem.AddHs(mol)
    atoms = [a.GetSymbol() for a in full.GetAtoms()]
    if len(atoms) > 256 or any(a not in dictionary for a in atoms):
        raise UnsupportedCarbon("element_or_atom_count")
    if AllChem.EmbedMolecule(full, randomSeed=42) != 0:
        raise UnsupportedCarbon("conformer")
    if AllChem.MMFFHasAllMoleculeParams(full):
        AllChem.MMFFOptimizeMolecule(full)
    xyz = full.GetConformer().GetPositions().astype(np.float32)
    xyz -= xyz.mean(axis=0)
    tokens = [dictionary.bos(), *[dictionary.index(a) for a in atoms], dictionary.eos()]
    dist = distance_matrix(xyz, xyz).astype(np.float32)
    return mol, tokens, dist


class CarbonEnsemble:
    def __init__(self, root=DEFAULT):
        import joblib
        import torch
        from unicore.data import Dictionary

        config = json.loads(PROFILE.read_text())
        saved = json.loads((root / "verified.json").read_text())
        if saved["profile"] != config or len(saved["lean_sha256"]) != 5:
            raise ValueError("Unverified carbon profile")
        base = root / "nmrnetpp"
        (run,) = (base / "checkpoints").glob("scratch_C_*")
        dictionary = base / "weight/dict.txt"
        scaler = run / "target_scaler.ss"
        if (
            sha256(dictionary) != config["dictionary_sha256"]
            or sha256(scaler) != config["scaler_sha256"]
        ):
            raise ValueError("Carbon scaler or dictionary mismatch")
        self.scaler = joblib.load(scaler)
        self.dictionary = Dictionary.load(str(dictionary))
        self.dictionary.add_symbol("[MASK]", is_special=True)
        source = str((base / "NMRNetplusplus").resolve())
        if source not in sys.path:
            sys.path.insert(0, source)
        from uninmr.models.unimat import UniMatModel

        torch.set_num_threads(2)
        args = argparse.Namespace(
            encoder_layers=15,
            gaussian_kernel=True,
            global_distance=False,
            atom_descriptor=0,
            num_classes=1,
        )
        self.models = []
        for i, digest in enumerate(saved["lean_sha256"]):
            path = run / f"cv_seed_42_fold_{i}/checkpoint_last.pt"
            if sha256(path) != digest:
                raise ValueError("Carbon fold digest mismatch")
            # Map the verified tensors without copying the 5 x 190 MB checkpoints.
            state = torch.load(path, mmap=True, weights_only=True, map_location="cpu")[
                "model"
            ]
            # UniCore LayerNorm stores closures bound to each specific instance.
            model = UniMatModel(args, self.dictionary)
            model.register_node_classification_head("nmr_head", num_classes=1)
            torch.nn.Module.load_state_dict(model, state, strict=True, assign=True)
            self.models.append(model.eval())

    def predict(self, smiles):
        import torch

        mol, tokens, distances = conformer(smiles, self.dictionary)
        tok = torch.tensor(tokens, dtype=torch.long)[None, :]
        inp = dict(
            select_atom=tok.eq(self.dictionary.index("C")).long(),
            src_tokens=tok,
            src_distance=torch.from_numpy(np.pad(distances, 1))[None, :, :],
            src_coord=None,
            src_edge_type=tok[:, :, None] * len(self.dictionary) + tok[:, None, :],
            classification_head_name="nmr_head",
            features_only=True,
        )
        with torch.inference_mode():
            folds = [
                self.scaler.inverse_transform(
                    model(**inp)[0].numpy().reshape(-1, 1)
                ).ravel()
                for model in self.models
            ]
        peaks = group_carbon_shifts(mol, np.mean(folds, axis=0))
        sites = [p.copy() for p in peaks]
        sites, peaks, _ = _annotate_nmr_integrals(smiles, "13C", sites, peaks)
        record = dict(
            smiles=smiles,
            nucleus="13C",
            unit="ppm",
            sites=sites,
            peaks=peaks,
            atom_index_basis="zero-based heavy-atom site indices in input SMILES",
            prediction_ppm=[p["shift_ppm"] for p in peaks],
            atom_indices=[p["atom_indices"] for p in peaks],
        )
        return dict(
            task="nmr.forward.13C",
            model="NMRNet++",
            records=[record],
            unit="ppm",
            checkpoint_sha256=sha256(PROFILE),
            folds=5,
            geometry="RDKit seed 42, MMFF when supported",
        )


@lru_cache(maxsize=1)
def engine():
    return CarbonEnsemble()
