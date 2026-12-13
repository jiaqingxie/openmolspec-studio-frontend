#!/usr/bin/env python3
"""Multi-LLM Evaluation Driver for MindSpec Agent-Bench (N=80) & Unseen Patent SMILES (N=32).

Runs any OpenAI-compatible model endpoint through either:
  - Full MindSpec Agent Harness (Stage-1 + Stage-2 Pre-Harness + MCP + Warm Pool)
  - Raw MCP Ablation (MCP tools exposed directly, Pre-Harness disabled)
  - Vanilla Unseen SMILES Grounding (N=32, no tools)
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
from scipy.optimize import linear_sum_assignment

STUDIO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STUDIO / "scripts"))
from run_mindspec_agent_bench import LOCAL_OPENER, TOKENPLAN_URL, TASKS, run_mindspec_agent


def cached_records(path: Path, identity: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Resume only successful cases from the same model, service, mode and task set."""
    if not path.exists():
        return {}
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(report, dict) or report.get("identity") != identity:
        return {}
    return {row["id"]: row for row in report.get("records") or []
            if isinstance(row, dict) and row.get("id") is not None
            and (row.get("mae_ppm") is not None if identity["mode"] == "unseen32"
                 else row.get("status") == "completed" and row.get("route_ok") is True)}


def task_digest(tasks) -> str:
    return hashlib.sha256(json.dumps(tasks, sort_keys=True).encode()).hexdigest()


def summarize_agent_rows(rows: list[dict[str, Any]], model_label: str, mode: str) -> dict[str, Any]:
    cats = {}
    for c in sorted({r["cat"] for r in rows}):
        sub = [r for r in rows if r["cat"] == c]
        lats = sorted(r["latency_ms"] for r in sub)
        cats[c] = {
            "n": len(sub),
            "route_pass": sum(1 for r in sub if r["route_ok"]),
            "route_rate_pct": round(100.0 * sum(1 for r in sub if r["route_ok"]) / max(1, len(sub)), 1),
            "completed": sum(1 for r in sub if r["ok"]),
            "completed_rate_pct": round(100.0 * sum(1 for r in sub if r["ok"]) / max(1, len(sub)), 1),
            "p50_ms": round(float(np.median(lats)), 1) if lats else None,
        }
    all_lats = sorted(r["latency_ms"] for r in rows)
    return {
        "model": model_label,
        "mode": mode,
        "total": len(rows),
        "llm_responses": sum(bool(r.get("llm_response")) for r in rows),
        "route_pass": sum(1 for r in rows if r["route_ok"]),
        "route_rate_pct": round(100.0 * sum(1 for r in rows if r["route_ok"]) / max(1, len(rows)), 1),
        "completed": sum(1 for r in rows if r["ok"]),
        "completed_rate_pct": round(100.0 * sum(1 for r in rows if r["ok"]) / max(1, len(rows)), 1),
        "p50_ms": round(float(np.median(all_lats)), 1) if all_lats else None,
        "by_category": cats,
    }


