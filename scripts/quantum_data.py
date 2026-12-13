"""Derive features and labels directly from the two local quantum datasets."""

from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import sqlite3
from collections import Counter

import numpy as np
from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold
from scipy import sparse

from online_api.forward_features import features
from scripts.precision_data import WORK

DATA = WORK.parents[3] / "data"
QDIR = DATA / "qm9s/qm9s_csv"
DEST = WORK / "quantum"
GRID = np.linspace(2, 12, 101, dtype=np.float32)
BOHR3 = 0.14818471


def read_qm9s(key):
    with (QDIR / (key + ".csv")).open() as stream:
        next(stream)
        rows = [next(stream).strip().split(",")[1:] for _ in range(10)]
    smiles = rows[0][2]
    energy = np.array(rows[8][:10], dtype=np.float32)
    transitions = np.array(rows[9][:30], dtype=np.float32).reshape(10, 3)
    oscillator = 2 / 3 * (energy / 27.211386) * (transitions * transitions).sum(1)
    profile = (
        oscillator[None, :]
        * np.exp(-0.5 * ((GRID[:, None] - energy[None, :]) / 0.35) ** 2)
    ).sum(1)
    mu = np.linalg.norm(np.asarray(rows[3][:3], dtype=np.float64))
    pol = np.mean([float(rows[6][i]) for i in (0, 2, 5)]) * BOHR3
    if profile.max() <= 1.0e-6:
        return
    return smiles, mu, pol, profile


def process(row):
    source, k, value = row
    if source == "qm9s":
        try:
            data = read_qm9s(k)
        except (ValueError, IndexError, StopIteration, FileNotFoundError):
            return "malformed"
        if not data:
            return "empty"
        smi, mu, alpha, profile = data
    else:
        smi, mu, alpha = value
        profile = []
        if mu is None or alpha is None:
            return "missing"
        alpha *= BOHR3
    if not smi or "." in smi:
        return "multicomponent"
    mol = Chem.MolFromSmiles(smi)
    if not mol or not 2 <= mol.GetNumHeavyAtoms() <= 100:
        return "invalid"
    key = Chem.MolToInchiKey(mol).split("-")[0]
    if not key or not (0 <= mu <= 60 and 0.1 <= alpha <= 500):
        return "invalid"
    canonical = Chem.MolToSmiles(mol)
    scaffold = (
        MurckoScaffold.MurckoScaffoldSmiles(mol=mol, includeChirality=False)
        or canonical
    )
    if source == "qm9s":
        h = (
            int(
                hashlib.sha256(("v7_qm9s_uv_exact:" + scaffold).encode()).hexdigest()[
                    :8
                ],
                16,
            )
            / 0xFFFFFFFF
        )
        split = "test" if h < 0.15 else ("val" if h < 0.25 else "train")
    else:
        h = (
            int(hashlib.sha256(("raman-v1:" + scaffold).encode()).hexdigest()[:8], 16)
            / 0xFFFFFFFF
        )
        split = "test" if h < 0.12 else ("val" if h < 0.22 else "train")
    fp, desc = features("j", dict(smiles=canonical))
    return (key, canonical, scaffold, split, k), (mu, alpha), profile, fp, desc


def stream(source):
    if source == "qm9s":
        with (DATA / "qm9s/mapping.txt").open() as f:
            for line in f:
                yield source, line.split()[0], None
    else:
        for part in [1, 2]:
            path = DATA / f"Raman-ChEMBL-part{part}.db"
            with sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True) as db:
                for idx, smiles, dip, pol in db.execute(
                    "select id,smiles,dtotal,isotropic_pol from molecule order by id"
                ):
                    yield source, f"{part}_{idx}", (smiles, dip, pol)


