"""Publish a standalone audit containing only inference metrics, hashes and the preview evidence."""

import json, hashlib
from pathlib import Path
from online_api import hc_service, precision, multi_service

ROOT = hc_service.ROOT
WORK = ROOT / ".runtime/precision/hc2"
RES = ROOT / "results"


def get(p):
    return json.loads(p.read_text())


def main():
    worker = get(RES / "precision_worker_geminal.json")
    desktop = get(RES / "precision_desktop_geminal.json")
    details = get(WORK / "geminal/comparison.json")
    training = get(WORK / "geminal/metrics.json")
    scaling = get(WORK / "hsqc_portable/splitting.json")
    assert (
        worker["passed"]
        and desktop["passed"]
        and worker["revision"] == hc_service.version()
    )
    assert (
        desktop["revisions"] == [worker["revision"]]
        and worker["geminal"]
        == training["models"]["regression"]["sha256"]
        == desktop["geminal_sha256"]
    )
    assert (
        desktop["mcp"]
        and desktop["served"]
        and len(desktop["usage"]) == len(desktop["served"])
        and set(desktop["served"]) == {"Sage-A1.5"}
    )
    assert desktop["download_matches"] and desktop["reload_without_repeat"]
    for key in ("val", "test", "external"):
        metrics = worker["splits"][key]
        assert metrics["n"] == details[key]["n"]
        assert metrics["pairs"] == details[key]["pairs"]
        assert details[key]["selected"] == ["regression", 1.0]
        for metric in ("F1", "cosine", "recall"):
            assert (
                abs(
                    metrics[metric]["candidate"]
                    - details[key]["scores"][metric]["candidate"]
                )
                < 1.0e-7
            )
    paths = [
        "online_api/hc_geminal.py",
        "online_api/hc_service.py",
        "online_api/hc_simply.py",
        "online_api/hc_worker.py",
        "online_api/serve.py",
        "scripts/check_precision_desktop.py",
        "scripts/hc_desktop.py",
        "scripts/train_geminal.py",
        "scripts/hc_geminal_eval.py",
        "scripts/hc_splitting.py",
        "scripts/verify_hc_geminal.py",
        "scripts/hc_crosspeaks.py",
        "scripts/start_hc_preview.sh",
        "results/precision_worker_geminal.json",
        "results/precision_desktop_geminal.json",
        "results/precision_desktop_geminal.png",
        ".runtime/precision/hc2/geminal/regression.json",
    ]
    hashes = {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in paths}
    data = dict(
        revision=worker["revision"],
        prior=precision.REVISION,
        multi=multi_service.version(),
        training=training,
        validation=details,
        online=worker["splits"],
        scale_grid=scaling,
        sha256=hashes,
        notes=[
            "First compare a constant scale, then compare new trained regressions. Test results were viewed in stages.",
            "Site metric computed on curated silver data with offsets clipped at 2 ppm. HSQC F1 uses one-to-one matching at 2/0.2 ppm.",
            "Test and validation intervals resample whole scaffolds. External intervals resample compounds.",
        ],
    )
    (RES / "precision_geminal_validation.json").write_text(
        json.dumps(data, indent=2, allow_nan=False) + "\n"
    )
    print(worker["revision"], "verified", len(hashes), "files")


if __name__ == "__main__":
    main()
