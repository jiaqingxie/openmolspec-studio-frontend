"""Offline checks for the TokenPlan benchmark and fragment representation."""
import io
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


def load_script(name):
    script = Path(__file__).resolve().parents[1] / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = load_script("run_mindspec_agent_bench")


def response(body):
    return io.BytesIO(json.dumps(body).encode())


@pytest.mark.parametrize('baseline', [True, False])
def test_benchmark_uses_server_credentials_unless_baseline_requested(tmp_path, monkeypatch, baseline):
    monkeypatch.setattr(bench, '__file__', str(tmp_path / 'scripts' / 'runner.py'))
    monkeypatch.setattr(bench, 'TASKS', [dict(id='Q', cat='C7_QA', exp_tools=[], prompt='hello')])
    monkeypatch.setattr(sys, 'argv', ['runner.py'] + (['--baseline'] if baseline else []))
    monkeypatch.setenv('OPENAI_API_KEY', 'unused')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'unused')
    monkeypatch.setenv('TOKENPLAN_API_KEY', 'example-token')
    open_local = Mock(side_effect=[
        response(dict(connected=True, server_llm_configured=True,
                      default_base_url=bench.TOKENPLAN_URL, default_model='Sage-A1.5')),
        response(dict(id='test')),
        response(dict(id='test', status='completed',
                      result=dict(answer='hello', tasks=[], transport='MCP + SSE', usage=[{'total_tokens':5}]))),
    ])
    monkeypatch.setattr(bench.LOCAL_OPENER, 'open', open_local)
    call = Mock(return_value=response({'choices':[{'message':{'content':'hello'}}]}))
    monkeypatch.setattr(bench.urllib.request, 'urlopen', call)
    bench.main()
    sent = json.loads(open_local.call_args_list[1].args[0].data)
    assert sent == {'kind':'agent', 'prompt':'hello'}
    report = json.loads(next((tmp_path / 'results').glob('*.json')).read_text())
    assert report['overall']['llm_responses'] == 1
    assert len(report['vanilla_records']) == int(baseline)
    if baseline:
        req = call.call_args.args[0]
        assert req.full_url == 'https://discovery-api.intern-ai.org.cn/v1/chat/completions'
        assert req.get_header('Authorization') == 'Bearer example-token'
        assert json.loads(req.data)['model'] == 'Sage-A1.5'
    else:
        call.assert_not_called()


def test_benchmark_rejects_wrong_gateway_before_submission(monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['runner.py'])
    local = Mock(return_value=response(dict(connected=True, server_llm_configured=True,
                 default_base_url='https://example.invalid/v1', default_model='Sage-A1.5')))
    monkeypatch.setattr(bench.LOCAL_OPENER, 'open', local)
    with pytest.raises(SystemExit):
        bench.main()
    local.assert_called_once()


def test_different_ms_model_does_not_count_as_correct_route(monkeypatch):
    task = next(t for t in bench.TASKS if t['id'] == 'C6-04')
    local = Mock(side_effect=[response(dict(id='test')), response(dict(
        id='test', status='completed', result=dict(answer='done', tasks=['ms.forward.glacier'])))])
    monkeypatch.setattr(bench.LOCAL_OPENER, 'open', local)
    assert not bench.run_mindspec_agent(task)['route_ok']


