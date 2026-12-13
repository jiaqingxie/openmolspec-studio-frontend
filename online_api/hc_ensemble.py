"""Atom-level graph network for assigned 1H and 13C spectra."""

from __future__ import annotations

import numpy as np
import torch
from rdkit import Chem
from torch import nn

from openmolspec.phosphorus_gnn import ATOM_DIMS, BOND_DIM, GraphIndex


def graph(mol):
    # Use the existing atom and bond feature vocabulary without coalescing atoms.
    index = GraphIndex()
    index.layers = index.layers[:2]
    states, _ = index.add(mol, [a.GetIdx() for a in mol.GetAtoms()])
    fields = list(index.layers[0])
    envs = list(index.layers[1])
    atoms = [fields[envs[i][0]] for i in states]
    edges = []
    for bond in mol.GetBonds():
        a, b = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        kind = {1.0: 0, 2.0: 1, 3.0: 2, 1.5: 3}.get(bond.GetBondTypeAsDouble(), 4)
        stereo = str(bond.GetStereo())
        st = (
            1
            if stereo in ("STEREOZ", "STEREOCIS")
            else 2
            if stereo in ("STEREOE", "STEREOTRANS")
            else 0
        )
        token = (
            kind + 5 * int(bond.GetIsConjugated()) + 10 * int(bond.IsInRing()) + 20 * st
        )
        edges.extend([(a, b, token), (b, a, token)])
    return np.array(atoms, np.int64), np.array(edges, np.int64).reshape(-1, 3)


class ShiftNetwork(nn.Module):
    def __init__(self, width=128, depth=5):
        super().__init__()
        self.atom = nn.Embedding(sum(ATOM_DIMS), width)
        self.register_buffer("offsets", torch.tensor(np.cumsum([0, *ATOM_DIMS[:-1]])))
        self.bond = nn.ModuleList(
            nn.Embedding(BOND_DIM, 2 * width) for _ in range(depth)
        )
        self.layers = nn.ModuleList(
            nn.Sequential(
                nn.Linear(2 * width, width),
                nn.SiLU(),
                nn.Linear(width, width),
                nn.LayerNorm(width),
            )
            for _ in range(depth)
        )
        self.solvent = nn.Embedding(12, 12)
        self.head = nn.Sequential(
            nn.Linear(width + 12, width),
            nn.SiLU(),
            nn.Dropout(0.08),
            nn.Linear(width, 2),
        )

    def forward(self, atoms, edges, centers, solvent):
        h = self.atom(atoms + self.offsets).sum(1) / 3
        src, dst, kind = edges.unbind(1)
        for bond, layer in zip(self.bond, self.layers):
            gate, bias = bond(kind).chunk(2, dim=1)
            msg = h[src] * gate.sigmoid() + bias
            summed = torch.zeros_like(h).index_add_(0, dst, msg)
            h = h + layer(torch.cat([h, summed], dim=1))
        return self.head(torch.cat([h[centers], self.solvent(solvent)], dim=1))


MEAN = (4.0, 105.0)
SCALE = (2.5, 55.0)


def sites(smiles, nucleus):
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError("Invalid SMILES")
    ranks = Chem.CanonicalRankAtoms(mol, breakTies=False, includeChirality=True)
    groups = {}
    for atom, rank in zip(mol.GetAtoms(), ranks):
        z = atom.GetAtomicNum()
        if (
            nucleus == "1H" and z > 1 and atom.GetTotalNumHs(includeNeighbors=True)
        ) or (nucleus == "13C" and z == 6):
            groups.setdefault(rank, []).append(atom.GetIdx())
    return mol, list(groups.values())


class HCEnsemble:
    def __init__(self, folder, specs):
        self.nets = []
        for spec in specs:
            state = torch.load(
                folder / spec["file"], map_location="cpu", weights_only=True
            )
            net = ShiftNetwork(state["width"], state["depth"])
            net.load_state_dict(state["net"])
            self.nets.append(net.eval())

    @torch.inference_mode()
    def predict(self, smiles, nucleus, solvent_id=0):
        mol, groups = sites(smiles, nucleus)
        if not groups:
            raise ValueError("No matching atom site")
        a, b = graph(mol)
        channel = int(nucleus == "13C")
        tensors = (
            torch.as_tensor(a),
            torch.as_tensor(b),
            torch.tensor([g[0] for g in groups]),
            torch.full((len(groups),), int(solvent_id), dtype=torch.long),
        )
        raw = torch.stack([net(*tensors)[:, channel] for net in self.nets]).mean(0)
        ppm = raw * SCALE[channel] + MEAN[channel]
        return [
            dict(atom_indices=g, shift_ppm=float(value))
            for g, value in zip(groups, ppm)
        ]


def revise(result, net, config, solvent):
    from openmolspec.assigned_shifts import (
        _annotate_nmr_integrals,
        combine_sites,
        merge_peaks,
    )
    from openmolspec.solution_shifts import solvent_id

    record = result["records"][0]
    smiles, nucleus = record["smiles"], record["nucleus"]
    if config["nucleus"] != nucleus:
        raise ValueError("Wrong nucleus")
    sites = sorted(record["sites"], key=lambda s: s["atom_indices"][0])
    # The carbon peak-set calibration uses the solvent-agnostic five-fold base.
    sid = solvent_id(solvent) if nucleus == "1H" else 0
    shifts = net.predict(smiles, nucleus, sid)
    sites = combine_sites(sites, shifts, config["weight"])
    peaks = merge_peaks(sites, config["gap"])
    sites, peaks, total = _annotate_nmr_integrals(smiles, nucleus, sites, peaks)
    record = dict(
        record,
        sites=sites,
        peaks=peaks,
        prediction_ppm=[p["shift_ppm"] for p in peaks],
        atom_indices=[p["atom_indices"] for p in peaks],
    )
    if total is not None:
        record.update(total_protons=total, integrals=[p["integral"] for p in peaks])
    return dict(
        result,
        records=[record],
        model=result["model"] + " + MindSpec graph ensemble",
        base_checkpoint_sha256=result["checkpoint_sha256"],
    )
