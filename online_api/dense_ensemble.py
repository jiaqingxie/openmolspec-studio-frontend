"""Compact neural ensembles operating on the same molecular features as the trees."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import torch
from torch import nn

from online_api.forward_ensemble import blend


def network(width, outputs, hidden, dropout):
    def block(d_in, d_out):
        return nn.Sequential(
            nn.Linear(d_in, d_out),
            nn.BatchNorm1d(d_out),
            nn.SiLU(),
            nn.Dropout(dropout),
        )

    return nn.Sequential(
        block(width, hidden),
        block(hidden, hidden),
        block(hidden, hidden // 2),
        nn.Linear(hidden // 2, outputs),
    )


def inputs(x, center, scale, binary):
    fp = x[:, :2048]
    fp = fp.clamp(max=1) if binary else fp.sqrt()
    return torch.cat([fp, ((x[:, 2048:] - center) / scale).clamp(-5, 5)], dim=1)


def restore(task, scores, mean, sigma):
    if task == "ir":
        return scores.sigmoid()
    pred = scores * sigma + mean
    if task == "rt":
        return pred.clamp(0, 4.2).expm1()
    if task == "j":
        return pred.clamp(0.2, 22).sort(dim=-1).values
    return pred.clamp(180, 950)


class Ensemble:
    def __init__(self, directory: Path):
        self.config = json.loads((directory / "ensemble.json").read_text())
        self.task = self.config["task"]
        self.models = []
        for spec in self.config["components"]:
            state = torch.load(
                directory / spec["file"], weights_only=True, map_location="cpu"
            )
            net = network(state["width"], state["outputs"], state["hidden"], 0.0)
            net.load_state_dict(state["net"])
            self.models.append((net.eval(), state))

    @torch.inference_mode()
    def raw(self, x):
        data = torch.as_tensor(x, dtype=torch.float32)
        outputs = []
        for model, state in self.models:
            scores = model(
                inputs(data, state["center"], state["scale"], state["binary"])
            )
            outputs.append(
                restore(self.task, scores, state["mean"], state["sigma"]).numpy()
            )
        return np.mean(outputs, axis=0)

    def predict(self, x, reference):
        out = self.raw(x)
        w = self.config["weight"]
        if self.task == "ir":
            return w * out + (1 - w) * reference
        return blend(self.task, [reference, out], [1 - w, w])
