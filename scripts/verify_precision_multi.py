"""Verify both reference and installed routes, score full recent 19F panel, export aggregate evidence."""

import json
import sys
from pathlib import Path
import numpy as np
from scripts.compare_precision_multi import matched, scores
from scripts.data_precision_multi import ROOT, WORK, digest
from online_api.multi_service import MANIFEST, version
from online_api.precision import REVISION
from online_api.simply_model import SRC, NAMES

OUT = ROOT / "results"


def read(path):
    return json.loads(path.read_text())


def expanded(path, normalized):
    rows = list(map(json.loads, (path / "recent.jsonl").read_text().splitlines()))
    extras = read(path / "extra_rows.json")
    assert len(rows) == 2410 and len(extras) == 72
    assert len({r["graph"][0] for r in rows} | {r["k"] for r in extras}) == 2482
    lengths = np.array([len(r["graph"][3]) for r in rows])
    groups = [r["graph"][2] for r in rows] + [r["si"] for r in extras]
    exact = np.array(
        [len(r["windows"]) == l for r, l in zip(rows, lengths)]
        + [len(r["worker"]) == len(r["bounds"]) for r in extras]
    )
    variants = np.load(normalized)
    errors = {}
    for k in ("web", "worker", "Simply2D"):
        pieces = np.split(variants[k], np.cumsum(lengths)[:-1])
        errors[k] = np.array(
            [matched(v, r["windows"]) for v, r in zip(pieces, rows)]
            + [matched(r[k], r["bounds"]) for r in extras]
        )
    report = {}
    for name, mask in [("all", np.ones(len(exact), bool)), ("exact", exact)]:
        g = np.asarray(groups)[mask]
        per = scores({k: x[mask] for k, x in errors.items()}, g, "worker")
        report[name] = dict(
            n=int(mask.sum()),
            sources=len(set(g)),
            scores=per,
            improved=int(np.sum(errors["web"][mask] > errors["worker"][mask])),
            worse=int(np.sum(errors["web"][mask] < errors["worker"][mask])),
        )
    print("expanded", report, flush=True)
    return report


def main():
    model = version()
    agent = read(OUT / "precision_agent_multi.json")
    desktop = read(OUT / "precision_desktop_multi.json")
    assert (
        agent["revision"] == model
        and agent["model"] == "Sage-A1.5"
        and "TokenPlan" in agent["provider"]
    )
    assert (
        len(agent["cases"]) == 3 and sum(len(c["results"]) for c in agent["cases"]) == 7
    )
    assert all(
        c["passed"]
        and c["mcp"]
        and not c["errors"]
        and min(c["usage"]) > 0
        and set(c["served"]) == {agent["model"]}
        for c in agent["cases"]
    )
    assert all(
        r["profile"] == "multi" and r["revision"] == model and not r["fallback"]
        for c in agent["cases"]
        for r in c["results"]
    )
    assert (
        desktop["passed"]
        and desktop["mcp"]
        and desktop["revisions"] == [model]
        and desktop["served"] == [agent["model"]]
        and desktop["download_matches"]
        and desktop["reload_without_repeat"]
    )
    assert (OUT / "precision_desktop_multi.png").stat().st_size > 1000
    report = dict(
        revision=model,
        base=REVISION,
        doi="10.48436/3grjr-bv496",
        credit="Kratena, Gartlgruber, Fröschl & Gärtner (2026), Simply2D, data and weights CC BY 4.0, code MIT. MindSpec CPU adapter, model combinations and rescoring.",
        profiles=MANIFEST,
        panels={},
        evidence={},
    )
    for n in ["19F", "31P", "11B", "29Si"]:
        path = WORK / n
        p = read(path / "pair.json")
        t = read(path / "pair_test.json")
        assert (
            t["decision"] == digest(path / "pair.json")
            and p["weight"] == t["weight"] == np.argmin(p["val_grid"]) / 20
        )
        summary = dict(pair=p, fold2=t, corpus=read(path / "public_keys.json"))
        report["panels"][n] = summary
        if n == "29Si":
            summary["probe"] = read(path / "probe.json")
            continue
        spec = MANIFEST[n]
        for name, sha in spec["sha256"].items():
            assert (
                digest(SRC / "models/heteronuclei" / (NAMES[n] + "_" + name + ".pt"))
                == sha
                == p["sha256"][name]
            )
        assert digest(path / "public_keys.txt") == summary["corpus"]["sha256"]
        assert summary["corpus"]["overlap"]["recent"]["excluded"] == 0
        f = read(path / "worker.json")
        assert (
            f["revision"] == model
            and f["rejected_wrong_revision"]
            and f["counterion"]
            and f["solvent"]
            and f["max_permutation_delta"] < 0.001
        )
        clean = read(path / "normalized.json")
        assert (
            clean["revision"] == model
            and not clean["fallback"]
            and clean["input"] == digest(path / "recent.jsonl")
        )
        assert clean["pred_sha"] == digest(path / "normalized.npz")
        assert clean["web_replay_delta"]["maximum"] < 0.001
        initial = read(path / "audit.json")
        local = read(path / ("result_cpu.json" if n == "11B" else "result_tree.json"))
        assert local["config"]["tree_sha"] == digest(path / "trees.json")
        assert digest(path / "test.jsonl") == local["data"]["parts"]["test"]["sha256"]
        for c in read(path / "trees.json")["components"]:
            assert digest(path / c["file"]) == c["sha256"]
        summary.update(
            worker=f,
            data=read(path / "recent.json"),
            local_training=local,
            initial=initial,
            final=clean,
        )
        if n == "31P":
            r = read(path / "blend_report.json")
            assert (
                r["validation"]["local_weight"] == 1
                and r["validation"]["trees"] == spec["multi_trees"]
            )
            assert (
                r["decision"] == digest(path / "blend.json")
                and r["initial"] == initial["revision"]
            )
            assert clean["disjoint"]["n"] == 106
            summary["local_choice"] = r
        if n == "19F":
            summary["anchors"] = read(path / "anchors.json")
            assert summary["anchors"]["recent"] == 0
            assert desktop["checkpoint_sha256"] == f["checkpoint_sha256"]
            extra = read(path / "extra.json")
            assert extra["revision"] == model and not extra["fallback"]
            summary["extra"] = extra
            summary["expanded"] = expanded(path, path / "normalized.npz")
            summary["assigned_local_only"] = read(path / "external_scores.json")
            for metric in summary["assigned_local_only"]["metrics"].values():
                metric.pop("Simply2D")
        print(n, clean["recent"]["all"]["scores"]["worker"]["mean"], flush=True)
    assert (
        sum(
            v["final"]["recent"]["all"]["n"]
            for k, v in report["panels"].items()
            if k != "29Si"
        )
        == 2746
    )
    tests = (WORK / "tests.log").read_text().strip().splitlines()[-1]
    assert " passed" in tests and "failed" not in tests and "error" not in tests, tests
    report.update(
        tests=tests,
        requests=len(agent["cases"]) + 1,
        agent_results=8,
        agent_cache_hits=sum(c["cache_hits"] for c in agent["cases"]),
    )
    for path in [
        OUT / "precision_agent_multi.json",
        OUT / "precision_desktop_multi.json",
        OUT / "precision_desktop_multi.png",
        ROOT / "online_api/serve.py",
        ROOT / "online_api/warm_worker.py",
        WORK / "tests.log",
    ]:
        report["evidence"][str(path.relative_to(ROOT))] = digest(path)
    (OUT / "precision_multi_validation.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    )
    print(model, tests)


if __name__ == "__main__":
    main()
