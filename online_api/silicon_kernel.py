"""Local descriptors and robust kernel regression for single-environment Si NMR."""

from __future__ import annotations
from collections import Counter
import numpy as np
from rdkit import Chem
from scipy import sparse
from openmolspec.solution_shifts import analyte, site_features


def encode(smi, sol):
    mol, _ = analyte(smi, "29Si")
    sites = site_features(mol, "29Si")
    if len(sites) != 1:
        raise ValueError("Requires one distinct silicon environment")
    return encode_root(mol, sites[0][0][0], sol)


def encode_root(mol, root, sol):
    atoms = list(mol.GetAtoms())
    if atoms[root].GetAtomicNum() != 14:
        raise ValueError("Expected silicon center")
    dist = Chem.GetDistanceMatrix(mol)[root].astype(int)
    edges = [
        [
            (j.GetIdx(), str(mol.GetBondBetweenAtoms(i, j.GetIdx()).GetBondType()))
            for j in a.GetNeighbors()
        ]
        for i, a in enumerate(atoms)
    ]
    basic = [f"{a.GetAtomicNum()}/{a.GetFormalCharge()}" for a in atoms]
    types = [
        f"{basic[i]}/{a.GetTotalNumHs()}/{a.GetHybridization()}/{int(a.GetIsAromatic())}"
        for i, a in enumerate(atoms)
    ]
    env = [
        types[i] + str(sorted((bond, basic[j]) for j, bond in e))
        for i, e in enumerate(edges)
    ]
    shell, paths, detail = Counter(), Counter(), Counter()
    for i, d in enumerate(dist):
        if d > 6:
            continue
        weight = 0.60 ** int(d)
        a = atoms[i]
        for name, v, w in [
            ("e", basic[i], 1),
            ("t", types[i], 1),
            ("r", str(a.IsInRing()), 0.48),
            ("h", str(a.GetTotalNumHs()), 0.5),
        ]:
            shell[f"{name}:{d}:{v}"] += weight * w
        detail[f"{d}:{env[i]}"] += weight
        for r in range(3, 8):
            if a.IsInRingSize(r):
                shell[f"ring:{d}:{r}"] += weight

    def walk(path, seq, full):
        i = path[-1]
        if len(path) > 5:
            return
        for j, bond in edges[i]:
            if j in path:
                continue
            short = seq + bond + basic[j] + ":"
            extended = full + bond + types[j] + ":"
            weight = 0.56 ** (len(path) - 1)
            paths["a:" + short] += weight * 0.67
            paths["b:" + extended] += weight
            walk(path + (j,), short, extended)

    walk((root,), "", "")
    paths["root:" + types[root]] = 1.0
    paths["sol:" + str(sol)] = 0.11
    shell["sol:" + str(sol)] = 0.062
    detail["sol:" + str(sol)] = 0.07
    return shell, paths, detail


def matrix(features, vocab=None):
    if vocab is None:
        vocab = {
            k: i for i, k in enumerate(sorted({k for row in features for k in row}))
        }
    vals, indices, ptr, norms = [], [], [0], []
    for row in features:
        norms.append(sum(x * x for x in row.values()))
        for k, v in row.items():
            if k in vocab:
                vals.append(v)
                indices.append(vocab[k])
        ptr.append(len(vals))
    return (
        sparse.csr_matrix((vals, indices, ptr), shape=(len(features), len(vocab))),
        np.array(norms),
        vocab,
    )


def distances(a, na, b, nb):
    d = na[:, None] + nb[None, :] - 2 * (a @ b.T).toarray()
    return np.sqrt(np.maximum(d, 0.0) / (0.5 * (na[:, None] + nb[None, :])))


def affinity(blocks, kind, scale):
    if kind == "rbf":
        return sum(np.exp(-((scale * x) ** 2)) for x in blocks) / len(blocks)
    if kind == "laplace":
        return sum(np.exp(-scale * x) for x in blocks) / len(blocks)
    if kind == "joint":
        return np.exp(-scale * sum(blocks) / len(blocks))
    raise ValueError(kind)


class SiliconKernel:
    def __init__(self, folder, spec):
        self.spec = spec
        if spec["nucleus"] != "29Si" or spec["schema"] != 1:
            raise ValueError("Incompatible silicon model")
        with np.load(folder / spec["components"][0]["file"], allow_pickle=False) as f:
            self.coef = f["coefs"]
            train = [
                encode(str(s), int(sol)) for s, sol in zip(f["smiles"], f["solvents"])
            ]
        self.blocks = [matrix(feat) for feat in zip(*train)]
        if self.coef.shape != (len(spec["models"]), len(train)):
            raise ValueError("Kernel regression coefficients do not match")

    def predict(self, rows):
        return self.predict_encoded([encode(s, sol) for s, sol in rows])

    def predict_encoded(self, q):
        cross = []
        for features, (a, na, v) in zip(zip(*q), self.blocks):
            b, nb, _ = matrix(features, v)
            cross.append(distances(b, nb, a, na))
        values = []
        for c, m in zip(self.coef, self.spec["models"]):
            values.append(affinity(cross, m["kind"], m["scale"]) @ c + m["center"])
        out = np.mean(values, axis=0)
        if not np.isfinite(out).all():
            raise ValueError("Invalid silicon prediction")
        return out
