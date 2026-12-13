"""Verify the single-version integration receipts before writing the desktop handoff."""

import hashlib
import json
from pathlib import Path

from online_api.precision import MANIFEST, REVISION, TASKS
from scripts.harness_triples import INTENTS, ZH_INTENTS, triples

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
WORK = ROOT / ".runtime/precision"


def main():
    files = {}

    def read(name):
        path = RESULTS / f"precision_{name}.json"
        raw = path.read_bytes()
        files[path.name] = hashlib.sha256(raw).hexdigest()
        return json.loads(raw)

    pkg = read("release")
    zipped = read("archive")
    assert (
        sorted(TASKS) == pkg["tasks"]
        and REVISION == pkg["revision"] == zipped["revision"]
    )
    assert len(pkg["supplemental_files"]) == zipped["supplemental_count"]
    assert read("proton_fresh")["sha256"] == MANIFEST["proton_list"]
    if "proton_sites" in MANIFEST:
        assert read("sites_validation")["sha256"] == MANIFEST["proton_sites"]
        for name in ("sites_fresh", "sites_replay", "sites_full"):
            experiment = read(name)
            assert experiment["sha256"] == MANIFEST["proton_sites"]
            assert experiment["previous"] == MANIFEST["proton_list"]
        confirm = read("sites_fresh")["panels"]["second"]
        assert confirm["n"] == 1500
        assert confirm["gain_ci95"]["penalized_ppm"][0] > 0
        assert confirm["gain_ci95"]["cosine_fwhm_005"][0] > 0
        full = read("sites_full")
        assert full["rows"] == 27054
        assert (
            full["stats"]["all_scored"]["n"] + sum(full["excluded"].values())
            == full["rows"]
        )
        transfer = read("sites_transfer")
        assert transfer["sha256"] == MANIFEST["proton_sites"]
        assert transfer["ordinary"] == MANIFEST["hc"]["1H"]
        assert {k: v["n"] for k, v in transfer["corpora"].items()} == {
            "nmrspec_test": 1200,
            "nmrexp_exp_10k": 1200,
        }
        external = read("sites_external")
        assert external["sha256"] == MANIFEST["proton_sites"] and external["n"] == 980
        matched = external["models"]["nmrnetpp_symmetry"]
        assert matched["sites_gain_ci95"]["penalized_ppm"][0] > 0
        assert (
            external["models"]["sites"]["metrics"]
            == read("sites_replay")["panels"]["published_980"]["scores"]["sites"]
        )
        strata = read("sites_strata")
        assert strata["sha256"] == MANIFEST["proton_sites"]
        assert (
            strata["strata"]["screened"]["n"]
            == full["stats"]["screened_unique"]["n"]
            == 18421
        )
        assert (
            len(strata["uncovered"]) == 1
            and strata["uncovered"][0]["reason"] == "no_proton_sites"
        )
    assert read("hsqc")["external"]["selected"] == MANIFEST["hsqc"]["weights"]
    a = read("agent_combined")
    assert a["provider"] == "端砚 TokenPlan (InternAI)" and a["model"] == "Sage-A1.5"
    cases = a["cases"]
    assert len(cases) == 10 and len({r["prompt"] for r in cases}) == len(cases)
    assert {item[0] for r in cases for item in r["actual"]} == set(TASKS)
    assert all(
        r["passed"]
        and r["mcp"]
        and r["actual"] == r["expected"]
        and len(r["results"]) == 3
        for r in cases
    )
    assert all(
        t["prediction_revision"] == REVISION and not t["prediction_fallback"]
        for r in cases
        for t in r["results"]
    )
    assert a["repeat_tool_requests"] == 3 * len(cases)
    assert len(a["extra_tools"]) == 5 and all(
        t["revision"] == REVISION for t in a["extra_tools"]
    )
    proton = a["proton_list"]
    assert [r["unassigned"] for r in proton] == [True, False, True]
    assert all(
        r["requested"] == r["unassigned"] and r["revision"] == REVISION and r["ppm"]
        for r in proton
    )
    assert proton[0]["ppm"] == proton[-1]["ppm"]
    assert proton[-1]["cached"] and not proton[1]["cached"]
    for r in proton:
        assert "Hz" not in r["answer"] and "CDCl" not in r["answer"]
        if r["unassigned"]:
            assert (
                r["answer"].splitlines()[-1]
                == "δ " + ", ".join(f"{x:.3f}" for x in r["ppm"]) + " ppm"
            )
    ms = read("agent_ms")
    assert len(ms) == 4 and [r["actual"] for r in ms] == [
        "GLACIER + ICEBERG",
        "glacier",
        "iceberg",
        "GLACIER + ICEBERG",
    ]
    assert all(r["passed"] and r["mcp"] and r["n"] and not r["fallback"] for r in ms)
    assert ms[0]["revision"] == ms[-1]["revision"] == REVISION
    assert all(not r["revision"] for r in ms[1:3])
    for r in [*cases, *proton, *ms]:
        assert (
            len(r["usage"]) >= (1 if "unassigned" in r else 2)
            and min(r["usage"]) > 0
            and r["served"] == [a["model"]] * len(r["usage"])
        )
    desktop = read("desktop")
    assert (
        desktop["passed"] and desktop["reload_without_repeat"] and not desktop["errors"]
    )
    assert (
        desktop["provider"] == a["provider"] and desktop["revisions"] == [REVISION] * 3
    )
    assert desktop["results"] == ["precision"] * 3
    extra = read("desktop_nmrgym")
    assert (
        extra["download_matches"]
        and extra["reload_without_repeat"]
        and extra["passed"]
        and not extra["errors"]
    )
    if "proton_sites" in MANIFEST:
        assert extra["checkpoint_sha256"] == MANIFEST["proton_sites"]
        batch = read("sites_audit")
        assert batch["n"] == 1500 and batch["sha256"] == MANIFEST["proton_sites"]
    assert extra["revisions"] == [REVISION] and extra["ppm"] == [
        f"{v:.3f}" for v in proton[0]["ppm"]
    ]
    assert (
        extra["provider"] == a["provider"]
        and extra["served"]
        and set(extra["served"]) == {a["model"]}
    )
    assert extra["tasks"] == ["nmr.forward.1H"] and extra["results"] == ["precision"]
    assert read("carbon_replay")["max_abs_delta_ppm"] < 1e-3
    testlogs = {}
    for key in ("sites_tests_ok", "sites_hsqc", "sites_route"):
        path = WORK / (key + ".log")
        s = path.read_text().strip().splitlines()[-1]
        assert " passed" in s and "failed" not in s
        testlogs[key] = s
    web_log = (WORK / "web_tests.log").read_text()
    assert "pass 73" in web_log and "fail 0" in web_log
    requests = cases + proton + ms
    report = dict(
        revision=REVISION,
        passed=True,
        provider=a["provider"],
        model=a["model"],
        routed_tasks=len(TASKS),
        triples=len(cases),
        triple_results=len(cases) * 3,
        cache_hits_in_triples=sum(r["cached"] for r in cases),
        repeat_tools=a["repeat_tool_requests"],
        extra_tools=len(a["extra_tools"]),
        proton_requests=len(proton),
        ms_requests=len(ms),
        ms_retries=sum(r["retries"] for r in ms),
        server_prompts=len(requests),
        sage_responses_excluding_browser=sum(len(r["usage"]) for r in requests),
        tokens_excluding_browser=sum(sum(r["usage"]) for r in requests),
        desktop_submissions=2,
        desktop_proton_download=True,
        desktop_sage_responses=len(desktop["served"]) + len(extra["served"]),
        desktop_reload_without_repeat=True,
        local_triples=sum(
            1 for intents in (INTENTS, ZH_INTENTS) for _ in triples(intents)
        ),
        tests=testlogs,
        web_tests_passed=73,
        automated_tests_passed=sum(int(v.split()[0]) for v in testlogs.values()),
        sha256=files,
    )
    (RESULTS / "precision_acceptance.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    )
    print({k: v for k, v in report.items() if k not in ("sha256", "tests")})


if __name__ == "__main__":
    main()
