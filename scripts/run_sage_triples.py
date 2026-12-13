"""Run the frozen bilingual sample through MindSpec with real TokenPlan and local tools.

Run from studio with PYTHONPATH=src:. in the MCP environment. No external model
credentials go to the loopback tool server. The public agent's quota and chat
queue are not used for LLM calls. Only distinct tool cache misses go to /api/runs.
"""

import argparse
import asyncio
from collections import Counter
import contextvars
from datetime import datetime, timezone, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shlex
import sys
import threading
import time
from types import SimpleNamespace
import urllib.request
import urllib.error
import uuid

from scripts.harness_triples import draw_sample, SUBJECTS, ETHANOL_TASKS
from online_api import serve

ROOT = serve.ROOT
BASE = "https://discovery-api.intern-ai.org.cn/v1"
MODEL = "Sage-A1.5"
SAMPLE_SHA = "c1660103a274861a54d3610d75efff823d527a9509a89465dec628adf43f4b79"
TRACE = contextvars.ContextVar("model_http")
TZ = timezone(timedelta(hours=8))


def stamp():
    return datetime.now(TZ).isoformat(timespec="seconds")


def atomic(path, content):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content)
    tmp.replace(path)


def json_text(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=1) + "\n"


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def local(path, payload=None):
    req = urllib.request.Request(
        "http://127.0.0.1:8721/api/" + path,
        data=json.dumps(payload).encode() if payload else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect()).open(
        req, timeout=20
    ) as r:
        return json.load(r)


def key_from_project():
    items = {}
    for line in (ROOT / ".runtime/.internai.env").read_text().splitlines():
        for part in shlex.split(line, comments=True):
            name, _, value = part.partition("=")
            if name in ("TOKENPLAN_API_KEY", "OPENAI_API_KEY") and value.strip():
                items[name] = value.strip()
    return items.get("TOKENPLAN_API_KEY") or items["OPENAI_API_KEY"]


class Gateway:
    """Rate-limit requests including retries. Reject alternate models and redirects."""

    def __init__(self, rpm, key):
        self.gap = 60 / rpm
        self.key = key
        self.original = urllib.request.urlopen
        self.lock = threading.Lock()
        self.next_at = 0
        self.failures = 0
        self.stop = ""
        self.calls = 0

    def __call__(self, req, *args, **kw):
        if not isinstance(req, urllib.request.Request) or not req.get_header("Authorization"):
            return self.original(req, *args, **kw)
        data = json.loads(req.data)
        if (
            req.full_url != BASE + "/chat/completions"
            or data["model"] != MODEL
            or req.get_header("Authorization") != "Bearer " + self.key
        ):
            self.stop = "unexpected provider or model"
            raise RuntimeError(self.stop)
        while True:
            with self.lock:
                if self.stop:
                    raise RuntimeError(self.stop)
                now = time.monotonic()
                wait = self.next_at - now
                if wait <= 0:
                    self.next_at = now + self.gap
                    self.calls += 1
                    break
            time.sleep(min(wait, 2))
        trace = dict(at=stamp(), model=data["model"], tools=bool(data.get("tools")))
        TRACE.get().append(trace)
        try:
            resp = urllib.request.build_opener(NoRedirect()).open(req, *args, **kw)
            if resp.url != req.full_url:
                resp.close()
                raise RuntimeError("Gateway response URL changed")
            trace["http"] = resp.status
            trace["request_id"] = resp.headers.get("x-request-id", "")[:100]
            self.failures = 0
            return resp
        except Exception as exc:
            code = getattr(exc, "code", type(exc).__name__)
            trace["http"] = code
            with self.lock:
                self.failures += 1
                if code in (401, 402, 403) or self.failures >= 16:
                    self.stop = f"gateway paused ({code})"
                if code == 429:
                    delay = exc.headers.get("Retry-After", "")
                    seconds = max(60, int(delay) if delay.isdigit() else 0)
                    self.next_at = max(self.next_at, time.monotonic() + seconds)
                    self.gap = min(5, self.gap * 1.2)
                    print(stamp(), "HTTP 429, waiting", seconds, "seconds")
            raise


