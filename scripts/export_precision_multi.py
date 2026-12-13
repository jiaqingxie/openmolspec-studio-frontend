"""Package the inference delta and archived validation evidence. Exclude runtime secrets, databases, and source spectra."""

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from online_api.multi_service import ROOT, MANIFEST, version
from online_api.precision import REVISION

WORK = ROOT / ".runtime/precision/multi"
OUT = ROOT / "results"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def main():
    evidence = OUT / "precision_multi_validation.json"
    info = read(evidence)
    assert info["revision"] == version() and info["base"] == REVISION
    assert all(sha(ROOT / p) == v for p, v in info["evidence"].items())
    files = {}

    def add(path, expected=None):
        path = path.resolve()
        name = str(path.relative_to(ROOT))
        assert ".." not in Path(name).parts and not name.endswith(
            (".sqlite", ".log", ".env", ".key")
        )
        value = sha(path)
        if expected is not None and value != expected:
            raise ValueError(name)
        files[name] = value

    release = read(OUT / "precision_archive.json")
    assert release["revision"] == REVISION
    for name in [
        "simply2d_code.zip",
        "SHA256SUMS.txt",
        "LICENSE-CODE",
        "LICENSE-DATA",
        "README.md",
    ]:
        add(WORK / "simply" / name)
    symbols = {"31P": "p31", "11B": "b11", "19F": "f19"}
    for nuc, spec in MANIFEST.items():
        for mode, checksum in spec["sha256"].items():
            add(
                WORK
                / "simply/models/heteronuclei"
                / (symbols[nuc] + "_" + mode + ".pt"),
                checksum,
            )
    spec = WORK / "31P/trees.json"
    add(spec, MANIFEST["31P"]["multi_trees"])
    for row in read(spec)["components"]:
        add(spec.parent / row["file"], row["sha256"])
    for name in (
        "serve.py",
        "warm_worker.py",
        "multi_service.py",
        "multi_local.py",
        "multi_shifts.py",
        "simply_model.py",
        "multi_models.json",
    ):
        add(ROOT / "online_api" / name)
    for name in (
        "start_multi_preview.sh",
        "check_multi_worker.py",
        "check_precision_desktop.py",
        "replay_worker_multi.py",
        "infer_precision_reference.py",
    ):
        add(ROOT / "scripts" / name)
    for path in (ROOT / "scripts").glob("*_precision_multi.py"):
        add(path)
    for path in (
        OUT / "precision_agent_multi.json",
        OUT / "precision_desktop_multi.png",
        OUT / "precision_desktop_multi.json",
        evidence,
        ROOT / "tests/test_precision_multi.py",
        ROOT / "docs/manuscript/precision_multisite_20261213.md",
    ):
        add(path)
    target = WORK.parent / "release" / ("multisite-" + version() + ".zip")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".zip.partial")
    payload = dict(
        revision=version(),
        requires=release,
        files=files,
        credit=info["credit"],
        doi=info["doi"],
        purpose="Loopback research preview for a matching installation of MindSpec. No API tokens included.",
    )
    with ZipFile(tmp, "w", compression=ZIP_DEFLATED, compresslevel=2) as z:
        for name in sorted(files):
            z.write(ROOT / name, name)
        z.writestr(
            "multisite_manifest.json",
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        )
    with ZipFile(tmp) as z:
        assert (
            json.loads(z.read("multisite_manifest.json")) == payload
            and len(z.namelist()) == len(files) + 1
        )
        for n, h in files.items():
            assert hashlib.sha256(z.read(n)).hexdigest() == h
    tmp.replace(target)
    value = sha(target)
    target.with_suffix(".zip.sha256").write_text(value + "  " + target.name + "\n")
    receipt = dict(
        archive=str(target.relative_to(ROOT)),
        revision=version(),
        base=REVISION,
        sha256=value,
        bytes=target.stat().st_size,
        entries=len(files) + 1,
    )
    (OUT / "precision_multi_archive.json").write_text(
        json.dumps(receipt, indent=2) + "\n"
    )
    print(receipt)


if __name__ == "__main__":
    main()
