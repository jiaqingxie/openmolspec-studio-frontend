"""High-intensity automated QA & integration tests for MindSpec Agent Harness + DeepSeek SSE streaming.

Covers:
  1. 35+ Chinese/English/SMILES molecule recognition & boundary anti-misidentification cases
  2. Multi-task intent planning & general chemistry Q&A routing
  3. Protocol-exact DeepSeek SSE streaming (reasoning_content + content + multi-tool calls)
  4. API key redaction & error resilience
  5. Natural-language ('输出人话') summary quality assertions
"""
from __future__ import annotations

import asyncio
from io import BytesIO
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from online_api import serve


# ---------------------------------------------------------------------------
# 1. Molecule Recognition & Boundary Anti-Misidentification (30+ cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "prompt,expected_smiles",
    [
        ("预测苯甲酸的C谱和H谱", "O=C(O)c1ccccc1"),
        ("预测对苯二甲酸的13C", "O=C(O)c1ccc(C(=O)O)cc1"),
        ("邻苯二甲酸的 1H 氢谱", "O=C(O)c1ccccc1C(=O)O"),
        ("间苯二甲酸的碳谱", "O=C(O)c1cccc(C(=O)O)c1"),
        ("对氟苯甲酸的19F和1H谱", "O=C(O)c1ccc(F)cc1"),
        ("对氯苯甲酸 13C", "O=C(O)c1ccc(Cl)cc1"),
        ("对硝基苯甲酸 1H", "O=C(O)c1ccc([N+](=O)[O-])cc1"),
        ("水杨酸的氢谱和积分", "O=C(O)c1ccccc1O"),
        ("乙酰水杨酸 1H NMR", "CC(=O)Oc1ccccc1C(=O)O"),
        ("阿司匹林的1H和13C", "CC(=O)Oc1ccccc1C(=O)O"),
        ("布洛芬的氢谱和积分", "CC(C)Cc1ccc(C(C)C(=O)O)cc1"),
        ("咖啡因的碳谱", "Cn1cnc2c1c(=O)n(C)c(=O)n2C"),
        ("预测纯苯的13C碳谱", "c1ccccc1"),
        ("苯 的 1H NMR", "c1ccccc1"),
        ("甲苯的氢谱", "Cc1ccccc1"),
        ("对二甲苯的13C", "Cc1ccc(C)cc1"),
        ("三苯基膦的31P磷谱", "c1ccc(P(c2ccccc2)c2ccccc2)cc1"),
        ("氟苯的19F氟谱", "Fc1ccccc1"),
        ("苯硼酸的11B硼谱", "OB(O)c1ccccc1"),
        ("四甲基硅烷的29Si硅谱", "C[Si](C)(C)C"),
        ("二甲基亚砜的13C", "CS(C)=O"),
        ("四氢呋喃的1H", "C1CCOC1"),
        ("Predict 1H and 13C NMR of terephthalic acid", "O=C(O)c1ccc(C(=O)O)cc1"),
        ("Predict 13C NMR of benzoic acid in DMSO-d6", "O=C(O)c1ccccc1"),
        ("Predict 1H NMR of CC(=O)Oc1ccccc1C(=O)O", "CC(=O)Oc1ccccc1C(=O)O"),
        ("预测乙醇 (CCO) 的 13C NMR 碳谱。", "CCO"),
        ("预测丁腈 CCCC#N 的 HSQC", "CCCC#N"),
        ("乙酸乙酯的氢谱", "CCOC(C)=O"),
        ("香草醛的氢谱和碳谱", "COc1cc(C=O)ccc1O"),
        ("槲皮素的13C碳谱", "O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12"),
    ],
)
def test_molecule_recognition_exact(prompt, expected_smiles):
    smi, label, unresolved = serve._extract_molecule_from_prompt(serve._normalize_text(prompt), None)
    assert smi == expected_smiles, f"Prompt={prompt!r} -> got {smi!r} (label={label!r}, unresolved={unresolved!r})"


