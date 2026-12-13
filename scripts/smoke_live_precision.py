"""Check the deployed profiles on public sample structures only, with replay-safe submission IDs."""

import argparse, json, os, time, uuid, urllib.request, urllib.error
from pathlib import Path
from online_api import live_precision as live

ROOT = live.ROOT
DIR = ROOT / ".runtime/oms-precision-live"
SITE = "https://jiaqingxie.github.io"
MODEL = "Sage-A1.5"


def fixture(name):
    return json.loads((ROOT / "results" / ("precision_" + name + ".json")).read_text())


def tools():
    specimens = {}
    for case in fixture("agent_combined")["cases"]:
        for k, s in case["expected"]:
            specimens.setdefault(k, s)
    specimens.update(
        {
            live.HSQC: "COc1ccc2ccc(=O)oc2c1CCO",
            live.SILICON: "C[Si](C)(C)O[Si](C)(C)O",
            "nmr.forward.11B": "OB(O)c1ccc(B2OC(C)(C)C(C)(C)O2)cc1",
            "nmr.forward.31P": "COP(=O)(O)CP(=O)(O)O",
            "nmr.forward.19F": "Fc1ccc(C(F)(F)F)cc1",
        }
    )
    assert set(specimens) == set(live.options())
    for k, s in specimens.items():
        inputs = dict(smiles=s)
        if k == live.HSQC:
            inputs["solvent"] = "CDCl3"
        yield k, dict(kind="tool", task=k, inputs=inputs)
    for n, s in [("11B", "OB(O)c1ccccc1"), ("29Si", "C[Si](C)(C)C")]:
        yield "single_" + n, dict(
            kind="tool", task="nmr.forward." + n, inputs=dict(smiles=s)
        )


def agents():
    for k in ["nmrgym", "geminal", "silicon"]:
        yield k, dict(
            kind="agent", model=MODEL, prompt=fixture("desktop_" + k)["prompt"]
        )
    yield "multi", dict(
        kind="agent", model=MODEL, prompt=fixture("agent_multi")["cases"][0]["prompt"]
    )
    yield "triple", dict(
        kind="agent",
        model=MODEL,
        prompt=fixture("agent_combined")["cases"][0]["prompt"],
    )
    yield "msms", dict(
        kind="agent", model=MODEL, prompt=fixture("agent_ms")[0]["prompt"]
    )


