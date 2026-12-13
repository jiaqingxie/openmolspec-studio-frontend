"""Exercise the same real remote Sage and local tools with multi-site requests."""

import json
import time
import subprocess
import urllib.error
from scripts.check_precision_agent import BASE, FOLDER, PROVIDER, call, run
from online_api.multi_service import version, MANIFEST


def check(status):
    assert status["model"] == PROVIDER and "TokenPlan" in status["provider"]
    fixtures = {
        n: json.loads((FOLDER / "multi" / n / "worker.json").read_text())
        for n in MANIFEST
    }
    assert all(
        d["revision"]
        == version()
        == status["prediction_models"]["nmr.forward." + n]["prediction_revision"]
        for n, d in fixtures.items()
    )
    s = {n: f["example"]["smiles"] for n, f in fixtures.items()}
    prompts = [
        (
            f"预测 {s['11B']} 的硼谱、{s['19F']} 的氟谱和 {s['31P']} 的磷谱",
            ["11B", "19F", "31P"],
        ),
        (
            f"Predict the 31P NMR of {s['31P']}, the 19F NMR of {s['19F']}, and the 11B NMR of {s['11B']}.",
            ["31P", "19F", "11B"],
        ),
        (f"预测 {s['31P']} 的磷谱", ["31P"]),
    ]
    report = dict(
        provider=status["provider"], model=PROVIDER, revision=version(), cases=[]
    )
    for prompt, nuclei in prompts:
        print(prompt, flush=True)
        job = run(dict(kind="agent", prompt=prompt))
        val = job.get("result") or {}
        results = val.get("results", [])
        events = job.get("events", [])
        answer = val.get("answer", "")
        entry = dict(
            prompt=prompt,
            expected=nuclei,
            status=job["status"],
            served=val.get("served_models", []),
            usage=[u["total_tokens"] for u in val.get("usage", [])],
            transport=val.get("transport"),
            mcp=any(
                e["type"] == "discovery" and e["data"].get("transport") == "MCP stdio"
                for e in events
            ),
            errors=[e["type"] for e in events if e["type"] in ("tool_error", "error")],
            cache_hits=sum(
                bool(e["data"].get("cache_hit"))
                for e in events
                if e["type"] == "tool_end"
            ),
            answer=answer,
            results=[
                dict(
                    task=r.get("task"),
                    revision=r.get("prediction_revision"),
                    profile=r.get("prediction_profile"),
                    fallback=r.get("prediction_fallback"),
                    sha256=r.get("checkpoint_sha256"),
                    records=r.get("records"),
                )
                for r in results
            ],
        )
        passed = bool(
            job["status"] == "completed"
            and not entry["errors"]
            and not val.get("provider_error")
            and entry["mcp"]
            and entry["served"]
            and entry["served"] == [PROVIDER] * len(entry["usage"])
            and min(entry["usage"]) > 0
            and "SSE" in entry["transport"]
            and len(results) == len(nuclei)
        )
        for r, n in zip(entry["results"], nuclei):
            f = fixtures[n]
            target = f["example"]
            rec = (r.get("records") or [{}])[0]
            ok = (
                r["profile"] == "multi"
                and r["revision"] == version()
                and r["task"] == "nmr.forward." + n
                and not r["fallback"]
                and r["sha256"] == f["checkpoint_sha256"]
                and rec.get("smiles") == s[n]
                and rec.get("atom_indices") == target["atom_indices"]
                and rec.get("solvent") == target["solvent"]
                and len(rec.get("environments", [])) == 2
            )
            passed = passed and ok
            for a, b in zip(rec.get("environments", []), target["environments"]):
                passed = (
                    passed
                    and a["atom_indices"] == b["atom_indices"]
                    and abs(a["prediction_ppm"] - b["prediction_ppm"]) < 0.0001
                    and f"`{a['atom_indices']}` · δ **{a['prediction_ppm']:.3f} ppm**"
                    in answer
                )
        entry["passed"] = passed
        print(
            entry["status"],
            [r["task"] for r in entry["results"]],
            entry["cache_hits"],
            entry["usage"],
            passed,
            flush=True,
        )
        report["cases"].append(entry)
        (BASE / "results/precision_agent_multi.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        )
    assert all(c["passed"] for c in report["cases"])


if __name__ == "__main__":
    with subprocess.Popen(
        ["bash", "scripts/start_multi_preview.sh", "preview"], cwd=BASE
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
