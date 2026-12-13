"""Validate generic MS/MS requests and explicit model selection on desktop."""

import json
import subprocess
import time
import urllib.error

from scripts.check_precision_agent import BASE, FOLDER, PROVIDER, call, run


def check(status):
    rows = []
    for name, prompt in [
        (
            "GLACIER + ICEBERG",
            "Predict the MS/MS spectrum of aspirin at 30 eV on Orbitrap.",
        ),
        ("glacier", "Predict GLACIER MS/MS of aspirin at 30 eV on Orbitrap."),
        ("iceberg", "Predict ICEBERG MS/MS of aspirin at 30 eV on Orbitrap."),
        ("GLACIER + ICEBERG", "预测咖啡因的二级质谱，碰撞能量 30 eV，Orbitrap。"),
    ]:
        start = time.monotonic()
        job = run(dict(kind="agent", prompt=prompt))
        value = job.get("result") or {}
        data = value.get("result") or {}
        events = [
            e["data"]
            for e in job["events"]
            if e["type"] == "tool_end" and e["data"]["name"].startswith("ms.forward.")
        ]
        output = dict(
            prompt=prompt,
            wall_seconds=time.monotonic() - start,
            retries=sum(
                e["data"].get("stage") == "summary_retry"
                for e in job["events"]
                if e["type"] == "status"
            ),
            answer_chars=len(value.get("answer", "")),
            transport=value.get("transport"),
            mcp=any(
                e["type"] == "discovery" and e["data"].get("transport") == "MCP stdio"
                for e in job["events"]
            ),
            expected=name,
            actual=data.get("model"),
            served=value.get("served_models"),
            usage=[v["total_tokens"] for v in value.get("usage", [])],
            smiles=data.get("smiles"),
            profile=data.get("prediction_profile"),
            revision=data.get("prediction_revision"),
            fallback=data.get("prediction_fallback"),
            status=job["status"],
            tasks=value.get("tasks"),
            seconds=[v["elapsed_seconds"] for v in events],
            n=len(data.get("predicted_peaks", [])),
        )
        output["passed"] = bool(
            job["status"] == "completed"
            and data.get("model") == name
            and output["n"]
            and not value.get("provider_error")
            and len(output["usage"]) >= 2
            and min(output["usage"]) > 0
            and output["mcp"]
            and "SSE" in str(output["transport"])
            and output["answer_chars"] > 0
            and output["served"] == [PROVIDER] * len(output["usage"])
            and len(events) == 1
            and (
                name != "GLACIER + ICEBERG"
                or (
                    data.get("prediction_profile") == "precision"
                    and output["revision"]
                    == status["prediction_models"]["uvvis.forward"][
                        "prediction_revision"
                    ]
                )
            )
            and not output["fallback"]
        )
        print(output, flush=True)
        rows.append(output)
        (BASE / "results/precision_agent_ms.json").write_text(
            json.dumps(rows, indent=2, ensure_ascii=False) + "\n"
        )
    assert all(r["passed"] for r in rows)


if __name__ == "__main__":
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
            assert "TokenPlan" in status["provider"] and status["model"] == PROVIDER
            check(status)
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(10)
                except subprocess.TimeoutExpired:
                    server.kill()