@pytest.mark.parametrize(
    "bad_prompt",
    [
        "预测未知瞎编苯环酸的13C",
        "预测某虚构甲苯酮酯的1H",
        "预测奇怪多苯杂环素的碳谱",
    ],
)
def test_unknown_chinese_molecule_never_guesses_benzene(bad_prompt):
    smi, label, unresolved = serve._extract_molecule_from_prompt(serve._normalize_text(bad_prompt), None)
    assert smi != "c1ccccc1", f"Must NEVER misidentify {bad_prompt!r} as benzene!"
    assert smi is None and unresolved is not None


# ---------------------------------------------------------------------------
# 2. 2-Step Harness Input Recognition + Multi-Task Planning
# ---------------------------------------------------------------------------
class _DummyService(serve.Service):
    """Lightweight harness harness stub for testing _analyze_harness_input & completion_stream without spawning MCP."""

    def __init__(self):
        self.events = []
        self.enabled_tasks = serve.TASKS.copy()
        self._model_cooldown = {}
        self._ephemeral_providers = {}
        self._live_stream = {}
        self.key = "sk-test-secret-do-not-leak-99999"
        self.args = SimpleNamespace(base_url="http://127.0.0.1:0/v1", model="deepseek-v4.1-flash")

    def event(self, run_id, kind, data):
        self.events.append((run_id, kind, data))


@pytest.mark.parametrize(
    "prompt,has_llm,expected_tasks,expected_mode",
    [
        ("预测苯甲酸的C谱和H谱", False, ["nmr.forward.1H", "nmr.forward.13C"], "spectroscopy_tools"),
        ("预测对苯二甲酸的13C", False, ["nmr.forward.13C"], "spectroscopy_tools"),
        ("预测布洛芬的1H氢谱、13C碳谱和HSQC", False, ["nmr.hsqc.transpeaknet", "nmr.forward.1H", "nmr.forward.13C"], "spectroscopy_tools"),
        ("预测三苯基膦的31P磷谱", False, ["nmr.forward.31P"], "spectroscopy_tools"),
        ("预测对氟苯甲酸的19F和1H谱", False, ["nmr.forward.1H", "nmr.forward.19F"], "spectroscopy_tools"),
        ("预测苯甲酸的核磁", False, ["nmr.forward.1H", "nmr.forward.13C"], "spectroscopy_tools"),
        ("为什么对苯二甲酸熔点这么高？", True, [], "general_qa"),
        ("解释一下芳香环去屏蔽效应的原理", True, [], "general_qa"),
        ("预测苯甲酸的C谱和H谱并解释邻位氢为何偏低场", True, ["nmr.forward.1H", "nmr.forward.13C"], "hybrid_mcp_llm"),
    ],
)
def test_two_step_harness_planning(prompt, has_llm, expected_tasks, expected_mode):
    svc = _DummyService()
    info = svc._analyze_harness_input("run-1", prompt, has_llm=has_llm)
    got_tasks = [t for t, _ in info["plan"]]
    assert got_tasks == expected_tasks
    assert info["mode"] == expected_mode
    stages = [d for _, k, d in svc.events if k == "harness_stage"]
    assert len(stages) == 2
    assert stages[0]["step"] == 1 and stages[0]["key"] == "input_recognition"
    assert stages[1]["step"] == 2 and stages[1]["key"] == "task_planning"


@pytest.mark.parametrize("prompt,task", [
    ("预测乙醇的偶极矩", "vibrational.dipole"),
    ("预测乙醇的极化率", "vibrational.polarizability"),
    ("Predict the UV-Vis spectrum of ethanol", "uvvis.forward"),
    ("Predict the HPLC retention time of ethanol", "chromatography.hplc_rt"),
    ("Predict NOE of ethanol", "nmr.relaxation.noe_t1_forward"),
])
def test_property_task_uses_registered_route(prompt, task):
    service = _DummyService()
    info = service._analyze_harness_input("test", prompt, has_llm=True)
    assert info["requested_task_names"] == [task]
    assert info["plan"] == [(task, {"smiles": "CCO"})]
    service.enabled_tasks.remove(task)
    assert service._analyze_harness_input("test", prompt)["plan"] == []


