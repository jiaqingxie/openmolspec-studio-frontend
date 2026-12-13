"""Structure and supplied experimental conditions for the WanJuan challengers."""
from __future__ import annotations

from collections import Counter
import re

import numpy as np
from rdkit import Chem
from rdkit.Chem import Descriptors, rdFingerprintGenerator, rdMolDescriptors

FP = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
SOLVENTS = (
    ("meoh", "ch3oh", "methanol"), ("etoh", "ethanol", "c2h5oh"),
    ("ch2cl2", "dcm", "dichloromethane"), ("chcl3", "chloroform"),
    ("h2o", "water"), ("ch3cn", "mecn", "acn", "acetonitrile"),
    ("thf", "tetrahydrofuran"), ("dmso",), ("dmf",), ("toluene",), ("hexane",),
)


def conditions(task, row):
    if task == "j":
        return []
    if task == "uv":
        solvent = (row.get("solvent") or "").strip().lower()
        return [not solvent] + [solvent in names for names in SOLVENTS]
    col = (row.get("column") or "").strip().lower().replace("c-", "c")
    phase = (row.get("mobile_phase") or "").strip().lower()
    return [
        not col, not phase, "c18" in col or "ods" in col, "c8" in col, "chiral" in col,
        "phenyl" in col, "waters" in col, "symmetry" in col, "hilic" in col,
        *[any(w in phase for w in names) for names in SOLVENTS],
        "formic" in phase or "hcooh" in phase, "tfa" in phase or "trifluoro" in phase,
        "ammonium" in phase, "buffer" in phase, "gradient" in phase,
        bool(re.search(r"\bph\s*\d", phase)), "%" in phase, "ipa" in phase,
    ]


def conjugation(mol):
    # Size and heteroatom content of the largest connected conjugated system.
    graph = {}
    for bond in mol.GetBonds():
        if bond.GetIsConjugated():
            a, b = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
            graph.setdefault(a, set()).add(b)
            graph.setdefault(b, set()).add(a)
    groups = []
    while graph:
        stack, seen = [next(iter(graph))], set()
        while stack:
            i = stack.pop()
            if i not in seen:
                seen.add(i)
                stack.extend(graph.pop(i))
        groups.append((len(seen), sum(mol.GetAtomWithIdx(i).GetAtomicNum() != 6 for i in seen)))
    groups.sort(reverse=True)
    return [len(groups), sum(n for n, _ in groups), *max(groups, default=(0, 0)),
            groups[1][0] if len(groups) > 1 else 0]


def coupling(mol):
    counts = Counter()
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() != 6 or not atom.GetTotalNumHs():
            continue
        n = atom.GetTotalNumHs()
        counts["CH", n] += 1
        counts["arH"] += int(atom.GetIsAromatic())
        for bond in atom.GetBonds():
            other = bond.GetOtherAtom(atom)
            if other.GetAtomicNum() != 6 or not other.GetTotalNumHs():
                continue
            if atom.GetIdx() > other.GetIdx():
                continue
            counts["pairs"] += 1
            counts["ring"] += int(bond.IsInRing())
            counts["ortho"] += int(bond.GetIsAromatic())
            counts["double"] += int(bond.GetBondTypeAsDouble() == 2)
            counts["stereo"] += int(bool(bond.GetStereo()))
            counts[tuple(sorted((n, other.GetTotalNumHs())))] += 1
    return [counts[k] for k in (("CH", 1), ("CH", 2), ("CH", 3), "arH", "pairs", "ring",
                                "ortho", "double", "stereo", (1, 1), (1, 2), (1, 3), (2, 2), (2, 3))]


def features(task, row):
    mol = Chem.MolFromSmiles(row["smiles"].strip())
    if mol is None:
        raise ValueError("Invalid molecular structure")
    atoms = Counter(a.GetAtomicNum() for a in mol.GetAtoms())
    bonds = Counter(b.GetBondTypeAsDouble() for b in mol.GetBonds())
    extra = [
        Descriptors.MolWt(mol), Descriptors.MolLogP(mol), Descriptors.MolMR(mol),
        Descriptors.TPSA(mol), Descriptors.NumHDonors(mol), Descriptors.NumHAcceptors(mol),
        Descriptors.NumRotatableBonds(mol), Descriptors.RingCount(mol),
        Descriptors.NumAromaticRings(mol), rdMolDescriptors.CalcFractionCSP3(mol),
        mol.GetNumHeavyAtoms(), Chem.GetFormalCharge(mol),
        *[atoms[z] for z in (6, 7, 8, 9, 15, 16, 17, 35, 53)],
        *[bonds[k] for k in (1, 1.5, 2, 3)],
        *conjugation(mol), *conditions(task, row),
    ]
    if task == "j":
        extra.extend(coupling(mol))
    return FP.GetCountFingerprintAsNumPy(mol).clip(0, 255).astype(np.uint8), np.array(extra, np.float32)
