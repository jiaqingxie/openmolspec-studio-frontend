"""Molecular features for proton peak lists. Site indices are latent, not assignments."""

import numpy as np
from rdkit import Chem

from openmolspec.peak_learning import environments, estimate


def site_inputs(mol, weak):
    groups, codes, has_h, _ = environments(mol)
    keep = np.flatnonzero(has_h)
    if not len(keep):
        raise ValueError("No hydrogen-bearing atoms")
    codes = codes[keep]
    cfg = weak.config
    seed = estimate(codes, cfg["seed_tables"], cfg["center"])
    fitted = estimate(codes, cfg["tables"], cfg["center"], minimum=cfg["min_support"])
    confidence = np.array(
        [
            sum(
                cfg["tables"][i].get(int(v), [0, 0])[1] >= cfg["min_support"]
                for i, v in enumerate(row)
            )
            for row in codes
        ]
    )
    atoms = [mol.GetAtomWithIdx(groups[j][0]) for j in keep]
    counts = np.array([a.GetTotalNumHs(includeNeighbors=True) for a in atoms])
    features = np.array(
        [
            [
                a.GetAtomicNum() == 6,
                n == 2,
                n >= 3,
                a.GetIsAromatic(),
                a.IsInRing(),
                a.GetHybridization() == Chem.HybridizationType.SP2,
                a.GetDegree() / 4,
                a.GetFormalCharge(),
                np.log(len(groups[j])),
                a.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED,
                sum(b.GetAtomicNum() not in (1, 6) for b in a.GetNeighbors()),
                sum(
                    b.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED
                    for b in a.GetNeighbors()
                ),
            ]
            for a, j, n in zip(atoms, keep, counts)
        ],
        dtype=np.float32,
    )
    return (
        np.array([a.GetIdx() for a in atoms]),
        np.column_stack([fitted, seed, confidence, features]).astype(np.float32),
        codes[:, :4],
    )


def features(x, shifts, counts):
    # Use only frozen predictions and structural descriptors. Work on flat site arrays.
    graph = shifts.mean(1)
    fitted = x[:, 0]
    confidence = x[:, 2]
    blend = (confidence - 2).clip(0, 4) * 0.13
    anchor = graph + blend * (fitted - graph).clip(-0.5, 0.5)
    starts = np.r_[0, counts.cumsum()[:-1]]
    a = np.column_stack(
        [
            x[:, 3:],
            graph,
            shifts.std(1),
            fitted,
            x[:, 1],
            confidence,
            fitted - graph,
            x[:, 1] - graph,
            anchor,
        ]
    )
    summary = np.column_stack(
        [
            counts,
            np.add.reduceat(a[:, :12], starts, axis=0),
            np.minimum.reduceat(graph, starts),
            np.maximum.reduceat(graph, starts),
            np.add.reduceat(graph, starts) / counts,
            np.add.reduceat((x[:, 3] * x[:, 4]), starts),
            np.add.reduceat((x[:, 3] * x[:, 4] * (x[:, 11] == 0)), starts),
            np.add.reduceat((x[:, 3] * np.exp(x[:, 11])), starts),
        ]
    )
    index = np.repeat(np.arange(len(counts)), counts)
    order = np.lexsort((anchor, index))
    d = np.abs(np.diff(anchor[order]))
    d[index[order][1:] != index[order][:-1]] = 10
    neighbors = np.empty((len(x), 2), dtype=np.float32)
    neighbors[order, 0] = np.r_[10, d]
    neighbors[order, 1] = np.r_[d, 10]
    return (
        np.column_stack([a, summary[index], neighbors]).astype(np.float32),
        summary.astype(np.float32),
        anchor,
    )


def split_rows(array, counts):
    return np.split(array, np.cumsum(counts)[:-1])


def decode_sites(center, scores, spread, count):
    # Each site contributes up to two candidate resonances. A split pair straddles its center.
    first = scores[:, 0].clip(0.001, 0.999)
    second = np.minimum(scores[:, 1], first - 1e-5)
    order = np.argsort(-np.r_[first, second], kind="stable")[
        : max(1, int(np.rint(count)))
    ]
    active = order[order < len(first)]
    pairs = order[order >= len(first)] - len(first)
    peak = center.copy()
    peak[pairs] -= spread[pairs] / 2
    values = np.r_[peak[active], center[pairs] + spread[pairs] / 2]
    # Some collections list identical shifts more than once, even for a single environment.
    remaining = int(np.rint(count)) - len(values)
    if remaining > 0:
        repeated = np.resize(np.argsort(-second, kind="stable"), remaining)
        values = np.r_[values, center[repeated]]
    return np.sort(values)