@pytest.mark.parametrize("prompt,expected", [
    ("Assign ethanol peaks: 1H: 1.2, 3.6 ppm; 13C: 12.0, 58.0 ppm",
     {"1H": [1.2, 3.6], "13C": [12.0, 58.0]}),
    ("归属乙醇的¹³C峰：12.0、58.0 ppm；¹H峰：1.2、3.6 ppm",
     {"13C": [12.0, 58.0], "1H": [1.2, 3.6]}),
    ("Assign the 13C peak of ethanol at 58.0 ppm", {"13C": [58.0]}),
    ("Assign ethanol 1H peaks: −.25, 1.2e1, .5 ppm", {"1H": [-.25, 12., .5]}),
    ('归属 {"smiles":"CCO","nmr_c":[12,58],"nmr_h":[1.2]}', {"13C": [12, 58], "1H": [1.2]}),
])
def test_assignment_preserves_measured_peaks(prompt, expected):
    service = _DummyService()
    info = service._analyze_harness_input("test", prompt, has_llm=True)
    assert info["requested_task_names"] == ["nmr.assignment"]
    assert {inputs["nucleus"]: inputs["peaks_ppm"] for task, inputs in info["plan"]
            if task == "nmr.assignment"} == expected
    assert not info["chain_assign"] and not info["needs_peak_labels"]


@pytest.mark.parametrize("key", [None, "test-key"])
def test_unlabelled_mixed_peaks_request_clarification(key):
    service = _DummyService()
    service.key = key
    result = asyncio.run(service.agent(None, "test", {"prompt": "乙醇的C谱和H谱峰归属：1.2, 12, 58"}))
    assert result["tasks"] == [] and "分别标注" in result["answer"]


def test_assignment_without_measured_peaks_still_predicts_first():
    info = _DummyService()._analyze_harness_input("test", "Assign 13C peaks of ethanol at 400 MHz in CDCl3")
    assert info["chain_assign"]
    assert info["plan"] == [("nmr.forward.13C", {"smiles": "CCO", "solvent": "CDCl3"})]


# ---------------------------------------------------------------------------
# 3. Protocol-Exact DeepSeek SSE Streaming (Reasoning + Multi-Tool + Answer)
# ---------------------------------------------------------------------------
def _start_mock_deepseek_server(mode: str):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            assert body.get("stream") is True, "Harness must request stream=True for real-time DeepSeek output!"
            if mode == "error_500":
                self.send_response(500)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"Upstream failure for sk-test-secret-do-not-leak-99999")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.end_headers()

            if mode == "tool_calls":
                chunks = [
                    {"choices": [{"delta": {"reasoning_content": "先识别苯甲酸为 O=C(O)c1ccccc1，"}}]},
                    {"choices": [{"delta": {"reasoning_content": "同时需要调用 1H 和 13C 两个 MCP 工具。"}}]},
                    {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1h", "function": {"name": "spectra_predict", "arguments": '{"task":"nmr.forward.1H",'}}]}}]},
                    {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '"inputs":{"smiles":"O=C(O)c1ccccc1"}}'}}]}}]},
                    {"choices": [{"delta": {"tool_calls": [{"index": 1, "id": "call_13c", "function": {"name": "spectra_predict", "arguments": '{"task":"nmr.forward.13C","inputs":{"smiles":"O=C(O)c1ccccc1"}}'}}]}}]},
                ]
            else:
                chunks = [
                    {"choices": [{"delta": {"reasoning_content": "分析对苯二甲酸的分子对称性与双羧基氢键网络。"}}]},
                    {"choices": [{"delta": {"content": "对苯二甲酸（`O=C(O)c1ccc(C(=O)O)cc1`）熔点高达约 300 °C（升华），"}}]},
                    {"choices": [{"delta": {"content": "主要因为分子高度对称，两端羧基可形成规整的分子间氢键链。"}}]},
                ]
            for ch in chunks:
                self.wfile.write(("data: " + json.dumps(ch, ensure_ascii=False) + "\n\n").encode("utf-8"))
                self.wfile.flush()
                time.sleep(0.01)
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, srv.server_port


