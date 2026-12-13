"""Check the combined artifact set without modifying the individual benchmark receipts."""

import hashlib, json
from pathlib import Path
from zipfile import ZipFile
from online_api import live_precision as live
from scripts.verify_precision_release import release

ROOT = live.ROOT


def read(p):
    return json.loads((ROOT / p).read_text())


def check(p, digest):
    if hashlib.sha256((ROOT / p).read_bytes()).hexdigest() != digest:
        raise ValueError(str(p))


def verify():
    info = release()
    assert info == read("results/precision_release.json")
    assert read("results/precision_acceptance.json")["passed"]
    multi = read("results/precision_multi_archive.json")
    assert (
        multi["base"] == info["revision"]
        and multi["revision"] == live.multi_service.version()
    )
    check(multi["archive"], multi["sha256"])
    extras = {}
    with ZipFile(ROOT / multi["archive"]) as z:
        files = json.loads(z.read("multisite_manifest.json"))["files"]
        for name, digest in files.items():
            if name.startswith(".runtime/precision/multi/"):
                extras[name] = digest
    spec = read("results/precision_silicon_crossfit.json")
    si = ".runtime/precision/silicon/"
    extras[si + "cv.json"] = spec["sha256"]
    extras[si + "multisite.npz"] = spec["correction"]
    for item in read(si + "cv.json")["components"]:
        extras[si + item["file"]] = item["sha256"]
    for name, rev in [
        ("multi", live.multi_service.version()),
        ("geminal", live.hc_service.version()),
        ("silicon", live.silicon_research.version()),
        ("nmrgym", info["revision"]),
    ]:
        r = read("results/precision_desktop_" + name + ".json")
        assert r["revisions"] == [rev] and r["passed"] and r["download_matches"]
        if name == "geminal":
            assert (
                r["geminal_sha256"]
                == read("results/precision_worker_geminal.json")["geminal"]
            )
            extras[".runtime/precision/hc2/geminal/regression.json"] = r[
                "geminal_sha256"
            ]
    for path, digest in extras.items():
        check(path, digest)
    assert len(live.options()) == 15
    return dict(
        release=live.version(),
        profiles=live.options(),
        core=info["revision"],
        core_files=len(info["supplemental_files"]),
        extras=extras,
    )


if __name__ == "__main__":
    manifest = verify()
    print(manifest["release"], manifest["core_files"], len(manifest["extras"]))