def prepare(source, workers):
    RDLogger.DisableLog("rdApp.*")
    DEST.mkdir(exist_ok=True, parents=True)
    stats, seen = Counter(), set()
    chunks, ids, targets, profiles, batch = [], [], [], [], []

    def flush():
        if batch:
            fp, desc = zip(*batch)
            chunks.append(sparse.csr_matrix(np.hstack([fp, desc]), dtype=np.float32))
            batch.clear()

    with mp.get_context("fork").Pool(workers) as pool:
        for result in pool.imap(process, stream(source), chunksize=128):
            if isinstance(result, str):
                stats[result] += 1
                continue
            meta, target, profile, fp, desc = result
            if meta[0] in seen:
                stats["duplicate"] += 1
                continue
            seen.add(meta[0])
            stats[meta[3]] += 1
            ids.append(meta)
            targets.append(target)
            if len(profile):
                profiles.append(profile)
            batch.append((fp, desc))
            if len(batch) >= 4096:
                flush()
                if len(ids) % 20480 == 0:
                    print(source, len(ids), flush=True)
    flush()
    fields = dict(zip(["ik14", "smiles", "scaffold", "split", "id"], zip(*ids)))
    if source == "qm9s":
        with np.load(WORK / "qm9s_reference.npz") as ref:
            # The legacy corpus retained multiple tautomers per connectivity,
            # assigning all of them to the first tautomer's split. Quarantine
            # entire conflicting scaffolds from every partition.
            ref_keys, ref_smiles, ref_split = ref["ik14"], ref["smiles"], ref["splits"]
            table = dict(zip(ref_keys, ref_split))
            alias = set()
            for key, count in Counter(ref_keys).items():
                if count > 1:
                    alias.add(key)
            conflicts = set()
            for key, smi, role in zip(ref_keys, ref_smiles, ref_split):
                mol = Chem.MolFromSmiles(smi)
                sc = (
                    MurckoScaffold.MurckoScaffoldSmiles(mol=mol, includeChirality=False)
                    or smi
                )
                h = (
                    int(
                        hashlib.sha256(("v7_qm9s_uv_exact:" + sc).encode()).hexdigest()[
                            :8
                        ],
                        16,
                    )
                    / 0xFFFFFFFF
                )
                expected = "test" if h < 0.15 else ("val" if h < 0.25 else "train")
                if expected != role:
                    conflicts.add(sc)
            for key, _, sc, split, _ in ids:
                if key in table and table[key] != split:
                    conflicts.add(sc)
            quarantine = np.asarray(
                [sc in conflicts or k in alias for k, _, sc, _, _ in ids]
            )
            split = np.asarray(fields["split"], dtype="U10")
            split[quarantine] = "excluded"
            fields["split"] = split
            lookup = {(k, s): i for i, (k, s) in enumerate(zip(ref_keys, ref_smiles))}
            pairs = [
                (i, lookup[(k, s)])
                for i, (k, s, _, _, _) in enumerate(ids)
                if (k, s) in lookup and not quarantine[i]
            ]
            a, b = map(np.asarray, zip(*pairs))
            if not np.array_equal(split[a], ref_split[b]):
                raise ValueError("Split mismatch on retained keys")
            match = np.isclose(
                np.stack(profiles)[a], ref["spectra"][b], rtol=1e-4, atol=1e-6
            ).all(axis=1)
            print(
                "exact spectra",
                int(match.sum()),
                len(a),
                "conflicting scaffolds",
                len(conflicts),
                flush=True,
            )
            if match.sum() < 15000:
                raise ValueError("UV reference reconstruction failed")
            stats.update(
                {
                    "excluded": int(quarantine.sum()),
                    "matched": int(match.sum()),
                    "conflicting_scaffolds": len(conflicts),
                }
            )
            for part in ("train", "test", "val"):
                stats[part] = int((split == part).sum())
            fields["reference"] = np.isin(fields["ik14"], ref_keys)
            fields["exact"] = np.isin(np.arange(len(ids)), a[match])
    print(source, stats, flush=True)
    sparse.save_npz(DEST / (source + "_x.npz"), sparse.vstack(chunks, format="csr"))
    np.savez_compressed(
        DEST / (source + ".npz"),
        **fields,
        properties=np.asarray(targets, np.float32),
        profiles=np.asarray(profiles, np.float32),
    )
    (DEST / (source + ".json")).write_text(json.dumps(stats, indent=2) + "\n")
