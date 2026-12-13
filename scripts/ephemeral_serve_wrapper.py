#!/usr/bin/env python3
"""Launch an isolated benchmark server using the production Harness by default.

OMS_DISABLE_PREHARNESS=1 selects the separate raw MCP comparison.
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
from pathlib import Path
import sys
import threading
import urllib.parse
import urllib.request

STUDIO = str(Path(__file__).resolve().parents[1])
if STUDIO not in sys.path:
    sys.path.insert(0, STUDIO)

import online_api.serve as srv

LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class BenchmarkService(srv.Service):
    benchmark_mode = "harness"

    def status(self):
        return {**super().status(), "benchmark_mode": self.benchmark_mode}

    def completion_stream(self, run_id, messages, tools, provider=None, step=1, tool_choice=None, *, cancelled=None,
                          defer_display=False):
        provider = provider or {}
        base_url = provider.get("base_url") or self.args.base_url
        model = provider.get("model") or self.args.model
        local = urllib.parse.urlsplit(base_url).hostname in {"127.0.0.1", "localhost", "::1"}
        # TokenPlan uses the exact production transport, including cancellation and failover.
        if srv._is_tokenplan(base_url) or (not local and "reasoner" not in model.lower()):
            return super().completion_stream(run_id, messages, tools, provider, step, tool_choice,
                                             cancelled=cancelled, **({"defer_display":True} if defer_display else {}))
        if cancelled and cancelled.is_set():
            raise srv._ProviderError("Model request cancelled")
        key = provider.get("api_key") or self.key or "EMPTY"
        body = {"model": model, "messages": messages, "max_tokens": 2048 if local else 6144, "stream": False}
        if tools:
            body["tools"] = tools
            if tool_choice is not None:
                body["tool_choice"] = tool_choice
        if local:
            body["temperature"] = 0.1
            if "qwen3" in model.lower():
                body["chat_template_kwargs"] = {"enable_thinking": False}
        req = urllib.request.Request(
            base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
            method="POST",
        )
        opener = LOCAL_OPENER.open if local else urllib.request.urlopen
        with opener(req, timeout=180) as resp:
            return json.load(resp)


class RawMCPService(BenchmarkService):
    benchmark_mode = "raw_mcp"

    async def _run_agent(self, session, run_id, payload, progress):
        provider = self._ephemeral_providers.pop(run_id, None)
        effective_key = (provider or {}).get("api_key") or self.key
        effective_model = (provider or {}).get("model") or self.args.model
        if not effective_key:
            raise ValueError("Raw MCP evaluation requires a model API key")

        self.event(run_id, "status", {"stage": "connecting", "label": f"Connecting {effective_model} and MCP tools"})
        listing = await session.list_tools()
        definitions = []
        for tool in listing.tools:
            schema = copy.deepcopy(tool.input_schema)
            schema.get("properties", {}).pop("model_settings", None)
            schema["required"] = [n for n in schema.get("required", []) if n != "model_settings"]
            if "task" in schema.get("properties", {}):
                schema["properties"]["task"]["enum"] = sorted(srv.TASKS & self.enabled_tasks)
            definitions.append({
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": schema,
                },
            })
        if self._cached_catalog is None:
            self._cached_catalog = await self.call(session, run_id, "spectra_tasks", {})

        messages = [{"role": "system", "content": srv.SYSTEM}]
        messages.append({
            "role": "system",
            "content": "Currently available MCP tasks: " + json.dumps(self._cached_catalog, ensure_ascii=False),
        })
        for turn in payload.get("history") or []:
            messages.append({"role": turn["role"], "content": turn["content"]})
        messages.append({"role": "user", "content": payload["prompt"]})

        usage = []
        all_tool_results = progress.results
        tasks = []
        served = []
        cancelled = threading.Event()
        all_reasoning = []
        try:
            for step in range(6):
                try:
                    answer = await asyncio.to_thread(self.completion_stream, run_id, messages, definitions, provider, step + 1,
                                                     cancelled=cancelled)
                    message = srv._completion_message(answer)
                except Exception as exc:
                    msg = str(exc)
                    if effective_key:
                        msg = msg.replace(effective_key, "[redacted]")
                    raise ValueError(f"Model API error ({effective_model}): {msg[:400]}")
                usage.append(answer.get("usage", {}))
                served.append(answer.get("served_model") or effective_model)
                rc = (message.get("reasoning_content") or "").strip()
                if rc:
                    all_reasoning.append(rc)
                calls = message.get("tool_calls") or []
                public = {"role": "assistant", "content": message.get("content") or ""}
                if calls:
                    public["tool_calls"] = calls
                if rc:
                    public["reasoning_content"] = rc
                messages.append(public)
                if not calls:
                    text = public["content"].strip()
                    if not text:
                        raise ValueError("The model did not return an answer")
                    self.event(run_id, "answer", {"content": text})
                    out = {
                        "answer": text,
                        "reasoning": "\n\n".join(all_reasoning),
                        "model": served[-1],
                        "served_models": served,
                        "tasks": tasks,
                        "usage": usage,
                        "transport": "Raw MCP (No Pre-Harness)",
                    }
                    if all_tool_results:
                        out["result"] = all_tool_results[0]
                        out["results"] = all_tool_results
                    return out
                if len(calls) > 6:
                    raise ValueError("Too many tool requests in one step")
                for part in calls:
                    name = part["function"]["name"]
                    raw_args = part["function"].get("arguments") or "{}"
                    if isinstance(raw_args, dict):
                        arguments = raw_args
                    else:
                        try:
                            arguments = json.loads(raw_args)
                        except Exception:
                            arguments = {}
                    try:
                        if not isinstance(arguments, dict):
                            raise ValueError("Tool arguments must be an object")
                        if name in ("spectra_verify_closed_loop", "spectra_predict"):
                            verify = name == "spectra_verify_closed_loop"
                            task = "nmr.verify.closed_loop" if verify else arguments.get("task")
                            if task not in self.enabled_tasks:
                                raise ValueError("The requested task is unavailable")
                            inputs = srv.public_inputs(arguments if verify else arguments.get("inputs") or {}, task)
                            value = await self.tool(session, run_id, {"task": task, "inputs": inputs})
                            result = {"completed": True, "task": task, "result": srv._prediction_value(value)}
                            tasks.append(task)
                            all_tool_results.append(result["result"])
                            progress.outcomes.append({"task": task, "status": "completed", "inputs": inputs})
                        else:
                            result = await self.call(session, run_id, name, arguments)
                    except (ValueError, KeyError, TypeError) as error:
                        result = {"error": str(error), "available_tasks": sorted(srv.TASKS & self.enabled_tasks)}
                        self.event(run_id, "tool_error", {"name": name, "error": str(error)})
                    encoded = srv.model_tool_message(result)
                    messages.append({"role": "tool", "tool_call_id": part["id"], "content": encoded})
            raise ValueError("The agent reached its step limit.")
        finally:
            cancelled.set()
            self._live_stream.pop(run_id, None)


if __name__ == "__main__":
    service_class = RawMCPService if os.environ.get("OMS_DISABLE_PREHARNESS") == "1" else BenchmarkService
    print(f"[WRAPPER] Mode {service_class.benchmark_mode}", flush=True)
    srv.main(service_class)
