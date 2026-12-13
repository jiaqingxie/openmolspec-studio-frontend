"""Build disjoint feature matrices. No held-out rows in training artifacts."""

from __future__ import annotations

import json
import multiprocessing as mp
from collections import Counter
from functools import partial
from pathlib import Path

import numpy as np
from rdkit import RDLogger
from scipy import sparse

from online_api.forward_features import features
from scripts.forward_benchmark_data import DATA, ROOT, target

WORK = ROOT / ".runtime/precision"
GRID = np.arange(400, 4001, 5)
STEMS = {"rt": "wj_hplc_rt", "j": "wj_1H_j", "ir": "wj_exp_ir"}


def rows(task, extra, splits):
    owners = {"ik14": {}, "scaffold": {}}
    for domain, path in enumerate([DATA / (STEMS[task] + ".jsonl"), extra]):
        with Path(path).open() as stream:
            for line in stream:
                row = json.loads(line)
                if domain and row["task"] != task:
                    continue
                for k, mapping in owners.items():
                    val = row[k]
                    if mapping.setdefault(val, (domain, row["split"])) != (
                        domain,
                        row["split"],
                    ):
                        raise ValueError(f"Overlap {k} / {task} / {val}")
                if row["split"] in splits:
                    yield task, row, domain


def example(item, detailed=False):
    task, row, domain = item
    if task == "ir":
        peaks = [float(p) for p in row["peaks_cm1"] if 400 <= float(p) <= 4000]
        if not peaks:
            return
        y = np.zeros(50, dtype=np.float32)
        y[: min(len(peaks), 50)] = sorted(peaks)[:50]
    else:
        y = target(task, row)
        if y is None:
            return
    fp, desc = features("j" if task == "ir" else task, row)
    if detailed and task == "rt":
        from online_api.hplc_features import method_features

        tags, method = method_features(row)
        desc = np.concatenate((desc, method, tags))
    return fp, desc, y, row["split"], row["ik14"], domain


def build(task, extra, folder, workers, splits=("train", "val"), detailed=False):
    RDLogger.DisableLog("rdApp.*")
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / task
    mats, labels, meta, chunk = [], [], [], []

    def flush():
        if chunk:
            fp, desc, y, split, ids, domain = zip(*chunk)
            mats.append(sparse.csr_matrix(np.hstack([fp, desc]), dtype=np.float32))
            labels.append(np.array(y, dtype=np.float32))
            meta.extend(zip(ids, split, domain))
            chunk.clear()

    with mp.get_context("fork").Pool(workers) as pool:
        for rec in pool.imap(
            partial(example, detailed=detailed),
            rows(task, extra, splits),
            chunksize=128,
        ):
            if rec:
                chunk.append(rec)
            if len(chunk) == 4096:
                flush()
                if len(meta) % 20480 == 0:
                    print(task, len(meta), flush=True)
        flush()
    ids, split, domain = zip(*meta)
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate structure")
    sparse.save_npz(str(path) + "_x.npz", sparse.vstack(mats, format="csr"))
    np.savez_compressed(
        str(path) + "_ids.npz",
        ik14=ids,
        split=split,
        domain=domain,
        y=np.vstack(labels),
    )
    print(task, Counter(zip(split, domain)), flush=True)
