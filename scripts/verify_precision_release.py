"""Validate the inference-only artifact set for a clean precision deployment."""

import argparse
import hashlib
import json
import os

from online_api.precision import ARTIFACTS, HERE, MANIFEST, REVISION, TASKS

ROOT = HERE.parent
WORK = ROOT / ".runtime/precision"


def release():
    files = {}

    def check(path, expected=None):
        with path.open("rb") as stream:
            h = hashlib.sha256()
            for block in iter(lambda: stream.read(2**20), b""):
                h.update(block)
        if expected and h.hexdigest() != expected:
            raise ValueError(f"Different weights: {path.name}")
        files[str(path.relative_to(ROOT))] = dict(
            sha256=h.hexdigest(), bytes=path.stat().st_size
        )

    def parts(folder, name, sha):
        check(folder / name, sha)
        spec = json.loads((folder / name).read_text())
        for c in spec["components"]:
            check(folder / c["file"], c["sha256"])

    index = ARTIFACTS / "candidates_sha256.json"
    check(index, MANIFEST["candidates"])
    for name, sha in json.loads(index.read_text()).items():
        check(ARTIFACTS / name, sha)
    carbon = ARTIFACTS / "inference-only"
    check(carbon / "verified.json", MANIFEST["carbon_weights"])
    weights = json.loads((carbon / "verified.json").read_text())
    (run,) = (carbon / "nmrnetpp/checkpoints").glob("scratch_C_*")
    for i, sha in enumerate(weights["lean_sha256"]):
        check(run / f"cv_seed_42_fold_{i}/checkpoint_last.pt", sha)
    check(run / "target_scaler.ss", weights["profile"]["scaler_sha256"])
    check(carbon / "nmrnetpp/weight/dict.txt", weights["profile"]["dictionary_sha256"])
    for task, spec in MANIFEST["dense"].items():
        parts(WORK / spec["stage"] / task, "ensemble.json", spec["sha256"])
    for name, sha in MANIFEST.get("quantum", {}).items():
        parts(WORK / "quantum" / name, "training.json", sha)
    for name, sha in MANIFEST.get("graphs", {}).items():
        parts(WORK / "quantum" / (name + "_graph"), "ensemble.json", sha)
    for name, sha in MANIFEST.get("hc", {}).items():
        parts(WORK / "hc_graph", name + ".json", sha)
    for name, sha in MANIFEST.get("solution", {}).items():
        parts(WORK / "solution" / name, "ensemble.json", sha)
    if "hmbc" in MANIFEST:
        parts(WORK / "hc_2d", "ensemble.json", MANIFEST["hmbc"])
    if "proton_list" in MANIFEST:
        folder = WORK / "proton"
        parts(folder, "ensemble.json", MANIFEST["proton_list"])
        ref = folder / "reference"
        check(
            ref / "model.json",
            json.loads((folder / "ensemble.json").read_text())["base"],
        )
        config = json.loads((ref / "model.json").read_text())
        check(ref / "environments.json.gz", config["environment_sha256"])
        check(ref / "positions.npz", config["position_sha256"])
        check(ref / "adapter.npz", config["adapter_sha256"])
        check(ref / "library.npz", config["training_analogs"]["sha256"])
    if "proton_sites" in MANIFEST:
        folder = WORK / "sites"
        parts(folder, "ensemble.json", MANIFEST["proton_sites"])
        config = json.loads((folder / "ensemble.json").read_text())
        assert config["graph"] == MANIFEST["hc"]["1H"]
        assert config["previous"] == MANIFEST["proton_list"]
    check(HERE / "precision_models.json")
    return dict(
        revision=REVISION,
        tasks=sorted(TASKS),
        supplemental_files=files,
        bytes=sum(v["bytes"] for v in files.values()),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--save", action="store_true")
    args = p.parse_args()
    info = release()
    filename = ROOT / "results/precision_release.json"
    if args.save:
        partial = filename.with_suffix(".partial")
        partial.write_text(json.dumps(info, indent=2) + "\n")
        os.replace(partial, filename)
    elif json.loads(filename.read_text()) != info:
        raise ValueError("Release files differ from the tested manifest")
    print("verified", info["revision"], len(info["supplemental_files"]), info["bytes"])