def read_models(folder, spec):
    import lightgbm as lgb

    return {
        item["name"]: lgb.Booster(model_file=str(folder / item["file"]))
        for item in spec["components"]
    }


def signals(models, a, b, anchor, n):
    data = {
        name: model.predict(b if name == "count" else a, num_threads=1)
        for name, model in models.items()
    }
    values = np.column_stack(
        [
            anchor,
            data["primary"],
            data["secondary"],
            data["spread"].clip(0.01, 0.65),
            data["shift"].clip(-0.35, 0.35),
            a[:, 12],
            a[:, 14],
            a[:, 0],
            a[:, 1],
            a[:, 8],
        ]
    )
    return split_rows(values, n), n * np.exp(data["count"])


def prior_spectrum(previous, x, n):
    a, b, c, d = previous.outputs(x, n)
    w = previous.spec["positions"]
    q = previous.spec["counts"]
    return (1 - w) * a + w * c, (1 - q) * b + q * d


def spectrum(
    site,
    estimate,
    curve,
    prior_count,
    *,
    count_weight,
    shift_weight,
    spread_scale,
    curve_weight,
    graph_weight=0,
    size_scale=1.0,
    limit_pairs=False,
    exchange=1.0,
    small_mode="unchanged",
):
    from openmolspec.nmrgym_proton import resample

    center, primary, secondary, spread, residual, graph, weak, carbon, ch2, multiple = (
        site.T
    )
    center = (
        center * (1 - graph_weight) + graph * graph_weight + shift_weight * residual
    )
    raw_count = estimate * count_weight + prior_count * (1 - count_weight)
    primary = np.where(carbon > 0, primary, primary * exchange)
    secondary = np.where(carbon > 0, secondary, secondary * exchange)
    if len(site) <= 8 and small_mode != "unchanged":
        # Explicitly distinguish sparse spectra with few structurally possible peaks.
        valid = (carbon > 0) & ((ch2 > 0) | (multiple > 0))
        if small_mode == "single":
            valid = valid & False
        elif small_mode == "equivalent":
            valid = (carbon > 0) & (multiple > 0)
        if small_mode == "structural":
            raw_count = min(raw_count, len(site) + np.sum(valid & (secondary > 0.45)))
        secondary = np.where(valid, secondary, -1.0)
        raw_count = min(raw_count * size_scale, len(site) + valid.sum())
    elif limit_pairs:
        valid = (carbon > 0) & ((ch2 > 0) | (multiple > 0))
        secondary = np.where(valid, secondary, -1.0)
        raw_count = min(raw_count * size_scale, len(site) + valid.sum())
    else:
        raw_count = raw_count * size_scale
    peaks = decode_sites(
        center, np.column_stack([primary, secondary]), spread * spread_scale, raw_count
    )
    if curve_weight:
        prior = resample(curve, len(peaks))
        # A misaligned rank across a wide chemical shift gap is not a plausible extra site.
        delta = prior - peaks
        peaks = np.sort(
            peaks + curve_weight * delta * np.exp(-0.5 * (delta / 0.45) ** 2)
        )
    return peaks


class SiteProtons:
    def __init__(self, folder, spec, previous, hc):
        self.models = read_models(folder, spec)
        self.params = spec["params"]
        self.previous = previous
        self.hc = hc

    def predict(self, smiles):
        from openmolspec.nmrgym_proton import proton_features, FP_SIZE
        from online_api.hc_ensemble import graph, MEAN, SCALE
        import torch

        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            raise ValueError("Invalid SMILES")
        frozen = self.previous.base
        idx, inputs, _ = site_inputs(mol, frozen.weak)
        x, n = proton_features(mol, frozen.weak)
        atoms, edges = graph(mol)
        with torch.inference_mode():
            args = [torch.as_tensor(z) for z in (atoms, edges, idx, np.zeros_like(idx))]
            shifts = (
                torch.stack([net(*args)[:, 0] for net in self.hc.nets], 1) * SCALE[0]
                + MEAN[0]
            )
        rows = np.array([n])
        a, b, base = features(inputs, shifts.numpy(), rows)
        values, count = signals(self.models, a, b, base, rows)
        curve, prior = prior_spectrum(self.previous, x[None, :], rows)
        pred = spectrum(values[0], count[0], curve[0], prior[0], **self.params)
        return frozen.library.adjust(
            pred, x[:FP_SIZE], frozen.config["training_analogs"]
        ).tolist()