class Bench(serve.Service):
    """Keep the agent, schema, result validation and cache. Share the live tool workers."""

    def __init__(self, key, directory):
        models = ROOT.parents[1]
        runs = ROOT.parent / "runs"
        super().__init__(
            SimpleNamespace(
                database=Path(":memory:"),
                model=MODEL,
                base_url=BASE,
                assignment_model_root=runs / "forward-tuning",
                peak_model_root=runs / "peak-models-selected",
                solution_model_root=runs / "solution-shifts-selected",
                phosphorus_model=runs / "solution-shifts-selected/31P",
                transpeaknet_source=ROOT / ".runtime/transpeaknet-source",
                models_root=models / "models",
            ),
            key,
        )
        self.directory = directory
        self.tool_gate = asyncio.Lock()
        self.tool_dir = directory / "tools"
        self.tool_dir.mkdir(exist_ok=True)

    def completion_stream(self, *a, **kw):
        try:
            response = super().completion_stream(*a, **kw)
        except serve._CompletionLength:
            TRACE.get()[-1]["truncated"] = True
            raise
        trace = TRACE.get()[-1]
        trace["tokens"] = (response.get("usage") or {}).get("total_tokens")
        msg = response["choices"][0]["message"]
        trace["proposals"] = []
        for call in msg.get("tool_calls") or []:
            fn = call["function"]
            try:
                args = json.loads(fn.get("arguments") or "{}")
                trace["proposals"].append(
                    [fn["name"], args.get("task"), (args.get("inputs") or {}).get("smiles")]
                )
            except (AttributeError, ValueError, TypeError):
                trace["proposals"].append([fn.get("name"), "invalid", None])
        return response

    async def tool(self, session, run_id, payload):
        task, inputs = payload["task"], payload["inputs"]
        if task not in ETHANOL_TASKS or inputs.get("smiles") not in SUBJECTS:
            raise ValueError("Unexpected task or compound in triple")
        cache = sha(json.dumps(payload, sort_keys=True, allow_nan=False))
        async with self.tool_gate:
            if self._cache_get(cache) is not None:
                return await super().tool(session, run_id, payload)
            with self._tool_attempt(run_id, task, inputs) as (token, started):
                path = self.tool_dir / (cache + ".json")
                if path.exists():
                    record = json.loads(path.read_text())
                    if record["payload"] != payload:
                        raise ValueError("Mismatched saved tool input")
                    result = record["result"]
                    hit = True
                else:
                    req = {"kind": "tool", **payload, "request_id": str(uuid.uuid4())}
                    receipt = await asyncio.to_thread(local, "runs", req)
                    rid = receipt["id"]
                    print(stamp(), "tool", task, inputs.get("smiles"), rid)
                    for _ in range(540):
                        await asyncio.sleep(0.7)
                        job = await asyncio.to_thread(local, "runs/" + rid)
                        if job["status"] in ("completed", "failed"):
                            break
                    if job["status"] != "completed":
                        raise ValueError(job.get("error") or "Loopback tool timeout")
                    result = job["result"]
                    serve._prediction_value(result)
                    hit = any(
                        e["data"].get("cache_hit") for e in job["events"] if e["type"] == "tool_end"
                    )
                    atomic(
                        path, json_text(dict(payload=payload, result=result, run_id=rid, cache_hit=hit))
                    )
                serve._prediction_value(result)
                self._cache_put(cache, result)
                self.event(
                    run_id,
                    "tool_end",
                    dict(
                        id=token,
                        name=task,
                        result=result,
                        cache_hit=hit,
                        elapsed_seconds=time.monotonic() - started,
                    ),
                )
                return result


def grade(case, job, trace):
    out = job.get("result") or {}
    steps = out.get("task_outcomes") or []
    results = out.get("results") or []
    actual = [
        [s.get("task"), (s.get("inputs") or {}).get("smiles")] for s in steps if s.get("task") != "LLM"
    ]
    wanted = [list(pair) for pair in zip(case["tasks"], SUBJECTS)]
    usage = [u.get("total_tokens") for u in out.get("usage") or []]
    calls = [t for t in trace if t.get("http") == 200 and not t.get("truncated")]
    errors = [e["data"].get("error", "")[:250] for e in job["events"] if e["type"] == "tool_error"]
    reasons = []
    if not calls:
        reasons.append("no_response")
    if out.get("provider_error") or out.get("model") != MODEL or "SSE" not in out.get("transport", ""):
        reasons.append("provider_or_fallback")
    if (
        len(calls) < 2
        or not calls[0]["tools"]
        or calls[-1]["tools"]
        or not all(t.get("model") == MODEL for t in calls)
        or out.get("served_models") != [MODEL] * len(calls)
        or not all(type(n) is int and n > 0 for n in usage)
        or usage != [t.get("tokens") for t in calls]
    ):
        reasons.append("incomplete_sage_trace")
    if job.get("status") != "completed" or any(s.get("status") != "completed" for s in steps):
        reasons.append("unfinished")
    if actual != wanted or out.get("tasks") != case["tasks"]:
        reasons.append(
            "order" if sorted(actual, key=str) == sorted(wanted, key=str) else "task_or_molecule"
        )
    if len(results) != 3 or any(not isinstance(v, dict) or not v or v.get("error") for v in results):
        reasons.append("results")
    if not (out.get("answer") or "").strip():
        reasons.append("answer")
    return dict(
        passed=not reasons,
        reasons=reasons,
        actual=actual,
        tool_errors=errors,
        answer=out.get("answer"),
        inputs=[s.get("inputs") for s in steps if s.get("task") != "LLM"],
        results_sha256=[sha(json.dumps(r, sort_keys=True, ensure_ascii=False)) for r in results],
        cache_hits=sum(
            bool(e["data"].get("cache_hit")) for e in job["events"] if e["type"] == "tool_end"
        ),
        provider_error=out.get("provider_error"),
        error=job.get("error"),
        trace=trace,
        tokens=sum(t.get("tokens") or 0 for t in trace),
    )


