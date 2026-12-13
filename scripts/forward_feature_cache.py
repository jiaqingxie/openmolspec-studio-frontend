"""Build sparse features without collecting a dense fingerprint matrix."""
import numpy as np
from rdkit import RDLogger
from scipy import sparse

from online_api import forward_features as ff
from scripts.forward_benchmark_data import DATA, OUT, TASKS, digest, records
from pathlib import Path


def build(task):
    RDLogger.DisableLog("rdApp.*")
    rows = records(task)
    chunks = []
    for start in range(0, len(rows), 512):
        fp, props = zip(*(ff.features(task, row) for row, _ in rows[start:start+512]))
        chunks.append(sparse.csr_matrix(np.hstack([fp, props]), dtype=np.float32))
        if start % 5120 == 0:
            print(task, start, flush=True)
    x = sparse.vstack(chunks)
    sparse.save_npz(OUT / f"{task}_x.npz", x)
    np.savez_compressed(OUT / f"{task}_ids.npz", ik14=[r["ik14"] for r, _ in rows],
                        missing=[int(not r.get("column"))+int(not r.get("mobile_phase")) for r, _ in rows],
                        solvent=[bool(r.get("solvent")) for r, _ in rows],
                        data_sha256=digest(DATA / (TASKS[task][0] + ".jsonl")),
                        features_sha256=digest(Path(ff.__file__)))
    print(task, x.shape, x.nnz, flush=True)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for key in TASKS:
        build(key)
