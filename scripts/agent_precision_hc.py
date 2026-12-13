"""Real token-plan desktop agent vs isolated H/C worker results."""

import json, subprocess, time, urllib.error
from scripts.check_precision_agent import BASE, FOLDER, PROVIDER, call, run
from online_api import precision, hc_service, multi_service


def check(status):
    assert (
        status["model"] == PROVIDER
        and "TokenPlan" in status["provider"]
        and status["server_llm_configured"]
    )
    for nuc in ("1H", "13C"):
        x = status["prediction_models"]["nmr.forward." + nuc]
        assert x["prediction_revision"] == hc_service.version()
    direct = json.loads((BASE / "results/precision_worker_hc.json").read_text())
    assert direct["revision"] == hc_service.version()
    cases = [
        ("预测乙醇的氢谱、丙酮的碳谱和苯的碳谱", ["ethanol", "acetone", "benzene"]),
        (
            "Predict the 13C NMR of benzene, the 13C NMR of acetone and the 1H NMR of ethanol.",
            ["benzene", "acetone", "ethanol"],
        ),
        ("预测阿司匹林的氢谱，按 NMRGym 输出未指认峰表", ["special"]),
        ("Predict the 1H NMR of aspirin. Include proton integrations.", ["aspirin"]),
        ("预测乙醇在 CDCl3 中的氢谱", ["solvent"]),
    ]
    report = dict(
        provider=status["provider"],
        model=PROVIDER,
        revision=hc_service.version(),
        cases=[],
    )
    for prompt, names in cases:
        print(prompt, flush=True)
        job = run(dict(kind="agent", prompt=prompt))
        result = job.get("result") or {}
        rows = result.get("results", [])
        events = job.get("events", [])
        entry = dict(
            prompt=prompt,
            expected=names,
            status=job["status"],
            answer=result.get("answer", ""),
            served=result.get("served_models", []),
            usage=[u["total_tokens"] for u in result.get("usage", [])],
            transport=result.get("transport", ""),
            mcp=any(
                e["type"] == "discovery" and e["data"].get("transport") == "MCP stdio"
                for e in events
            ),
            cache_hits=sum(
                bool(e["data"].get("cache_hit"))
                for e in events
                if e["type"] == "tool_end"
            ),
            errors=[e["type"] for e in events if e["type"] in ("error", "tool_error")],
            results=rows,
        )
        passed = bool(
            job["status"] == "completed"
            and not result.get("provider_error")
            and not entry["errors"]
            and entry["mcp"]
            and "SSE" in entry["transport"]
            and entry["usage"]
            and min(entry["usage"]) > 0
            and entry["served"] == [PROVIDER] * len(entry["usage"])
            and len(rows) == len(names)
        )
        for name, r in zip(names, rows):
            exp = direct["cases"][name]
            for key in (
                "task",
                "prediction_revision",
                "prediction_profile",
                "checkpoint_sha256",
                "nmrgym",
                "component_sha256",
            ):
                if r.get(key) != exp.get(key):
                    print("mismatch", name, key, flush=True)
                    passed = False
            if r.get("prediction_fallback") or not r.get("records"):
                passed = False
                continue
            rec = r["records"][0]
            goal = exp["records"][0]
            for key in (
                "smiles",
                "atom_indices",
                "integrals",
                "total_protons",
                "solvent",
                "retained_sites",
            ):
                if rec.get(key) != goal.get(key):
                    passed = False
                    print("mismatch", name, key, flush=True)
            if name == "special":
                passed = passed and all(
                    f"{v:.3f}" in entry["answer"] for v in r["nmrgym"]["prediction_ppm"]
                )
                continue
            decimals = 3 if rec["nucleus"] == "1H" else 2
            passed = (
                passed
                and len(rec["prediction_ppm"]) == len(goal["prediction_ppm"])
                and all(
                    abs(v - w) < 0.001 and f"{v:.{decimals}f} ppm" in entry["answer"]
                    for v, w in zip(rec["prediction_ppm"], goal["prediction_ppm"])
                )
            )
        entry["passed"] = passed
        print(
            job["status"],
            [r.get("task") for r in rows],
            entry["usage"],
            entry["cache_hits"],
            passed,
            flush=True,
        )
        report["cases"].append(entry)
        (BASE / "results/precision_agent_hc.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        )
    assert all(c["passed"] for c in report["cases"])


if __name__ == "__main__":
    with subprocess.Popen(
        ["bash", "scripts/start_hc_preview.sh", "preview"], cwd=BASE
    ) as server:
        try:
            for _ in range(90):
                if server.poll() is not None:
                    raise RuntimeError("Failed to start preview")
                try:
                    status = call("status")
                    if status.get("connected"):
                        break
                except urllib.error.URLError:
                    pass
                time.sleep(1)
            else:
                raise TimeoutError("Preview unavailable")
            check(status)
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(10)
                except subprocess.TimeoutExpired:
                    server.kill()
