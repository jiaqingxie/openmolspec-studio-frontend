"""Check that independent calls and batched full-file predictions agree on the fresh block."""

import json
import gzip
import numpy as np
from scripts.cache_precision_sites import DIR, ROOT, digest


def main():
    with gzip.open(DIR / "second-predictions.jsonl.gz", "rt") as f:
        examples = {r["key"]: r for r in map(json.loads, f)}
    assert len(examples) == 1500
    scores = {"previous": [], "sites": []}
    counts = {"previous": 0, "sites": 0}
    found = set()
    with gzip.open(DIR / "full-predictions.jsonl.gz", "rt") as f:
        for key, old, new in map(json.loads, f):
            if key not in examples or key in found:
                continue
            found.add(key)
            for tag, values in (("previous", old), ("sites", new)):
                single = examples[key][tag]
                if len(single) != len(values):
                    counts[tag] += 1
                else:
                    scores[tag].append(max(abs(p - q) for p, q in zip(single, values)))
    assert found == set(examples)
    stats = dict(
        n=len(found),
        sha256=digest(DIR / "ensemble.json"),
        count_mismatch=counts,
        max_abs_delta_ppm={k: max(v) for k, v in scores.items()},
        median_max_delta_ppm={k: float(np.median(v)) for k, v in scores.items()},
        above_001ppm={k: int((np.asarray(v) > 0.01).sum()) for k, v in scores.items()},
    )
    print(stats, flush=True)
    (ROOT / "results/precision_sites_audit.json").write_text(
        json.dumps(stats, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
