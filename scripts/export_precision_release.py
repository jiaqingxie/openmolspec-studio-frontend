"""Export verified inference additions for another installation of the same studio checkout."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from zipfile import ZipFile

from scripts.verify_precision_release import ROOT, WORK, release


def digest(stream):
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(2**20), b""):
        h.update(block)
    return h.hexdigest()


def export(folder):
    receipt = ROOT / "results/precision_release.json"
    info = json.loads(receipt.read_text())
    if info != release():
        raise ValueError("Re-run release verification before export")
    names = info["supplemental_files"]
    folder.mkdir(exist_ok=True, parents=True)
    target = folder / f"precision-{info['revision']}.zip"
    stage = target.with_suffix(".zip.partial")
    with ZipFile(stage, "w", allowZip64=True) as bundle:
        for name in sorted(names):
            path = Path(name)
            if ".." in path.parts or not (
                name == "online_api/precision_models.json"
                or name.startswith(
                    (".runtime/accuracy-20261213/", ".runtime/precision/")
                )
            ):
                raise ValueError("Unrecognized file in manifest")
            bundle.write(ROOT / path, name)
        bundle.write(receipt, "results/precision_release.json")
    with ZipFile(stage) as bundle:
        assert set(bundle.namelist()) == set(names) | {"results/precision_release.json"}
        assert json.loads(bundle.read("results/precision_release.json")) == info
        for name, meta in names.items():
            with bundle.open(name) as f:
                if (
                    digest(f) != meta["sha256"]
                    or bundle.getinfo(name).file_size != meta["bytes"]
                ):
                    raise ValueError(f"Archive changed {name}")
    with stage.open("rb") as f:
        sha = digest(f)
    os.replace(stage, target)
    record = dict(
        revision=info["revision"],
        archive=target.name,
        sha256=sha,
        bytes=target.stat().st_size,
        supplemental_count=len(names),
        requires=[
            "matching studio source tree and base models",
            "NMRNetplusplus source in inference-only/nmrnetpp",
            "existing runtime environments",
        ],
    )
    (folder / (target.name + ".sha256")).write_text(sha + "  " + target.name + "\n")
    (ROOT / "results/precision_archive.json").write_text(
        json.dumps(record, indent=2) + "\n"
    )
    print(record, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", type=Path, default=WORK / "release")
    export(parser.parse_args().folder)