@pytest.mark.parametrize('end', [
    b'',
    b'data: {"error":{"message":"stream failed"}}\n\n',
    b'data: {"choices":[{"finish_reason":"length"}]}\n\n',
    b'data: {"choices":[\n\ndata: [DONE]\n\n',
])
def test_incomplete_sse_never_submits_partial_tool_calls(monkeypatch, end):
    service = _DummyService()
    call = {'index':0, 'function':{'name':'spectra_predict', 'arguments':'{"task":"uvvis.forward"}'}}
    chunk = {'choices':[{'delta':{'content':'partial text', 'tool_calls':[call]}}]}
    stream = BytesIO(b'data: ' + json.dumps(chunk).encode() + b'\n\n' + end)
    stream.headers = {'Content-Type':'text/event-stream'}
    monkeypatch.setattr(serve.urllib.request, 'urlopen', lambda *a, **kw: stream)
    with pytest.raises(RuntimeError):
        service.completion_stream('run', [], [])


@pytest.mark.parametrize('choices', [
    'wrong', ['wrong'], [{'delta':'wrong'}],
    [{'delta':{'content':['wrong']}}], [{'delta':{'tool_calls':['wrong']}}],
    [{'delta':{'tool_calls':[{'index':-1}]}}],
    [{'delta':{'tool_calls':[{'function':'wrong'}]}}],
    [{'delta':{'tool_calls':[{'function':{'arguments':{'smiles':'CCO'}}}]}}],
])
def test_malformed_sse_is_a_provider_error_before_dispatch(monkeypatch, choices):
    stream = BytesIO(b'data: ' + json.dumps({'choices':choices}).encode() + b'\n\ndata: [DONE]\n\n')
    stream.headers = {'Content-Type':'text/event-stream'}
    monkeypatch.setattr(serve.urllib.request, 'urlopen', lambda *a, **kw: stream)
    with pytest.raises(serve._ProviderError, match='Invalid model stream'):
        _DummyService().completion_stream('run', [], [])


def test_unchecked_spectrum_text_stays_out_of_live_preview(monkeypatch):
    stream = BytesIO(b'data: {"choices":[{"delta":{"content":"guess","reasoning_content":"draft"},"finish_reason":"stop"}]}\n\n')
    stream.headers = {'Content-Type':'text/event-stream'}
    monkeypatch.setattr(serve.urllib.request, 'urlopen', lambda *a, **kw: stream)
    service = _DummyService()
    answer = service.completion_stream('run', [], [], defer_display=True)
    assert answer['choices'][0]['message']['content'] == 'guess'
    assert not service._live_stream['run']['content'] and not service._live_stream['run']['reasoning']


def test_provider_finish_marker_without_done_is_complete(monkeypatch):
    stream = BytesIO(b'data: {"choices":[{"delta":{"content":"final"},"finish_reason":"stop"}]}\n\n')
    stream.headers = {'Content-Type':'text/event-stream'}
    monkeypatch.setattr(serve.urllib.request, 'urlopen', lambda *a, **kw: stream)
    service = _DummyService()
    answer = service.completion_stream('run', [], [])
    assert answer['choices'][0]['message']['content'] == 'final'


def test_tokenplan_failover_keeps_the_same_api(monkeypatch):
    svc = _DummyService()
    svc.args.base_url = serve.TOKENPLAN_BASE_URL
    svc.args.model = serve.TOKENPLAN_MODEL
    requests = []

    def respond(req, timeout):
        requests.append((req.full_url, json.loads(req.data)['model']))
        if len(requests) == 1:
            raise TimeoutError('stream stalled')
        stream = BytesIO(b'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\n')
        stream.headers = {'Content-Type':'text/event-stream'}
        return stream

    monkeypatch.setattr(serve.urllib.request, 'urlopen', respond)
    answer = svc.completion_stream('run', [], [])
    endpoint = 'https://discovery-api.intern-ai.org.cn/v1/chat/completions'
    assert requests == [(endpoint, 'Sage-A1.5'), (endpoint, 'intern-s2')]
    assert answer['served_model'] == 'intern-s2'


