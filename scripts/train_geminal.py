"""Learn the expected separation of geminal H shifts from the paired silver-training set."""

import gzip, hashlib, json
import lightgbm as lgb
import numpy as np
from rdkit import Chem, RDLogger
from online_api.hc_geminal import describe, tree_predict
from scripts.hc_public_panels import ROOT, WORK, digest

SOURCE = ROOT / ".runtime/forward-tuning/hsqc-paired.jsonl.gz"
OUT = WORK / "geminal"
OUT.mkdir(exist_ok=True)


def data():
    assert (
        digest(SOURCE)
        == "0ab682f5ba9042be93d3375a767d7d1e24377e4bdd156cd5d3a9b66a5dfa5b61"
    )
    held = set()
    for group in ("val", "test", "external"):
        held.update(np.load(WORK.parent / "hc_2d" / ("hsqc_" + group + ".npz"))["ik14"])
    with gzip.open(ROOT / "results/hsqc_benchmarks/2dnmrgym.jsonl.gz", "rt") as f:
        held.update(r["connectivity"] for r in map(json.loads, f))
    x = []
    y = []
    keys = []
    splits = []
    unique = set()
    with gzip.open(SOURCE, "rt") as f:
        for j, (key, s, _, sol, ids, raw, truth) in enumerate(map(json.loads, f)):
            if key in held or (key, sol) in unique:
                continue
            mol = Chem.MolFromSmiles(s)
            if not mol or Chem.MolToInchiKey(mol)[:14] != key:
                continue
            unique.add((key, sol))
            val = (
                int(hashlib.sha256(("hsqc-cal-v1:" + key).encode()).hexdigest()[:8], 16)
                % 5
                == 0
            )
            for i, (c, h1, h2), (_, u, v) in zip(ids, raw, truth, strict=True):
                a = mol.GetAtomWithIdx(i)
                if a.GetAtomicNum() != 6 or a.GetTotalNumHs() != 2:
                    continue
                if not -5 < u < 18 or not -5 < v < 18:
                    continue
                x.append(describe(mol, i, sol, c, (h1 + h2) / 2, abs(h1 - h2)))
                y.append(min(abs(u - v), 2.0))
                keys.append(key)
                splits.append(val)
            if j % 4000 == 0:
                print(j, len(x), flush=True)
    assert not set(keys) & held
    return np.array(x, dtype=np.float64), np.array(y), np.array(keys), np.array(splits)


def train():
    RDLogger.DisableLog("rdApp.*")
    path = OUT / "features.npz"
    if not path.exists():
        x, y, k, v = data()
        np.savez_compressed(path, x=x, y=y, k=k, v=v)
    else:
        z = np.load(path)
        x, y, k, v = [z[s] for s in ("x", "y", "k", "v")]
    assert set(k[v]).isdisjoint(k[~v])
    print(
        "rows",
        len(k),
        "train molecules",
        len(set(k[~v])),
        "val molecules",
        len(set(k[v])),
        flush=True,
    )
    report = dict(
        train=len(set(k[~v])),
        validation=len(set(k[v])),
        train_sites=int(sum(~v)),
        val_sites=int(sum(v)),
        input=digest(SOURCE),
        models={},
    )
    for obj, target in [
        ("regression", y),
        ("regression_l1", y),
        ("binary", (y >= 0.06).astype(float)),
    ]:
        params = dict(
            objective=obj,
            metric="binary_logloss" if obj == "binary" else "l1",
            learning_rate=0.045,
            num_leaves=23,
            num_threads=2,
            verbosity=-1,
            feature_fraction=0.88,
            seed=871,
            min_data_in_leaf=70,
            force_col_wise=True,
        )
        tr = lgb.Dataset(x[~v], label=target[~v], free_raw_data=False)
        valid = lgb.Dataset(x[v], label=target[v], reference=tr)
        net = lgb.train(
            params,
            tr,
            num_boost_round=340,
            valid_sets=[valid],
            callbacks=[lgb.early_stopping(28, verbose=False)],
        )
        trees = [t["tree_structure"] for t in net.dump_model()["tree_info"]]
        p = tree_predict(trees, x[v][:256])
        assert np.allclose(p, net.predict(x[v][:256], raw_score=True, num_threads=1))
        yv = target[v]
        pred = net.predict(x[v], num_threads=1)
        metric = lambda p: (
            np.mean(abs(p - yv)) if obj != "binary" else np.mean((p > 0.5) == yv)
        )
        ref = x[v, 3] if obj != "binary" else (x[v, 3] >= 0.03).astype(float)
        file = OUT / (obj + ".json")
        file.write_text(json.dumps(trees, separators=(",", ":")))
        info = dict(
            sha256=digest(file),
            trees=len(trees),
            previous=metric(ref),
            selected=metric(pred),
        )
        report["models"][obj] = info
        print(obj, info, flush=True)
    (OUT / "metrics.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    train()