def verify(name, body, job):
    assert job["status"] == "completed", str(job.get("error"))[:140]
    data = job["result"]
    meta = {}
    if body["kind"] == "agent":
        models = data["served_models"]
        assert models and set(models) == {MODEL} and not data.get("provider_error")
        assert (
            data["answer"]
            and len(models) == len(data["usage"])
            and all(u["total_tokens"] for u in data["usage"])
        )
        assert any(
            e["type"] == "discovery" and e["data"]["transport"] == "MCP stdio"
            for e in job["events"]
        )
        meta = dict(model=MODEL, calls=len(models), transport=data["transport"])
        tasks = data["tasks"]
        expected = {
            "nmrgym": ["nmr.forward.1H"],
            "geminal": [live.HSQC],
            "silicon": [live.SILICON],
            "multi": ["nmr.forward." + n for n in ("11B", "19F", "31P")],
            "triple": [a[0] for a in fixture("agent_combined")["cases"][0]["expected"]],
            "msms": ["ms.forward.glacier"],
        }[name]
        assert tasks == expected, tasks
        rows = data["results"]
    else:
        tasks = [body["task"]]
        rows = [data]
    checks = []
    for task, row in zip(tasks, rows, strict=True):
        assert row.get("task", task) == task and not row.get("prediction_fallback"), (
            task,
            row.get("prediction_fallback"),
        )
        opt = live.options().get(task)
        if name == "single_11B" or name == "msms":
            opt = dict(
                prediction_profile="precision",
                prediction_revision=live.precision.REVISION,
            )
        if name == "single_29Si":
            opt = dict(prediction_profile="baseline", prediction_revision=None)
            assert row["selection_reason"] == "single_environment"
        assert all(row.get(k) == v for k, v in opt.items()), (
            task,
            row.get("prediction_profile"),
            row.get("prediction_revision"),
        )
        if task == live.HSQC:
            ref = fixture("desktop_geminal")
            assert (
                row["geminal_sha256"] == ref["geminal_sha256"]
                and row["geminal_sites"] == 1
            )
            for a, b in zip(row["hsqc_predicted"], ref["predictions"], strict=True):
                assert a["carbon_atom_index"] == b["carbon_atom_index"]
                assert (
                    max(abs(x - y) for x, y in zip(a["ppm"], b["ppm"], strict=True))
                    < 1e-4
                )
        if task == live.SILICON and name != "single_29Si":
            assert (
                row["checkpoint_sha256"]
                == fixture("desktop_silicon")["checkpoint_sha256"]
            )
        if task == "uvvis.forward":
            assert row.get("tddft_profile") == "precision", list(row)
        if name == "msms":
            assert row["model"] == "GLACIER + ICEBERG", row["model"]
        if name == "nmrgym":
            assert (
                row["nmrgym"]["checkpoint_sha256"]
                == fixture("desktop_nmrgym")["checkpoint_sha256"]
            )
        checks.append(dict(task=task, **opt))
    return dict(passed=True, checks=checks, **meta)


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("target", choices=["staging", "loopback", "public"])
    p.add_argument("mode", choices=["tools", "agents", "all"])
    p.add_argument("--only", nargs="+")
    args = p.parse_args()
    public = args.target == "public"
    url = (
        json.loads((ROOT / "website/assets/service-config.json").read_text())[
            "api_base"
        ]
        if public
        else "http://127.0.0.1:" + ("18726" if args.target == "staging" else "8721")
    )
    assert (
        not public
        or url == "https://recipients-ping-collections-winter.trycloudflare.com"
    )
    api = (
        urllib.request.build_opener()
        if public
        else urllib.request.build_opener(urllib.request.ProxyHandler({}))
    )

    def call(path, obj=None):
        for n in range(4):
            try:
                req = urllib.request.Request(
                    url + "/api/" + path,
                    headers={
                        "Origin": SITE,
                        "Content-Type": "application/json",
                        "Cache-Control": "no-cache",
                    },
                    data=json.dumps(obj).encode() if obj else None,
                )
                with api.open(req, timeout=35) as r:
                    if public:
                        assert r.headers.get("Access-Control-Allow-Origin") == SITE
                    return json.load(r)
            except (OSError, ValueError) as e:
                if n == 3 or isinstance(e, urllib.error.HTTPError) and e.code < 500:
                    raise
                time.sleep(1 + n)

    status = call("status")
    assert (
        status["connected"]
        and status["agent_available"]
        and status["server_llm_configured"]
    )
    assert (
        status["task_count"] == 66
        and status["model"] == MODEL
        and "TokenPlan" in status["provider"]
    )
    assert (
        status["prediction_release"] == live.version()
        and status["prediction_models"] == live.options()
    )
    print(args.target, live.version(), "ready", time.ctime(), flush=True)
    folder = DIR / (args.target + "-" + live.version())
    folder.mkdir(exist_ok=True)
    todo = list(tools() if args.mode != "agents" else []) + list(
        agents() if args.mode != "tools" else []
    )
    failures = []
    for name, body in todo:
        if args.only and name not in args.only:
            continue
        rec = folder / (name + ".json")
        if rec.exists() and json.loads(rec.read_text()).get("passed"):
            continue
        key = folder / (name + ".id")
        if not key.exists():
            key.write_text(str(uuid.uuid4()))
        start = time.time()
        try:
            rid = call("runs", dict(body, request_id=key.read_text()))["id"]
            for n in range(300):
                job = call("runs/" + rid)
                if job["status"] not in ("running", "queued"):
                    break
                time.sleep(2 if public else 1)
            result = verify(name, body, job)
            result["seconds"] = round(time.time() - start, 2)
            rec.write_text(json.dumps(result, indent=2) + "\n")
            print(name, "ok", result["seconds"], flush=True)
        except Exception as e:
            print(name, type(e).__name__, str(e)[:230], flush=True)
            failures.append(name)
    if failures:
        raise RuntimeError(failures)


if __name__ == "__main__":
    main()
