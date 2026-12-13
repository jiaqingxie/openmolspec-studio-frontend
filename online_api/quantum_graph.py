"""Molecular graph encoder with jointly fitted property and absorption heads."""

from __future__ import annotations

import numpy as np
import torch
from rdkit import Chem
from torch import nn

from online_api.hc_ensemble import graph
from openmolspec.phosphorus_gnn import ATOM_DIMS, BOND_DIM


def encode(smiles):
    return graph(Chem.MolFromSmiles(str(smiles)))


def pack(graphs, device):
    n = np.array([len(a) for a, b in graphs])
    start = np.cumsum(n) - n
    nodes = np.vstack([a for a, b in graphs])
    edges = np.vstack([b + [s, s, 0] for s, (_, b) in zip(start, graphs)])
    owners = np.repeat(np.arange(len(graphs)), n)
    return tuple(
        torch.as_tensor(v, dtype=torch.long, device=device)
        for v in (nodes, edges, owners)
    )


class QuantumGraph(nn.Module):
    def __init__(self, width, depth, outputs):
        super().__init__()
        self.atom = nn.Embedding(sum(ATOM_DIMS), width)
        self.register_buffer("offsets", torch.tensor(np.cumsum([0, *ATOM_DIMS[:-1]])))
        self.bond = nn.ModuleList(
            nn.Embedding(BOND_DIM, 2 * width) for _ in range(depth)
        )
        self.blocks = nn.ModuleList(
            nn.Sequential(
                nn.Linear(2 * width, width),
                nn.SiLU(),
                nn.Linear(width, width),
                nn.LayerNorm(width),
            )
            for _ in range(depth)
        )
        self.pool = nn.Sequential(
            nn.LayerNorm(width), nn.Linear(width, width), nn.SiLU()
        )
        self.head = nn.Sequential(
            nn.Linear(width + 44, width * 2),
            nn.SiLU(),
            nn.Dropout(0.08),
            nn.Linear(2 * width, width),
            nn.SiLU(),
            nn.Linear(width, outputs),
        )

    def forward(self, nodes, edges, owners, x):
        h = self.atom(nodes + self.offsets).sum(1) / 3.0
        s, t, k = edges.unbind(1)
        for embedding, block in zip(self.bond, self.blocks):
            gates, bias = embedding(k).chunk(2, -1)
            messages = gates.sigmoid() * h[s] + bias
            h = h + block(
                torch.cat((h, torch.zeros_like(h).index_add_(0, t, messages)), 1)
            )
        summed = h.new_zeros((len(x), h.size(-1))).index_add_(0, owners, self.pool(h))
        return self.head(torch.cat((summed / 4.0, x), 1))


def decode(scores, desc, center, scale, ref):
    props = scores[:, :2] * scale + center
    pol = props[:, 1:2] + desc[:, :25] @ ref
    return torch.cat(
        [props[:, :1].clamp(min=0), pol.clamp(min=0.1), scores[:, 2:].sigmoid()], dim=1
    )


class GraphEnsemble:
    def __init__(self, folder, components):
        self.models = []
        for c in components:
            params = torch.load(
                folder / c["file"], map_location="cpu", weights_only=True
            )
            model = QuantumGraph(*params["args"])
            model.load_state_dict(params["state"])
            self.models.append((model.eval(), params))

    @torch.inference_mode()
    def predict(self, smiles, desc):
        graphs = pack([encode(s) for s in smiles], "cpu")
        d = torch.as_tensor(desc, dtype=torch.float32)
        preds = []
        for model, p in self.models:
            scores = model(*graphs, ((d - p["mean"]) / p["std"]).clamp(-5, 5))
            preds.append(decode(scores, d, p["center"], p["scale"], p["ref"]))
        return torch.stack(preds).mean(0).numpy()