def test_magma_unmatched_peaks_are_retained_but_not_counted(monkeypatch):
    import numpy as np
    from online_api import v7_tasks
    rows = [dict(observed_mz=29.03, matched_mass=np.nan, ppm_diff=np.inf, n_matches=np.int64(0)),
            dict(observed_mz=47.049, matched_mass=np.float64(46.0419), ppm_diff=0.3, n_matches=1)]
    class Frame(list):
        columns = list(rows[0])

        def head(self, count):
            return SimpleNamespace(iterrows=lambda:enumerate(self[:count]))

    frame = Frame(rows)
    module = SimpleNamespace(run_magma=lambda *a, **kw:(None,frame))
    monkeypatch.setitem(sys.modules, 'fragments.magma.op.Magma4MassSpecGYm', module)
    monkeypatch.setattr(sys, 'path', sys.path.copy())
    result = v7_tasks.run_v7_task({'task':'ms.annotation.magma',
        'inputs':{'smiles':'CCO', 'peaks':[[29.03,1.0],[47.049,0.5]]}})
    json.dumps(result, allow_nan=False)
    assert result['num_annotated_peaks'] == 1
    assert result['annotations'][0] == dict(observed_mz=29.03, matched_mass=None, ppm_diff=None, n_matches=0)
    assert result['annotations'][1]['matched_mass'] == 46.0419


@pytest.mark.parametrize('tokenplan', [True,False])
def test_usage_requested_only_from_tokenplan_and_partial_sse_fields_preserved(monkeypatch,tokenplan):
    from online_api import serve
    service = object.__new__(serve.Service)
    service.key = 'dummy'
    service.args = SimpleNamespace(model=serve.TOKENPLAN_MODEL,
                                   base_url=serve.TOKENPLAN_BASE_URL if tokenplan else 'https://example.invalid/v1')
    service._model_cooldown, service._live_stream = {}, {}
    chunks = [
        {'choices':[{'delta':{'content':'ok'},'finish_reason':'stop'}], 'usage':{'prompt_tokens':9}},
        {'choices':[], 'usage':{'completion_tokens':2,'total_tokens':11}},
        {'choices':[], 'usage':{'total_tokens':None}}]
    stream = io.BytesIO(b''.join(b'data: '+json.dumps(chunk).encode()+b'\n\n' for chunk in chunks)+b'data: [DONE]\n\n')
    stream.headers = {'Content-Type':'text/event-stream'}
    request = Mock(return_value=stream)
    monkeypatch.setattr(serve.urllib.request, 'urlopen', request)
    result = service.completion_stream('run',[],[])
    sent = json.loads(request.call_args.args[0].data)
    assert sent.get('stream_options') == ({'include_usage':True} if tokenplan else None)
    assert result['usage'] == {'prompt_tokens':9,'completion_tokens':2,'total_tokens':11}


def test_dedicated_provider_key_is_exclusive_to_tokenplan(monkeypatch):
    from online_api import serve
    args = SimpleNamespace(tools_only=False, base_url=bench.TOKENPLAN_URL)
    monkeypatch.setenv("OPENAI_API_KEY", "legacy")
    monkeypatch.setenv("TOKENPLAN_API_KEY", "  dedicated  ")
    assert serve._provider_key(args) == "dedicated"
    args.base_url = "https://example.invalid/discovery-api.intern-ai.org.cn/v1"
    assert serve._provider_key(args) == "legacy"
    args.base_url = bench.TOKENPLAN_URL
    args.tools_only = True
    assert serve._provider_key(args) is None
    args.tools_only = False
    monkeypatch.delenv("TOKENPLAN_API_KEY")
    assert serve._provider_key(args) == "legacy"


def test_benchmark_launcher_preserves_harness_and_tokenplan_transport(monkeypatch):
    import threading
    from online_api import serve
    original = serve.Service._run_agent
    launcher = load_script("ephemeral_serve_wrapper")
    assert serve.Service._run_agent is launcher.BenchmarkService._run_agent is original
    assert launcher.RawMCPService._run_agent is not original
    service = launcher.BenchmarkService.__new__(launcher.BenchmarkService)
    service.args = SimpleNamespace(base_url=bench.TOKENPLAN_URL, model="Sage-A1.5")
    cancelled = threading.Event()
    parent = Mock(return_value={"served_model": "Sage-A1.5"})
    monkeypatch.setattr(serve.Service, "completion_stream", parent)
    service.completion_stream("run", [], [], None, 3, "required", cancelled=cancelled)
    parent.assert_called_once_with("run", [], [], {}, 3, "required", cancelled=cancelled)
    service.completion_stream("run", [], [], None, 4, cancelled=cancelled, defer_display=True)
    parent.assert_called_with("run", [], [], {}, 4, None, cancelled=cancelled, defer_display=True)