def report(folder, rows, state, cases):
    total = len(cases)
    counts = Counter(reason for r in rows for reason in r["reasons"])
    n = len(rows)
    ok = sum(r["passed"] for r in rows)
    clean = sum(
        r["passed"] and not r["tool_errors"] and all(t["http"] == 200 for t in r["trace"]) for r in rows
    )
    calls = [t for r in rows for t in r["trace"]]
    lang = {lang: [r for r in rows if r["id"].startswith(lang)] for lang in ("zh", "en")}
    responses = sum(t["http"] == 200 for t in calls)
    tokens = sum(r["tokens"] for r in rows)
    done = n == total
    status = ("全部通过" if ok == total else "测试结束，有未通过的用例") if done else state
    lines = [
        "# MindSpec 三任务抽测",
        "",
        f"更新于 {stamp()}　{status}",
        "",
        "从 9,826 条问题中按语言随机抽取 800 条，固定随机种子 20261213。每题含乙醇、苯和丙酮的三个预测任务。",
        "",
        "| 语言 | 样本 | 已结束 | 通过 | 未通过 |",
        "|---|---:|---:|---:|---:|",
    ]
    for language, label in [("zh", "中文"), ("en", "英文")]:
        batch = lang[language]
        successes = sum(x["passed"] for x in batch)
        target = sum(c["id"].startswith(language) for c in cases)
        lines.append(f"| {label} | {target} | {len(batch)} | {successes} | {len(batch) - successes} |")
    lines.extend(
        [
            f"| 合计 | {total} | {n} | {ok} | {n - ok} |",
            "",
            f"已结束的用例中，{clean} 条全程没有工具报错或 HTTP 重试。端砚 Sage-A1.5 共返回 {responses:,} 次 HTTP 200，已记录 {tokens:,} tokens。",
            "",
            "每题独立调用端砚，核对返回用量、三步任务的顺序和分子、三份非空结果以及最终文字回答。仅有本地回退结果的用例不计为通过。重复的同一分子和计算参数可命中真实工具缓存。该测试不评定每段文字和数值的科学准确性。",
            "",
            "本次使用独立的对话实例和本机线上计算服务。抽样清单、每条请求及错误记录均使用同一编号，重启后跳过已经结束的编号。",
            "",
        ]
    )
    if counts:
        lines.extend(["## 需核查的用例", "", "同一条问题可能有多种错误。", ""])
        lines.extend(
            f"- {r['id']}　{r['prompt']}　{', '.join(r['reasons'])}" for r in rows if not r["passed"]
        )
    atomic(folder / "progress.md", "\n".join(lines) + "\n")
    atomic(
        folder / "status.json",
        json_text(
            dict(
                updated=stamp(),
                state=status,
                finished=n,
                passed=ok,
                failed=n - ok,
                clean=clean,
                remaining=total - n,
                responses=responses,
                tokens=tokens,
                reasons=counts,
            )
        ),
    )


