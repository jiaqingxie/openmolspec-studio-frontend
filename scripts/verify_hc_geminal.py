"""Run the exact HSQC candidate worker, validate all predictions and measured-peak matching."""

import json, sys, time
import numpy as np
from online_api import serve, hc_service, hc_geminal
from scripts.hc_crosspeaks import DEST, WORK, ROOT, SOURCE, load, measure
from scripts.evaluate_forward_candidates import interval


def main():
    pool = serve.WarmWorkerPool(ROOT)
    pool.worker_module = "online_api.hc_worker"
    scores = json.loads((WORK / "geminal/comparison.json").read_text())
    report = dict(revision=hc_service.version(), geminal=hc_geminal.SHA, splits={})

    def call(smiles, solvent, **kw):
        req = dict(
            smiles=smiles,
            solvent=solvent,
            source=str(SOURCE),
            prediction_revision=hc_service.version(),
            prediction_profile="hc2",
            **kw,
        )
        res = pool.call(sys.executable, "online_api.transpeaknet", req, timeout=260)
        assert (
            res.get("prediction_profile") == "hc2"
            and res["prediction_revision"] == hc_service.version()
            and not res.get("prediction_fallback")
        )
        return res

    try:
        for split in ("val", "test", "external"):
            rows = load(split)
            expected = scores[split]
            assert expected["selected"] == ["regression", 1.0]
            groups = []
            all_values = []
            pairs = 0
            directory = DEST / ("replay_" + hc_service.version()) / split
            directory.mkdir(exist_ok=True, parents=True)
            for j, r in enumerate(rows):
                file = directory / (r["ik14"] + ".json")
                if file.exists():
                    result = json.loads(file.read_text())
                else:
                    result = call(r["smiles"], r["solvent"])
                    temp = file.with_suffix(".partial")
                    temp.write_text(json.dumps(result, allow_nan=False))
                    temp.replace(file)
                assert (
                    result["prediction_revision"] == hc_service.version()
                    and result["smiles"] == r["smiles"]
                    and result["solvent"] == r["solvent"]
                )
                ids = np.array(
                    [p["carbon_atom_index"] for p in result["hsqc_predicted"]]
                )
                assert ids.tolist() == r["ids"]
                pairs += result["geminal_sites"]
                if result["geminal_sites"]:
                    assert result["geminal_sha256"] == hc_geminal.SHA
                pred = np.array([p["ppm"] for p in result["hsqc_predicted"]])
                prior = np.array(r["precision"])
                for k in set(ids):
                    assert np.allclose(
                        pred[ids == k].mean(0), prior[ids == k].mean(0), atol=1e-6
                    )
                y = np.array(r["target"])
                base = [p["ppm"] for p in r["peaks"]]
                all_values.append(
                    [measure(np.array(base), y), measure(prior, y), measure(pred, y)]
                )
                groups.append(r["group"])
                if j % 200 == 0:
                    print(split, j, pairs, time.ctime(), flush=True)
            assert pairs == expected["pairs"]
            a = np.array(all_values)
            details = dict(n=len(rows), groups=len(set(groups)), pairs=pairs)
            for j, k in enumerate(("F1", "cosine", "recall")):
                b = a[:, :, j]
                assert abs(b[:, 2].mean() - expected["scores"][k]["candidate"]) < 1e-7
                details[k] = dict(
                    web=b[:, 0].mean(),
                    previous=b[:, 1].mean(),
                    candidate=b[:, 2].mean(),
                    interval=interval(b[:, 2] - b[:, 1], groups),
                )
            report["splits"][split] = details
            print(split, details["F1"], flush=True)
        s = "CC[C@H](O)CC(=O)O"
        first = call(s, "CDCl3")
        sample = first["hsqc_predicted"]
        matched = call(
            s, "CDCl3", hsqc_peaks=[p["ppm"] for p in sample] + [[400.0, 19.0]]
        )
        assert matched["hsqc_predicted"] == sample
        assert len(matched["hsqc_assignments"]) == len(sample) and matched[
            "unmatched_peak_indices"
        ] == [len(sample)]
        report["matching_example"] = matched
        report["passed"] = True
        (ROOT / "results/precision_worker_geminal.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )
    finally:
        pool.close()


if __name__ == "__main__":
    main()