def test_benchmark_grades_executed_tasks_and_physical_structure():
    tasks = {t["id"]: t for t in bench.TASKS}
    def passed(name, tools, **extra):
        data = dict(tasks=tools, results=[{"value": 1} for _ in tools], answer="done")
        data.update(extra)
        return bench.grade_run(tasks[name], "completed", data)[0]
    assert passed("C6-04", ["ms.forward.iceberg"])
    assert not passed("C6-04", ["ms.forward.glacier"])
    assert not passed("C6-04", ["ms.forward.iceberg"], results=[])
    assert not passed("C6-04", ["ms.forward.iceberg"], provider_error="timeout")
    assert not passed("C6-04", ["ms.forward.iceberg"], task_outcomes=[dict(status="failed")])
    assert passed("C3-01", ["nmr.forward.13C", "nmr.forward.1H"])
    assert not passed("C5-02", ["nmr.assignment", "nmr.forward.1H"])
    assert not passed("C4-02", ["nmr.assignment", "nmr.assignment"])
    assert not passed("C4-02", [])
    assert passed("C4-02", [], clarification_kind="assignment_labels")
    assert not passed("C8-01", ["nmr.forward.13C"], results=[dict(smiles="CCO")])
    assert passed("C8-01", ["nmr.forward.13C"], results=[dict(smiles="OC(=O)c1ccc(C(=O)O)cc1")])


def test_multi_bench_does_not_reuse_failed_or_different_runs(tmp_path):
    cached_records = load_script("run_multi_llm_agent_bench").cached_records
    path = tmp_path / "report.json"
    identity = dict(mode="harness", model="Sage-A1.5", base_url=bench.TOKENPLAN_URL, tasks="a")
    row = dict(id="a", status="completed", route_ok=True)
    path.write_text(json.dumps(dict(identity=identity, records=[
        row, dict(row, id="b", status="failed"), dict(row, id="c", route_ok=False),
    ])))
    assert cached_records(path, identity) == {"a": row}
    for key in identity:
        assert not cached_records(path, {**identity, key: "other"})


@pytest.mark.parametrize("mismatch", [
    dict(default_base_url="https://example.invalid/v1"),
    dict(default_model="other"), dict(benchmark_mode="raw_mcp"),
])
def test_multi_bench_checks_backend_before_submitting(tmp_path, monkeypatch, mismatch):
    multi = load_script("run_multi_llm_agent_bench")
    status = dict(connected=True, server_llm_configured=True,
                  default_base_url=bench.TOKENPLAN_URL, default_model="Sage-A1.5")
    local = Mock(return_value=response({**status, **mismatch}))
    monkeypatch.setattr(multi.LOCAL_OPENER, "open", local)
    monkeypatch.setattr(sys, "argv", ["multi", "--mode", "harness", "--model-label", "Sage-A1.5",
                                     "--out", str(tmp_path / "results.json")])
    with pytest.raises(SystemExit):
        multi.main()
    local.assert_called_once()


@pytest.mark.parametrize("usage", [[], [{}], [{"total_tokens": 0}], [{"total_tokens": 3}, {}]])
def test_missing_usage_does_not_count_as_verified_model_response(monkeypatch, usage):
    local = Mock(side_effect=[response(dict(id="test")), response(dict(
        id="test", status="completed", result=dict(answer="ok", usage=usage, tasks=[])))])
    monkeypatch.setattr(bench.LOCAL_OPENER, "open", local)
    row = bench.run_mindspec_agent(dict(id="Q", cat="C7_QA", prompt="hello", exp_tools=[]))
    assert row["route_ok"] and not row["llm_response"] and row["reported_tokens"] is None