async def run(args, folder, cases):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    key = key_from_project()
    svc = Bench(key, folder)
    status = local("status")
    if not (
        status["connected"]
        and status["default_model"] == MODEL
        and status["default_base_url"] == BASE
        and status["server_llm_configured"]
        and set(status["tools"]) == svc.enabled_tasks
    ):
        raise RuntimeError("Unexpected service configuration")
    gateway = Gateway(args.rpm, key)
    urllib.request.urlopen = gateway
    archive = folder / "records"
    archive.mkdir(exist_ok=True)
    rows = []
    todo = asyncio.Queue()
    for case in cases:
        result = archive / (case["id"] + ".json")
        if result.exists():
            row = json.loads(result.read_text())
            if any(row[k] != case[k] for k in case):
                raise ValueError("Checkpoint differs from sample")
            rows.append(row)
        else:
            todo.put_nowait(case)
    report(folder, rows, "准备中", cases)
    print(
        stamp(), "Sage only", BASE, MODEL, "enabled", len(svc.enabled_tasks), "remaining", todo.qsize()
    )
    svc._heavy_sem = asyncio.Semaphore(1)
    env = {
        k: v
        for k, v in os.environ.items()
        if not any(part in k.upper() for part in ("API_KEY", "TOKEN", "SECRET", "PASSWORD"))
    }
    params = StdioServerParameters(command=sys.executable, args=["-m", "openmolspec.mcp"], env=env)
    async with (
        stdio_client(params) as streams,
        ClientSession(*streams, read_timeout_seconds=600) as session,
    ):
        await session.initialize()

        async def worker():
            while not gateway.stop and not todo.empty():
                case = todo.get_nowait()
                rid = str(uuid.uuid4())
                prompt = case["prompt"]
                trace = []
                TRACE.set(trace)
                start = time.monotonic()
                payload = {"kind": "agent", "prompt": prompt, "history": []}
                # Explicit single-model provider mode disables the normal multi-model pool.
                svc._ephemeral_providers[rid] = dict(model=MODEL, base_url=BASE, api_key=key)
                with svc.lock, svc.db:
                    svc.db.execute(
                        "insert into runs values (?,?,'running',?,null,null)",
                        (rid, json.dumps(payload), time.time()),
                    )
                print(stamp(), "start", case["id"])
                try:
                    out = await svc.agent(session, rid, payload)
                    svc._finish_run(rid, out)
                except Exception as exc:
                    error = (str(exc) or type(exc).__name__).replace(key, "[redacted]")[:400]
                    with svc.lock, svc.db:
                        svc.db.execute(
                            "update runs set status='failed',error=? where id=?", (error, rid)
                        )
                job = svc.get(rid)
                row = {
                    **case,
                    **grade(case, job, trace),
                    "finished_at": stamp(),
                    "seconds": round(time.monotonic() - start, 2),
                }
                with svc.lock, svc.db:
                    svc.db.execute("delete from runs where id=?", (rid,))
                if not trace or not any(t.get("http") == 200 for t in trace):
                    with (folder / "incomplete.jsonl").open("a") as f:
                        f.write(json.dumps(row, ensure_ascii=False).replace(key, "[redacted]") + "\n")
                    if not trace:
                        gateway.stop = "no model request"
                    else:
                        todo.put_nowait(case)
                    print(stamp(), "not counted", case["id"], row["error"], row["provider_error"])
                    continue
                text = json_text(row).replace(key, "[redacted]")
                atomic(archive / (case["id"] + ".json"), text)
                rows.append(row)
                report(folder, rows, "抽测中", cases)
                print(
                    stamp(),
                    len(rows),
                    case["id"],
                    row["passed"],
                    row["reasons"],
                    row["seconds"],
                    row["tokens"],
                )

        report(folder, rows, "抽测中", cases)
        await asyncio.gather(*(worker() for _ in range(args.workers)))
        report(folder, rows, gateway.stop or "已结束", cases)
        print(stamp(), "finished", len(rows), "passed", sum(r["passed"] for r in rows), gateway.stop)
        if gateway.stop:
            raise RuntimeError(gateway.stop)
    svc.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--only", nargs="+", help="Original sample IDs for a separate retest directory")
    parser.add_argument("--workers", type=int, default=10, choices=range(1, 21))
    parser.add_argument("--rpm", type=int, default=36, choices=range(1, 46))
    args = parser.parse_args()
    os.umask(0o077)
    folder = args.directory.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cases = draw_sample()
        raw = json_text(cases)
        if sha(raw) != SAMPLE_SHA:
            raise ValueError("Input matrix changed")
        if args.only:
            selected = set(args.only)
            cases = [c for c in cases if c["id"] in selected]
            if len(cases) != len(selected):
                parser.error("Unknown sample ID")
        if (folder / "source.sha256").exists() and (folder / "source.sha256").read_text().strip() != sha(
            Path(serve.__file__).read_text()
        ):
            parser.error("Use a new directory when the service changes")
        atomic(folder / "sample.json", raw)
        atomic(folder / "source.sha256", sha(Path(serve.__file__).read_text()) + "\n")
        asyncio.run(run(args, folder, cases))


if __name__ == "__main__":
    main()
