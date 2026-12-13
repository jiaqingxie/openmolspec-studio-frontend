"""Exercise the real desktop API, Sage and workers on an isolated loopback port."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from scripts.harness_triples import INTENTS, SUBJECTS, ZH_INTENTS, triples

BASE = Path(__file__).resolve().parents[1]
FOLDER = BASE / ".runtime/precision"
PROVIDER = "Sage-A1.5"
URL = "http://127.0.0.1:18725/api/"


def call(path, body=None):
    req = urllib.request.Request(
        URL + path,
        data=json.dumps(body).encode() if body else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        req, timeout=20
    ) as response:
        return json.load(response)


def run(body):
    rid = call("runs", body)["id"]
    for _ in range(900):
        job = call("runs/" + rid)
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.8)
    raise TimeoutError(rid)


def checks(status, output, resume=False):
    profiles = status["prediction_models"]
    assert status["server_llm_configured"] and status["model"] == PROVIDER
    assert (
        "TokenPlan" in status["provider"]
        and status["prediction_profile"] == "precision"
    )
    report = dict(
        provider=status["provider"], model=status["model"], profiles=profiles, cases=[]
    )
    if resume and output.exists():
        previous = json.loads(output.read_text())
        if any(previous[k] != report[k] for k in ("provider", "model", "profiles")):
            raise ValueError("Cannot resume across model or provider changes")
        completed = {
            case["prompt"]: case for case in previous["cases"] if case["passed"]
        }
    else:
        completed = {}
    a, b, c, d, e, f = (
        "nmr.forward.13C",
        "nmr.forward.jcoupling",
        "uvvis.forward",
        "chromatography.hplc_rt",
        "ms.eims.forward",
        "vibrational.exp_ir.forward",
    )
    pairs = [
        (ZH_INTENTS, (a, b, c)),
        (INTENTS, (d, e, f)),
        (INTENTS, (b, c, a)),
        (ZH_INTENTS, (e, f, d)),
    ]
    if "vibrational.dipole" in profiles:
        pairs.append((INTENTS, ("vibrational.dipole", "vibrational.polarizability", c)))
    if "nmr.forward.1H" in profiles:
        pairs.append((ZH_INTENTS, ("nmr.forward.1H", a, b)))
        pairs.append((INTENTS, ("nmr.forward.1H", "nmr.forward.1H", "nmr.forward.1H")))
    if "nmr.hmbc.forward" in profiles:
        pairs.append((ZH_INTENTS, ("nmr.hmbc.forward", c, d)))
    if "nmr.hsqc.transpeaknet" in profiles:
        pairs.append((INTENTS, ("nmr.hsqc.transpeaknet", "vibrational.dipole", d)))
    cases = [
        (next(p for p, seq in triples(language) if seq == tasks), tasks, SUBJECTS)
        for language, tasks in pairs
    ]
    if all("nmr.forward." + k in profiles for k in ("11B", "19F", "31P")):
        cases.append(
            (
                "预测 OB(O)c1ccccc1 的硼谱、Fc1ccccc1 的氟谱和 OP(=O)(O)O 的磷谱",
                ("nmr.forward.11B", "nmr.forward.19F", "nmr.forward.31P"),
                ("OB(O)c1ccccc1", "Fc1ccccc1", "OP(=O)(O)O"),
            )
        )
    for prompt, tasks, subjects in cases:
        if prompt in completed and completed[prompt]["actual"] == [
            list(pair) for pair in zip(tasks, subjects)
        ]:
            report["cases"].append(completed[prompt])
            continue
        print(prompt, flush=True)
        job = run(dict(kind="agent", prompt=prompt))
        value = job.get("result") or {}
        ws = value.get("results", [])
        actual = [
            (x["task"], x.get("inputs", {}).get("smiles"))
            for x in value.get("task_outcomes", [])
            if x["task"] != "LLM"
        ]
        served = value.get("served_models", [])
        usage = [u.get("total_tokens", 0) for u in value.get("usage", [])]
        events = job["events"]
        record = dict(
            prompt=prompt,
            status=job["status"],
            actual=actual,
            expected=list(zip(tasks, subjects)),
            served=served,
            usage=usage,
            transport=value.get("transport"),
            answer_chars=len(value.get("answer", "")),
            results=[
                {
                    k: w.get(k)
                    for k in [
                        "task",
                        "model",
                        "prediction_profile",
                        "prediction_revision",
                        "prediction_fallback",
                        "reference_dataset",
                        "tddft_profile",
                    ]
                }
                for w in ws
            ],
            mcp=any(
                ev["type"] == "discovery" and ev["data"]["transport"] == "MCP stdio"
                for ev in events
            ),
            cached=sum(
                bool(ev["data"].get("cache_hit"))
                for ev in events
                if ev["type"] == "tool_end"
            ),
            errors=[
                ev["type"] for ev in events if ev["type"] in ("error", "tool_error")
            ],
        )
        record["passed"] = bool(
            job["status"] == "completed"
            and record["mcp"]
            and not record["errors"]
            and actual == record["expected"]
            and len(ws) == 3
            and not value.get("provider_error")
            and "SSE" in value.get("transport", "")
            and len(served) >= 2
            and served == [PROVIDER] * len(usage)
            and min(usage) > 0
            and record["answer_chars"] > 0
            and all(
                w.get("task") == t
                and w.get("prediction_profile") == "precision"
                and w.get("prediction_revision") == profiles[t]["prediction_revision"]
                and not w.get("prediction_fallback")
                for t, w in zip(tasks, ws)
            )
        )
        print(
            record["passed"],
            record["status"],
            actual,
            served,
            usage,
            record["errors"],
            [r["prediction_profile"] for r in record["results"]],
            flush=True,
        )
        report["cases"].append(record)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    assert all(r["passed"] for r in report["cases"])
    for case in report["cases"]:
        for step in case["actual"]:
            task, smiles = step
            inputs = dict(smiles=smiles)
            if task == "nmr.hsqc.transpeaknet":
                inputs["solvent"] = "CDCl3"
            job = run(dict(kind="tool", task=task, inputs=inputs))
            assert job["status"] == "completed"
            assert job["result"]["prediction_profile"] == "precision"
    report["extra_tools"] = []
    for task, smiles in [
        ("vibrational.dipole", "CC(=O)Oc1ccccc1C(=O)O"),
        ("vibrational.polarizability", "CC(=O)Oc1ccccc1C(=O)O"),
        ("nmr.forward.11B", "OB(O)c1ccccc1"),
        ("nmr.forward.29Si", "C[Si](C)(C)C"),
        ("nmr.forward.31P", "OP(=O)(O)O"),
        ("nmr.forward.19F", "Fc1ccccc1"),
    ]:
        if task not in profiles:
            continue
        job = run(dict(kind="tool", task=task, inputs=dict(smiles=smiles)))
        res = job["result"]
        assert (
            job["status"] == "completed"
            and res.get("prediction_profile") == "precision"
        )
        assert res["prediction_revision"] == profiles[task]["prediction_revision"]
        if task.startswith("vibrational."):
            assert res["reference_dataset"] == "Raman-ChEMBL"
        report["extra_tools"].append(
            dict(
                task=task,
                smiles=smiles,
                model=res["model"],
                revision=res["prediction_revision"],
            )
        )
    verify_proton_switch(report, output)
    report["repeat_tool_requests"] = sum(
        len(case["actual"]) for case in report["cases"]
    )
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")


def verify_proton_switch(report, output):
    profiles = report["profiles"]
    report["proton_list"] = []
    for prompt, expected in [
        ("预测阿司匹林的氢谱，按 NMRGym 输出未指认峰表", True),
        ("Predict the 1H NMR of aspirin.", False),
        ("Predict the unassigned 1H NMR of aspirin in NMRGym format", True),
    ]:
        job = run(dict(kind="agent", prompt=prompt))
        result = job.get("result") or {}
        row = result.get("result") or {}
        assert job["status"] == "completed" and result["tasks"] == ["nmr.forward.1H"]
        assert (
            row.get("prediction_profile") == "precision"
            and row.get("prediction_revision")
            == profiles["nmr.forward.1H"]["prediction_revision"]
        )
        assert bool(row.get("nmrgym")) == expected and not row.get(
            "prediction_fallback"
        )
        nmr = row["records"][0]
        assert nmr["smiles"] == "CC(=O)Oc1ccccc1C(=O)O" and nmr["integrals"]
        assert not result.get("provider_error") and result["answer"]
        usage = [r["total_tokens"] for r in result["usage"]]
        assert (
            len(usage) >= 1
            and min(usage) > 0
            and result["served_models"] == [PROVIDER] * len(usage)
        )
        assert "SSE" in result["transport"] and any(
            e["type"] == "discovery" and e["data"]["transport"] == "MCP stdio"
            for e in job["events"]
        )
        peaks = (row.get("nmrgym") or nmr)["prediction_ppm"]
        assert len(peaks) > 0
        answer = result["answer"]
        assert all(
            f"{v:.3f} ppm" in answer or (expected and f"{v:.3f}" in answer)
            for v in peaks
        ), answer
        assert "CDCl" not in answer and "Hz" not in answer, answer
        if expected:
            assert "NMRGym" in answer and len(answer.splitlines()) == 2, answer
            assert (
                answer.splitlines()[-1]
                == "δ " + ", ".join(f"{v:.3f}" for v in peaks) + " ppm"
            )
        else:
            assert "integral" in answer and "NMRGym" not in answer
        report["proton_list"].append(
            dict(
                prompt=prompt,
                requested=expected,
                unassigned=bool(row.get("nmrgym")),
                ppm=peaks,
                cached=any(
                    e["type"] == "tool_end" and e["data"].get("cache_hit")
                    for e in job["events"]
                ),
                answer=result["answer"],
                usage=usage,
                served=result["served_models"],
                revision=row["prediction_revision"],
            )
        )
        print("proton list", prompt, peaks, flush=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    assert report["proton_list"][0]["ppm"] == report["proton_list"][-1]["ppm"]


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output", default="precision_agent_stage1")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--proton-only", action="store_true")
    args = p.parse_args()
    with subprocess.Popen(
        ["bash", str(FOLDER / "start.sh"), "preview"], cwd=BASE
    ) as server:
        try:
            for _ in range(90):
                if server.poll() is not None:
                    raise RuntimeError("Preview failed to start")
                try:
                    status = call("status")
                    if status.get("connected"):
                        break
                except urllib.error.URLError:
                    pass
                time.sleep(1)
            else:
                raise TimeoutError("Preview did not connect")
            path = BASE / "results" / (args.output + ".json")
            if args.proton_only:
                report = json.loads(path.read_text())
                assert (
                    report["model"] == status["model"] == PROVIDER
                    and report["provider"] == status["provider"]
                )
                assert report["profiles"] == status["prediction_models"]
                verify_proton_switch(report, path)
            else:
                checks(status, path, args.resume)
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(10)
                except subprocess.TimeoutExpired:
                    server.kill()
