"""Molecule-aware mini-batches and exact set loss for unequal-size NMR peak lists."""

import numpy as np
import torch
from collections import Counter
from online_api.hc_ensemble import graph
from openmolspec.solution_shifts import analyte


def prepare_rows(rows, nuc):
    out = []
    counts = Counter(r[0] for r in rows)
    for key, smi, sc, sites, sol, y, _ in rows:
        mol, _ = analyte(smi, nuc)
        centers = [r[0] for r in sites]
        if len(y) != len(centers) or not centers:
            raise ValueError("Unequal cardinality")
        if not all(
            mol.GetAtomWithIdx(i).GetSymbol() == nuc.lstrip("0123456789")
            for i in centers
        ):
            raise ValueError("Target and molecular graph disagree")
        out.append((*graph(mol), centers, sol, sorted(y), 1.0 / counts[key]))
    return out


def make_batch(rows, device):
    a, b, idx, s, y, w = [], [], [], [], [], []
    width = max(len(r[2]) for r in rows)
    offset = 0
    loc = np.full((len(rows), width), -1, dtype=np.int64)
    for i, (atoms, edges, sites, sol, peaks, weight) in enumerate(rows):
        a.append(atoms)
        b.append(edges + [offset, offset, 0])
        n = len(sites)
        loc[i, :n] = np.arange(len(idx), len(idx) + n)
        idx.extend(j + offset for j in sites)
        s.extend([sol] * n)
        y.extend(peaks)
        w.extend([weight / n] * n)
        offset += len(atoms)
    inputs = tuple(
        torch.as_tensor(data, dtype=torch.long, device=device)
        for data in [np.vstack(a), np.vstack(b), idx, s]
    )
    return (
        inputs,
        torch.as_tensor(loc, device=device),
        torch.tensor(y, dtype=torch.float32, device=device),
        torch.tensor(w, dtype=torch.float32, device=device),
    )


def ordered(pred, idx):
    # Valid columns always come first, so flatten without a dynamic GPU mask.
    p = pred[idx.clamp_min(0)].masked_fill(idx < 0, torch.inf)
    sorted_values = p.sort(dim=1).values
    return torch.zeros_like(pred).scatter_add_(
        0, idx.flatten().clamp_min(0), sorted_values.masked_fill(idx < 0, 0.0).flatten()
    )


def predict(net, batch, center, scale):
    x, idx, y, w = batch
    return net(*x)[:, 0] * scale + center


def shifts(model, batches):
    with torch.inference_mode():
        return np.concatenate(
            [predict(*[model[0], b, model[1], model[2]]).cpu().numpy() for b in batches]
        )


def batches(parts, device, bs):
    return [make_batch(parts[i : i + bs], device) for i in range(0, len(parts), bs)]


def metrics(rows, x):
    keys, inv = np.unique([r[0] for r in rows], return_inverse=True)
    n = np.array([len(r[3]) for r in rows])
    if len(x) != n.sum() or not np.isfinite(x).all():
        raise ValueError("Invalid shifts")
    y = np.concatenate([r[5] for r in rows])
    # Sort by molecule first, then by predicted shift within each spectrum.
    i = np.repeat(np.arange(len(rows)), n)
    e = abs(np.asarray(x)[np.lexsort((x, i))] - y)
    loss = np.bincount(i, weights=e) / n
    return keys, np.bincount(inv, weights=loss) / np.bincount(inv)
