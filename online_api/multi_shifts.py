"""Atom-resolved multi-environment model for solution NMR."""

from __future__ import annotations
from collections import Counter
import numpy as np
from rdkit import Chem
from openmolspec.solution_shifts import analyte

ELEMENTS = (5, 6, 7, 8, 9, 14, 15, 16, 17, 35, 53)


def features(smi, nuc, sol, groups, prior):
    mol, _ = analyte(smi, nuc)
    atoms = list(mol.GetAtoms())
    dist = Chem.GetDistanceMatrix(mol)
    roots = [g[0] for g in groups]
    all_sites = [i for g in groups for i in g]
    if len(roots) < 2 or prior.shape != (4, len(roots)):
        raise ValueError("Multiple environments and four site predictions required")
    symbols = np.array([a.GetAtomicNum() for a in atoms])
    hydrogens = np.array([a.GetTotalNumHs() for a in atoms])
    aromatic = np.array([int(a.GetIsAromatic()) for a in atoms])
    charge = np.array([a.GetFormalCharge() for a in atoms])
    degree = np.array([a.GetDegree() for a in atoms])
    ring = np.array([int(a.IsInRing()) for a in atoms])
    hybrid = np.array([int(a.GetHybridization()) for a in atoms])

    def desc(i):
        return [
            symbols[i],
            hydrogens[i],
            aromatic[i],
            charge[i],
            degree[i],
            ring[i],
            hybrid[i],
        ]

    x = []
    means = prior[1:].mean(0)
    for j, root in enumerate(roots):
        if atoms[root].GetSymbol() != nuc.lstrip("0123456789"):
            raise ValueError("Incorrect nucleus")
        z = prior[:, j]
        d = dist[root]
        others = [r for a, g in enumerate(groups) if a != j for r in g]
        nearest = min(d[others])
        neigh = np.argmin(
            [min(d[g]) if i != j else np.inf for i, g in enumerate(groups)]
        )
        v = [
            sol,
            len(roots),
            len(all_sites),
            len(groups[j]),
            len(atoms),
            np.sum(aromatic),
            np.sum(charge),
            nearest,
            max(d[others]),
            np.mean(d[others]),
        ]
        v.extend(z)
        v.extend(
            [
                means[j],
                means[j] - z[0],
                np.std(z[1:]),
                np.ptp(z),
                means[neigh],
                means[j] - means[neigh],
                means.min(),
                means.max(),
                np.ptp(means),
                np.mean(means),
                np.std(means),
                np.sum(means < means[j]),
            ]
        )
        v.extend(desc(root))
        nb = [
            desc(a.GetIdx())
            + [mol.GetBondBetweenAtoms(root, a.GetIdx()).GetBondTypeAsDouble()]
            for a in atoms[root].GetNeighbors()
        ]
        for q in (sorted(nb, reverse=True) + [[0] * 8] * 4)[:4]:
            v.extend(q)
        for h in range(1, 7):
            members = np.where(d == h)[0]
            count = Counter(symbols[members])
            v.extend(count[n] for n in ELEMENTS)
            v.extend(
                [
                    len(members),
                    int(sum(aromatic[members])),
                    int(sum(charge[members])),
                    int(sum(hydrogens[members])),
                    int(sum(ring[members])),
                ]
            )
        x.append(v)
    return np.array(x, dtype=np.float32)


def prior_ppm(p):
    return 0.2 * p[0] + 0.8 * p[1:].mean(axis=0)