def run_unseen32_api(base_url: str, api_key: str, model: str, out_path: Path, max_tokens: int = 16384) -> None:
    cohort = json.loads((STUDIO / "results/mindspec_unseen_grounding_32.json").read_text(encoding="utf-8"))["records"]
    identity = {"mode": "unseen32", "model": model, "tasks": task_digest(cohort),
                "base_url": base_url.rstrip("/"), "max_tokens": max_tokens}
    prev_map = cached_records(out_path, identity)
    sys_prompt = (
        'You are a molecular spectroscopy assistant. Return ONLY valid JSON '
        '{"shifts_ppm": [float, ...]} listing your predicted NMR chemical shifts in ppm '
        'for the given SMILES. No prose.'
    )

    def _one(rec):
        if rec["id"] in prev_map:
            return prev_map[rec["id"]]
        body = json.dumps({
            "model": model,
            "temperature": 0.0,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": f"Predict the {rec['nucleus']} NMR chemical shifts (in ppm) for SMILES: {rec['smiles']}"},
            ],
        }).encode("utf-8")
        req = urllib.request.Request(
            base_url.rstrip("/") + "/chat/completions",
            data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        txt = ""
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            txt = data["choices"][0]["message"].get("content") or ""
        except Exception as e:
            return {**rec, "pred_ppm": [], "mae_ppm": None, "error": str(e)[:180]}
        cleaned = re.sub(r"<think>.*?</think>", "", txt, flags=re.S).strip() or txt
        vals: list[float] = []
        for m in re.finditer(r"\{[^{}]*\"shifts_ppm\"[^{}]*\}", cleaned, flags=re.S):
            try:
                obj = json.loads(m.group(0))
                cand = [float(x) for x in obj.get("shifts_ppm", [])]
                if cand:
                    vals = cand
            except Exception:
                pass
        if not vals:
            m = re.search(r"\"shifts_ppm\"\s*:\s*\[([^\]]+)\]", cleaned, flags=re.S)
            if m:
                vals = [float(x) for x in re.findall(r"[+-]?\d+(?:\.\d+)?", m.group(1))]
        uniq: list[float] = []
        for v in sorted(vals):
            if not uniq or abs(v - uniq[-1]) > 0.05:
                uniq.append(v)
        mae = None
        if uniq and rec["ref_ppm"]:
            p = np.array(sorted(uniq), dtype=np.float64)
            t = np.array(sorted(rec["ref_ppm"]), dtype=np.float64)
            cost = np.abs(t[:, None] - p[None, :])
            ri, ci = linear_sum_assignment(cost)
            mae = round(float(np.mean(cost[ri, ci])), 3)
        return {"id": rec["id"], "nucleus": rec["nucleus"], "smiles": rec["smiles"], "ref_ppm": rec["ref_ppm"], "pred_ppm": uniq, "mae_ppm": mae}

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        rows = list(ex.map(_one, cohort))

    def _agg(fn):
        v = [r["mae_ppm"] for r in rows if fn(r) and r["mae_ppm"] is not None]
        tot = sum(1 for r in rows if fn(r))
        return {"valid": len(v), "total": tot, "mae_ppm": round(float(np.mean(v)), 3) if v else None}

    summary = {
        "model": model,
        "1H": _agg(lambda r: r["nucleus"] == "1H"),
        "13C": _agg(lambda r: r["nucleus"] == "13C"),
        "heteronuclear": _agg(lambda r: r["nucleus"] in ("19F", "31P", "11B", "29Si")),
        "overall_valid": sum(1 for r in rows if r["mae_ppm"] is not None),
        "overall_total": len(rows),
    }
    out_path.write_text(json.dumps({"identity": identity, "summary": summary, "records": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[UNSEEN-32 {model}] {summary}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api-url", default="http://127.0.0.1:18725")
    ap.add_argument("--model-label", required=True)
    ap.add_argument("--mode", choices=["harness", "raw_mcp", "unseen32"], required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=720)
    ap.add_argument("--llm-base-url", default=TOKENPLAN_URL)
    ap.add_argument("--llm-model", default="Sage-A1.5")
    args = ap.parse_args()

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if args.mode == "unseen32":
        endpoint = args.llm_base_url.rstrip("/")
        if endpoint == TOKENPLAN_URL:
            api_key = os.environ.get("TOKENPLAN_API_KEY")
            if not api_key:
                ap.error("TokenPlan requires TOKENPLAN_API_KEY")
        elif endpoint == "https://api.deepseek.com/v1":
            api_key = os.environ.get("DEEPSEEK_API_KEY")
            if not api_key:
                ap.error("The selected endpoint requires DEEPSEEK_API_KEY")
        else:
            api_key = os.environ.get("OPENAI_API_KEY") or "EMPTY"
        run_unseen32_api(args.llm_base_url, api_key, args.llm_model, out_path)
        return

    args.api_url = args.api_url.rstrip("/")
    with LOCAL_OPENER.open(f"{args.api_url}/api/status", timeout=10) as response:
        service = json.load(response)
    if not (service.get("connected") and service.get("server_llm_configured")
            and service.get("default_model") and service.get("default_base_url")):
        ap.error("The local model service is unavailable or unconfigured")
    if service.get("benchmark_mode", "harness") != args.mode:
        ap.error("The running service does not match the requested benchmark mode")
    if (service["default_base_url"].rstrip("/") != args.llm_base_url.rstrip("/")
            or service["default_model"] != args.llm_model):
        ap.error("The configured provider or model does not match --llm-base-url and --llm-model")
    identity = {"mode": args.mode, "model": service["default_model"], "label": args.model_label,
                "base_url": service["default_base_url"], "api_url": args.api_url, "tasks": task_digest(TASKS)}
    existing = cached_records(out_path, identity)

    todo = [t for t in TASKS if t["id"] not in existing]
    print(f"[{args.model_label} | {args.mode}] Running {len(todo)}/{len(TASKS)} tasks against {args.api_url} (workers={args.workers})", flush=True)

    rows_map = dict(existing)
    if todo:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(run_mindspec_agent, t, args.api_url, args.timeout): t for t in todo}
            for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
                r = fut.result()
                rows_map[r["id"]] = r
                if i % 8 == 0 or i == len(todo):
                    ordered = [rows_map[t["id"]] for t in TASKS if t["id"] in rows_map]
                    p = sum(1 for x in ordered if x["route_ok"])
                    c = sum(1 for x in ordered if x["ok"])
                    print(f"  [{i:2d}/{len(todo)}] done={len(ordered)}/{len(TASKS)} | route_pass={p} | completed={c} | last={r['id']} ok={r['route_ok']} tools={r['tools_called']}", flush=True)
                    summary = summarize_agent_rows(ordered, args.model_label, args.mode)
                    out_path.write_text(json.dumps({"identity": identity, "summary": summary, "records": ordered}, indent=2, ensure_ascii=False), encoding="utf-8")

    ordered = [rows_map[t["id"]] for t in TASKS if t["id"] in rows_map]
    summary = summarize_agent_rows(ordered, args.model_label, args.mode)
    out_path.write_text(json.dumps({"identity": identity, "summary": summary, "records": ordered}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n=== SUMMARY [{args.model_label} | {args.mode}] ===", flush=True)
    print(f"  Overall: route={summary['route_rate_pct']}% ({summary['route_pass']}/{summary['total']}) | completed={summary['completed_rate_pct']}% | P50={summary['p50_ms']} ms", flush=True)
    for k, v in summary["by_category"].items():
        print(f"    {k:20s}: route={v['route_rate_pct']:5.1f}% ({v['route_pass']:2d}/{v['n']}) | comp={v['completed_rate_pct']:5.1f}% | P50={v['p50_ms']}ms", flush=True)


if __name__ == "__main__":
    main()
