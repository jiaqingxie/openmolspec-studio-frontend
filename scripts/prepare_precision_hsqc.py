"""Rebuild the known HSQC pretraining and calibration exclusions with the original RDKit."""

import gzip
import json

from rdkit import RDLogger, rdBase

from scripts.forward_benchmark_data import ROOT, digest
from scripts.prepare_hsqc_benchmarks import source_pools


def main():
    RDLogger.DisableLog("rdApp.*")
    source = ROOT / ".runtime/transpeaknet-source"
    cache = ROOT / ".runtime/forward-tuning/hsqc-paired.jsonl.gz"
    base = ROOT / "results/hsqc_benchmarks"
    meta = json.loads((base / "sources.json").read_text())
    assert (
        rdBase.rdkitVersion
        == json.loads((base / "metrics.json").read_text())["runtime"]["rdkit"]
    )
    assert digest(cache) == meta["sources"]["calibration_cache"]
    pools = source_pools(source, cache)
    # Match the published selector, which excludes all expert structures from the calibration cache.
    expert = base / "2dnmrgym.jsonl.gz"
    assert digest(expert) == meta["panels"]["2dnmrgym"]["reference_sha256"]
    with gzip.open(expert, "rt") as f:
        pools["local_calibration_train_or_validation"].difference_update(
            r["connectivity"] for r in map(json.loads, f)
        )
    counts = {k: len(v) for k, v in pools.items()}
    print(counts, flush=True)
    assert counts == meta["pool_unique_connectivities"]
    out = ROOT / ".runtime/precision/hc_2d/hsqc_exclude.json"
    out.write_text(json.dumps({k: sorted(v) for k, v in pools.items()}))
    print(digest(out), flush=True)


if __name__ == "__main__":
    main()