def test_http_errors_do_not_echo_any_part_of_a_key(monkeypatch):
    service = _DummyService()
    body = BytesIO(b'x' * 226 + service.key.encode())
    def reject(*args, **kwargs):
        raise serve.urllib.error.HTTPError('http://localhost', 400, 'Bad Request', {}, body)
    monkeypatch.setattr(serve.urllib.request, 'urlopen', reject)
    with pytest.raises(RuntimeError, match='HTTP 400') as exc:
        service.completion_stream('run', [], [])
    assert 'sk-test' not in str(exc.value) and body.closed


@pytest.mark.parametrize('calls', [
    [],
    [{'id':'one','function':{'name':'spectra_predict','arguments':'{}'}}] * 2,
    [{'id':'one','function':{'name':'spectra_predict','arguments':None}}],
])
def test_malformed_tool_call_batch_is_rejected_before_dispatch(calls):
    with pytest.raises(RuntimeError):
        serve._completion_message({'choices':[{'message':{'tool_calls':calls}, 'finish_reason':'tool_calls'}]})


def test_deepseek_sse_streaming_general_qa():
    srv, port = _start_mock_deepseek_server("general_qa")
    try:
        svc = _DummyService()
        prov = {"api_key": "sk-test-secret-do-not-leak-99999", "base_url": f"http://127.0.0.1:{port}/v1", "model": "deepseek-v4.1-flash"}
        ans = svc.completion_stream("run-qa", [{"role": "user", "content": "为什么对苯二甲酸熔点这么高？"}], [], provider=prov, step=1)
        msg = ans["choices"][0]["message"]
        assert "双羧基氢键" in msg["reasoning_content"]
        assert "对苯二甲酸" in msg["content"] and "氢键" in msg["content"]
        assert svc._live_stream["run-qa"]["streaming"] is False
    finally:
        srv.shutdown()


def test_deepseek_sse_streaming_multi_tool_calls():
    srv, port = _start_mock_deepseek_server("tool_calls")
    try:
        svc = _DummyService()
        prov = {"api_key": "sk-test-secret-do-not-leak-99999", "base_url": f"http://127.0.0.1:{port}/v1", "model": "deepseek-v4.1-flash"}
        ans = svc.completion_stream("run-tc", [{"role": "user", "content": "预测苯甲酸的C谱和H谱"}], [], provider=prov, step=1)
        msg = ans["choices"][0]["message"]
        assert "reasoning_content" in msg and "1H" in msg["reasoning_content"]
        calls = msg.get("tool_calls") or []
        assert len(calls) == 2
        assert json.loads(calls[0]["function"]["arguments"])["task"] == "nmr.forward.1H"
        assert json.loads(calls[1]["function"]["arguments"])["task"] == "nmr.forward.13C"
    finally:
        srv.shutdown()


def test_human_summary_helpers_produce_fluent_chinese_and_english():
    rec_1h = {
        "total_protons": 6,
        "peaks": [
            {"shift_ppm": 7.48, "integral": 2},
            {"shift_ppm": 8.05, "integral": 2},
            {"shift_ppm": 12.39, "integral": 1},
        ],
    }
    zh_1h = serve._summarize_1h_human("苯甲酸", rec_1h, True)
    en_1h = serve._summarize_1h_human("benzoic acid", rec_1h, False)
    assert "6H" in zh_1h and "芳香区" in zh_1h and "{" not in zh_1h
    assert "6H" in en_1h and "aromatic" in en_1h and "{" not in en_1h

    rec_13c = {"peaks": [{"shift_ppm": 128.4}, {"shift_ppm": 132.8}, {"shift_ppm": 167.4}]}
    zh_13c = serve._summarize_13c_human("苯甲酸", rec_13c, True)
    assert "羰基/羧基碳" in zh_13c and "芳环" in zh_13c and "{" not in zh_13c
