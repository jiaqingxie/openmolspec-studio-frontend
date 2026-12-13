"""Residual shift networks calibrated against deployed single-environment models."""

from __future__ import annotations

import torch

from online_api.hc_ensemble import ShiftNetwork, graph
from openmolspec.solution_shifts import analyte, solvent_id


class SolutionEnsemble:
    def __init__(self, folder, spec):
        self.nucleus = spec["nucleus"]
        self.weight = spec["weight"]
        self.models = []
        for c in spec["components"]:
            state = torch.load(
                folder / c["file"], weights_only=True, map_location="cpu"
            )
            model = ShiftNetwork(state["width"], state["depth"])
            model.load_state_dict(state["net"])
            self.models.append((model.eval(), state["scale"], state["center"]))

    @torch.inference_mode()
    def revise(self, base):
        rec = base["records"][0]
        if rec["nucleus"] != self.nucleus:
            raise ValueError("Invalid solution nucleus")
        if len(rec["environments"]) != 1:
            return dict(
                base,
                prediction_profile="baseline",
                prediction_fallback="multiple_environments",
            )
        mol, indices = analyte(rec["smiles"], self.nucleus)
        env = rec["environments"][0]
        root = indices.index(env["atom_indices"][0])
        a, b = graph(mol)
        inputs = (
            torch.as_tensor(a),
            torch.as_tensor(b),
            torch.tensor([root]),
            torch.tensor([solvent_id(rec.get("solvent"))]),
        )
        values = torch.stack(
            [
                model(*inputs)[:, 0] * scale + center
                for model, scale, center in self.models
            ]
        )
        pred = (1 - self.weight) * env["prediction_ppm"] + self.weight * float(
            values.mean()
        )
        result = dict(
            rec,
            prediction_ppm=[pred] * len(rec["atom_indices"]),
            environments=[dict(env, prediction_ppm=pred)],
        )
        return dict(
            base,
            records=[result],
            base_checkpoint_sha256=base["checkpoint_sha256"],
            model="MindSpec " + self.nucleus + " · solution shift ensemble",
        )
