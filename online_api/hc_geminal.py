"""Estimate the chemical shift separation of a methylene proton pair."""

import numpy as np


def describe(mol, site, solvent, c, h, gap):
    a = mol.GetAtomWithIdx(int(site))
    if a.GetAtomicNum() != 6 or a.GetTotalNumHs() != 2:
        raise ValueError("Not a methylene")
    seen = {int(site)}
    frontier = [a]
    features = [
        solvent,
        c,
        h,
        abs(gap),
        mol.GetNumHeavyAtoms(),
        int(a.GetHybridization()),
        int(a.IsInRing()),
        int(a.GetIsAromatic()),
        a.GetDegree(),
        sum(bool(b.GetChiralTag()) for b in mol.GetAtoms()),
    ]
    features.extend(int(a.IsInRingSize(k)) for k in range(3, 9))
    for _ in range(4):
        layer = {
            b.GetIdx(): b
            for current in frontier
            for b in current.GetNeighbors()
            if b.GetIdx() not in seen
        }
        frontier = list(layer.values())
        seen.update(layer)
        features.extend(
            [
                len(frontier),
                sum(b.GetAtomicNum() != 6 for b in frontier),
                sum(b.GetAtomicNum() == 8 for b in frontier),
                sum(b.GetIsAromatic() for b in frontier),
                sum(b.IsInRing() for b in frontier),
                sum(bool(b.GetChiralTag()) for b in frontier),
                sum(b.GetTotalNumHs() for b in frontier),
                sum(b.GetDegree() > 2 for b in frontier),
                sum(int(b.GetHybridization()) == 3 for b in frontier),
            ]
        )
    return features


def tree_predict(trees, x):
    vals = []
    for row in x:
        y = 0.0
        for t in trees:
            node = t
            while "leaf_value" not in node:
                node = (
                    node["left_child"]
                    if row[node["split_feature"]] <= node["threshold"]
                    else node["right_child"]
                )
            y += node["leaf_value"]
        vals.append(y)
    return np.array(vals)


from functools import lru_cache
import hashlib, json
from pathlib import Path

SHA = "f1118d213963b4eae78cdf035ee335242b0263e4d1752704f3676c5bc4e03c6d"


@lru_cache(1)
def trees():
    data = (
        Path(__file__).resolve().parents[1]
        / ".runtime/precision/hc2/geminal/regression.json"
    ).read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("Geminal model checksum mismatch")
    return json.loads(data)


def positions(smiles, solvent, base, xy):
    from rdkit import Chem
    from openmolspec_bench.transpeaknet import SOLVENT_CLASS

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError("Invalid SMILES")
    out = np.asarray(xy, dtype=np.float64).copy()
    ids = np.array([p["carbon_atom_index"] for p in base])
    locs = []
    x = []
    for i in sorted(set(ids)):
        ix = np.flatnonzero(ids == i)
        if len(ix) == 1:
            continue
        if len(ix) != 2:
            raise ValueError("Unexpected HSQC multiplicity")
        pair = np.array([base[k]["ppm"] for k in ix])
        c, h = pair.mean(0)
        d = pair[1, 1] - pair[0, 1]
        x.append(describe(mol, int(i), SOLVENT_CLASS[solvent], c, h, abs(d)))
        locs.append((ix, np.sign(d)))
    if locs:
        gaps = np.clip(tree_predict(trees(), x), 0.03, 1.5)
        for (ix, sign), gap in zip(locs, gaps, strict=True):
            out[ix, 1] = out[ix, 1].mean() + np.array([-0.5, 0.5]) * sign * gap
        if not np.isfinite(out).all():
            raise ValueError("Invalid HSQC coordinates")
    return out, len(locs)


def dispatch(req, handler):
    from online_api import precision
    from online_api.hc_service import version
    from openmolspec_bench.transpeaknet import assign_peaks

    args = {
        k: v
        for k, v in req.items()
        if k not in ("prediction_profile", "prediction_revision")
    }
    base = handler(args)
    prev = precision.dispatch(
        "nmr.hsqc.transpeaknet",
        dict(
            args, prediction_profile="precision", prediction_revision=precision.REVISION
        ),
        lambda _: base,
    )
    if prev.get("prediction_fallback"):
        return prev
    if req.get("prediction_revision") != version():
        return dict(prev, prediction_fallback="candidate_revision_mismatch")
    try:
        peaks = prev["hsqc_predicted"]
        ids = [p["carbon_atom_index"] for p in peaks]
        if ids != [p["carbon_atom_index"] for p in base["hsqc_predicted"]]:
            raise ValueError("HSQC indices changed")
        out, n = positions(
            prev["smiles"],
            prev["solvent"],
            base["hsqc_predicted"],
            [p["ppm"] for p in peaks],
        )
        matches, unmatched = [], []
        if prev["hsqc_measured"]:
            matches, unmatched = assign_peaks(
                np.asarray(prev["hsqc_measured"]), out, ids
            )
        return dict(
            prev,
            prediction_profile="hc2",
            prediction_revision=version(),
            model=prev["model"] + (" + MindSpec CH2" if n else ""),
            geminal_sha256=SHA if n else None,
            geminal_sites=n,
            hsqc_predicted=[
                dict(p, ppm=pair.tolist()) for p, pair in zip(peaks, out, strict=True)
            ],
            hsqc_assignments=matches,
            unmatched_peak_indices=unmatched,
        )
    except (ValueError, RuntimeError, OSError, IndexError, KeyError, TypeError) as exc:
        return dict(prev, prediction_fallback="geminal_" + type(exc).__name__)
