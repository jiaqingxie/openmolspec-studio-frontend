"""Verify the isolated silicon experiment separately from the general deployment."""

import hashlib
import json
from online_api.silicon_research import version, ROOT, WORK, TASK
from online_api.precision import REVISION, TASKS


def main():
    files = {}

    def read(name):
        path = ROOT / "results" / f"precision_{name}.json"
        files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        return json.loads(path.read_text())

    assert TASK not in TASKS
    proof = read("silicon_audit")
    domain = read("silicon_domain")
    multi = read("silicon_multisite")
    cross = read("silicon_crossfit")
    replay = read("silicon_worker")
    d = read("desktop_silicon")
    assert proof["spec"] == "cv" and not proof["support_upgrade"]
    cfg = WORK / "cv.json"
    assert (
        hashlib.sha256(cfg.read_bytes()).hexdigest()
        == proof["validation"]["cv"]["sha256"]
        == multi["sha256"]
        == domain["sha256"]
        == cross["sha256"]
    )
    for component in json.loads(cfg.read_text())["components"]:
        assert (
            hashlib.sha256((WORK / component["file"]).read_bytes()).hexdigest()
            == component["sha256"]
        )
    assert (
        hashlib.sha256((WORK / "multisite.npz").read_bytes()).hexdigest()
        == cross["correction"]
        == d["checkpoint_sha256"]
    )
    assert domain["exploratory"] and cross["exploratory"]
    assert multi["identity_overlap"] == cross["identity_overlap"] == 0
    assert sum(x["held"] for x in cross["folds"]) == 335
    assert all(x["held"] + x["fit"] == 335 for x in cross["folds"])
    t = cross["panels"]["test"]
    assert t["n"] == replay["n"] == 35 and t["corrected"]["scaffold_ci95"][0] > 0
    assert (
        max(
            abs(x - y)
            for x, y in zip(replay["mae"], [t["web"], t["corrected"]["mean"]])
        )
        < 0.0001
    )
    assert replay["single_unchanged"] and len(replay["external"]["records"]) == 1
    assert (
        d["passed"]
        and d["download_matches"]
        and d["reload_without_repeat"]
        and not d["errors"]
    )
    assert d["tasks"] == [TASK] and d["results"] == ["silicon_research"]
    assert d["provider"] == "端砚 TokenPlan (InternAI)" and d["mcp"]
    assert d["served"] == ["Sage-A1.5"] * len(d["usage"]) and min(d["usage"]) > 0
    assert d["revisions"] == [replay["revision"]] == [version()]
    assert "对称" not in d["answer"] and "试验模型" in d["answer"]
    for env, i, s in zip(
        replay["example"]["environments"], d["indices"], d["ppm"], strict=True
    ):
        assert (
            str(env["atom_indices"]) == f"[{i}]" and s == f"{env['prediction_ppm']:.3f}"
        )
        assert f"`[{i}]` · δ **{s} ppm**" in d["answer"]
    counts = {}
    for name in ("silicon_tests", "silicon_route"):
        line = (WORK.parent / f"{name}.log").read_text().strip().splitlines()[-1]
        assert " passed" in line and "failed" not in line
        counts[name] = int(line.split()[0])
    summary = dict(
        revision=version(),
        precision_revision=REVISION,
        isolated=True,
        passed=True,
        provider=d["provider"],
        model=d["served"][0],
        task=TASK,
        tests=counts,
        sha256=files,
    )
    (ROOT / "results/precision_silicon_acceptance.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    )
    print({k: v for k, v in summary.items() if k != "sha256"})


if __name__ == "__main__":
    main()
