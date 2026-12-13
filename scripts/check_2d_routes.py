"""Check actual agent tool calls and HSQC peak values on public example structures."""

import argparse, json, os, time, urllib.request, uuid
from online_api import live_precision as live

ROOT = live.ROOT
HSQC = live.HSQC
HMBC = "nmr.hmbc.forward"
PRESET = "请预测丁腈 (CCCC#N) 在 CDCl3 中的 ¹H–¹³C 2D HSQC 交叉峰与碳原子编号。"
MODEL = "Sage-A1.5"


def examples():
    archive = json.loads((ROOT / "results/precision_desktop_geminal.json").read_text())
    yield "preset", PRESET, [HSQC]
    yield "hmbc", "请预测乙醇的 ¹H–¹³C 2D HMBC 交叉峰。", [HMBC]
    yield "mixed", "预测乙醇的 1H-13C HSQC 和苯的碳谱", [HSQC, "nmr.forward.13C"]
    yield "reference", archive["prompt"], [HSQC]


def validate(name, prompt, expected, job):
    assert job["status"] == "completed", job.get("error")
    result = job["result"]
    starts = [
        e["data"]["name"]
        for e in job["events"]
        if e["type"] == "tool_start" and e["data"]["name"] != "spectra_tasks"
    ]
    assert result["tasks"] == starts == expected, (result["tasks"], starts)
    assert not any(e["type"] == "tool_error" for e in job["events"])
    assert (
        not result.get("provider_error")
        and result["answer"]
        and set(result["served_models"]) == {MODEL}
    )
    assert result["usage"] and all(u["total_tokens"] > 0 for u in result["usage"])
    report = dict(
        prompt=prompt,
        tasks=starts,
        model=MODEL,
        transport=result["transport"],
        checks=[],
    )
    for task, row in zip(starts, result["results"], strict=True):
        assert not row.get("prediction_fallback"), row.get("prediction_fallback")
        assert all(row.get(k) == v for k, v in live.options()[task].items())
        smiles = row.get("smiles") or row["records"][0]["smiles"]
        report["checks"].append(
            dict(task=task, smiles=smiles, revision=row["prediction_revision"])
        )
    if name == "preset":
        row = result["results"][0]
        assert row["smiles"] == "CCCC#N" and row["solvent"] == "CDCl3"
        assert sorted(p["carbon_atom_index"] for p in row["hsqc_predicted"]) == [
            0,
            1,
            2,
        ]
        report.update(solvent=row["solvent"], predictions=row["hsqc_predicted"])
    elif name == "reference":
        row = result["results"][0]
        old = json.loads((ROOT / "results/precision_desktop_geminal.json").read_text())
        assert (
            row["geminal_sha256"] == old["geminal_sha256"] and row["geminal_sites"] == 1
        )
        for a, b in zip(row["hsqc_predicted"], old["predictions"], strict=True):
            assert a["carbon_atom_index"] == b["carbon_atom_index"]
            assert (
                max(abs(x - y) for x, y in zip(a["ppm"], b["ppm"], strict=True)) < 1e-4
            )
        report.update(
            geminal_sha256=row["geminal_sha256"], matched_peaks=len(old["predictions"])
        )
    elif name == "mixed":
        assert [c["smiles"] for c in report["checks"]] == ["CCO", "c1ccccc1"]
    else:
        assert report["checks"][0]["smiles"] == "CCO"
    return report


def main():
    p = argparse.ArgumentParser()
    p.add_argument("target", choices=["staging", "public"])
    args = p.parse_args()
    public = args.target == "public"
    url = "http://127.0.0.1:18726"
    if public:
        url = json.loads((ROOT / "website/assets/service-config.json").read_text())[
            "api_base"
        ]
        assert url.startswith("https://") and url.endswith(".trycloudflare.com")
    api = (
        urllib.request.build_opener()
        if public
        else urllib.request.build_opener(urllib.request.ProxyHandler({}))
    )

    def call(path, body=None):
        req = urllib.request.Request(
            url + "/api/" + path,
            data=json.dumps(body).encode() if body else None,
            headers={
                "Content-Type": "application/json",
                "Origin": "https://jiaqingxie.github.io",
                "Cache-Control": "no-cache",
            },
        )
        for n in range(4):
            try:
                with api.open(req, timeout=40) as f:
                    return json.load(f)
            except OSError:
                if n == 3:
                    raise
                time.sleep(2 + n)

    s = call("status")
    assert s["connected"] and s["model"] == MODEL and "TokenPlan" in s["provider"]
    assert (
        s["task_count"] == 66
        and s["prediction_release"] == live.version()
        and s["prediction_models"] == live.options()
    )
    tag = args.target + "-" + live.version()
    folder = ROOT / ".runtime/oms-hsqc-fix" / tag
    folder.mkdir(exist_ok=True, parents=True, mode=0o700)
    report = dict(
        target=args.target, release=live.version(), provider=s["provider"], cases={}
    )
    print("ready", tag, flush=True)
    for name, prompt, tasks in examples():
        file = folder / (name + ".id")
        if not file.exists():
            file.write_text(str(uuid.uuid4()))
        rid = call(
            "runs",
            dict(kind="agent", model=MODEL, prompt=prompt, request_id=file.read_text()),
        )["id"]
        for i in range(260):
            job = call("runs/" + rid)
            if job["status"] not in ("queued", "running"):
                break
            time.sleep(2)
        report["cases"][name] = validate(name, prompt, tasks, job)
        print(name, tasks, "OK", flush=True)
    report["passed"] = True
    (ROOT / "results" / ("route_2d_" + args.target + ".json")).write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
