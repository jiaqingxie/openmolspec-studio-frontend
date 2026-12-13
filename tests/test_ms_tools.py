import pytest

from online_api import ms_tools as ms, serve


def test_single_pair_consumed_once():
    score, count = ms.cosine([[100, 1], [100.001, 2]], [[100, 1]], .02)
    assert count == 1
    assert score == pytest.approx(2 / 5**.5)
    assert ms.cosine([[90, 1]], [[100, 1]], .02) == (0., 0)


@pytest.mark.parametrize("data", [
    {"task": "ms.annotation.mechfrag", "inputs": {}},
    {"task": ms.PREDICT, "inputs": {"smiles": "CC", "source": "local"}},
    {"task": ms.PREDICT, "inputs": {"smiles": "CC"}, "kind": "agent"},
    {"task": ms.PREDICT, "inputs": {"smiles": "CC", "collision_energy": float("nan")}},
    {"task": ms.PREDICT, "inputs": {"smiles": "CC", "instrument": "any"}},
    {"task": ms.PREDICT, "inputs": {"smiles": "CC", "adduct": []}},
    {"task": ms.GENERATE, "inputs": {"peaks": [[70, 1]], "precursor_mz": 121.1}},
    {"task": ms.GENERATE, "inputs": {"peaks": [[70, 1], [90, 2]]}},
    {"task": "ms.retrieval.iceberg", "inputs": {"peaks": [[70, 1]], "candidates": ["CC"]*33}},
    {"task": "ms.retrieval.glacier", "inputs": {"peaks": [[70, 1]], "precursor_mz": 180, "top_k": 11}},
])
def test_public_submission_rejects_invalid_or_internal_parameters(data):
    with pytest.raises(ms.InputError):
        ms.submission(data)


@pytest.mark.parametrize("name", ["iceberg", "glacier"])
def test_search_uses_only_requested_model(name):
    calls = []
    def forward(req):
        calls.append(req["model"])
        return {"predicted_peaks": [[70 if req["smiles"] == "CCO" else 82, 1]],
                "checkpoints": {"path": "/internal"}}

    p = dict(task="ms.retrieval." + name, source="", weights="",
             inputs=dict(peaks=[[70, 1]], candidates=["CCC", "CCO", "OCC"]))
    result = ms.execute(p, forward)
    assert calls == [name, name]
    assert result["top_k"][0]["smiles"] == "CCO"
    assert result["top_k"][0]["score"] == 1
    assert "/internal" not in str(result)


def test_private_errors_are_not_returned(monkeypatch):
    def fail():
        raise RuntimeError("secret internal error")

    monkeypatch.setattr(ms, "engine", fail)
    with pytest.raises(ms.InputError) as exc:
        ms.execute(dict(task=ms.PREDICT, inputs=dict(smiles="COC")), None)
    assert "secret" not in str(exc.value)


def test_gallery_does_not_silently_relax_precursor_filter(monkeypatch):
    monkeypatch.setattr(ms, "library", lambda: [(200., "CC", "C2H6")])
    inputs = dict(peaks=[[70, 1]], precursor_mz=121.1)
    r = ms.execute(dict(task="ms.retrieval.iceberg", inputs=inputs), None)
    assert r["top_k"] == [] and not r["scored_count"]


def test_carry_conditions_to_search():
    result = serve._use_previous_spectrum("ms.retrieval.iceberg", {}, (ms.PREDICT, "CCC",
        dict(precursor_mz=121.1, adduct="[M-H]-", predicted_peaks=[[68, 1]], collision_energy=18)))
    assert result == dict(precursor_mz=121.1, adduct="[M-H]-", peaks=[[68, 1]], collision_energy=18)


@pytest.mark.parametrize("prompt, expected", [
    ("用 MechFragMS 预测 MS/MS", [ms.PREDICT]),
    ("用 ICEBERG 和 GLACIER 做质谱检索 Top-10", sorted(ms.SEARCH)),
    ("用 CASMI 根据 MS/MS 生成候选结构", [ms.GENERATE]),
    ("用 GLACIER 预测二级质谱", ["ms.forward.glacier"]),
    ("MechFragMS 预测质谱后再用 ICEBERG 检索", [ms.PREDICT, "ms.retrieval.iceberg"]),
])
def test_named_routes(prompt, expected):
    service = object.__new__(serve.Service)
    service.enabled_tasks = serve.TASKS
    plan = service._plan_harness_clause(prompt, {}, "CCO", "", None, True)
    assert plan["requested_task_names"] == expected
