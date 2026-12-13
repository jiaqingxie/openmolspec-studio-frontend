"""Offline checks for sample selection and live run scoring."""

from collections import Counter
from copy import deepcopy
import hashlib
import json

import pytest

from scripts.harness_triples import (
    ETHANOL_TASKS,
    INTENTS,
    SUBJECTS,
    ZH_INTENTS,
    draw_sample,
    triples,
)
from scripts.run_sage_triples import grade, json_text, MODEL, SAMPLE_SHA


def test_input_identity_and_coverage():
    rows = [row for language in (INTENTS, ZH_INTENTS) for row in triples(language)]
    assert len(rows) == len({prompt for prompt, _ in rows}) == 9826
    # Captured from test_natural_language_triples before sharing its generator.
    assert hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest() == (
        "1f4f2d9838f711f3ac5446f532c5483c2fda71f663c3e4077a1fdc7a5057a80a"
    )
    cases = draw_sample()
    assert hashlib.sha256(json_text(cases).encode()).hexdigest() == SAMPLE_SHA
    assert len(cases) == len({c["prompt"] for c in cases}) == 800
    assert Counter(c["id"][:2] for c in cases) == {"zh": 400, "en": 400}
    for c in cases:
        index = int(c["id"][3:]) - 1 + (4913 if c["id"].startswith("zh") else 0)
        assert (c["prompt"], tuple(c["tasks"])) == rows[index]
    for n in range(3):
        assert {c["tasks"][n] for c in cases} == set(ETHANOL_TASKS)
    assert Counter(len(set(c["tasks"])) for c in cases) == {1: 1, 2: 116, 3: 683}


@pytest.fixture
def data():
    case = draw_sample()[0]
    job = {
        "status": "completed",
        "events": [],
        "result": {
            "model": MODEL,
            "served_models": [MODEL, MODEL],
            "transport": "MCP + SSE",
            "usage": [{"total_tokens": 120}, {"total_tokens": 200}],
            "task_outcomes": [
                dict(task=t, inputs={"smiles": m}, status="completed")
                for t, m in zip(case["tasks"], SUBJECTS)
            ],
            "tasks": list(case["tasks"]),
            "results": [{"value": i} for i in range(3)],
            "answer": "ok",
        },
    }
    trace = [
        dict(http=200, tools=True, model=MODEL, tokens=120),
        dict(http=200, tools=False, model=MODEL, tokens=200),
    ]
    return case, job, trace


def test_grading_requires_model_and_all_steps(data):
    case, job, trace = data
    assert grade(*data)["passed"]
    for key, invalid in [
        ("model", "other"),
        ("transport", "direct"),
        ("served_models", [MODEL, "other"]),
        ("provider_error", "error"),
        ("tasks", case["tasks"][::-1]),
        ("answer", " "),
        ("usage", [{"total_tokens": 120}, {}]),
        ("results", [{}, {}, {}]),
    ]:
        bad = deepcopy(job)
        bad["result"][key] = invalid
        assert not grade(case, bad, trace)["passed"]
    assert not grade(case, job, [])["passed"]
    assert not grade(case, job, trace[:-1])["passed"]
    for k, v in [("model", "other"), ("tools", True), ("http", 429), ("tokens", 222)]:
        bad = deepcopy(trace)
        bad[1][k] = v
        assert not grade(case, job, bad)["passed"]


def test_model_retry_and_wrong_sample(data):
    case, job, trace = data
    assert grade(case, job, [{"http": 429}, *trace])["passed"]
    a, b, _ = job["result"]["task_outcomes"]
    a["inputs"], b["inputs"] = b["inputs"], a["inputs"]
    assert "task_or_molecule" in grade(*data)["reasons"]


def test_successful_length_retry_retains_both_http_receipts(data):
    case, job, trace = data
    trace.insert(1, dict(model=MODEL, tools=False, http=200, truncated=True))
    assert grade(case, job, trace)["passed"]
    assert len(grade(case, job, trace)["trace"]) == 3
    assert not grade(case, job, trace[:-1])["passed"]


def test_audit_requires_match_to_tool_output_and_conditions():
    from scripts.audit_sage_triples import check_output, digest, check_trial

    modified = {"task": "uvvis.forward", "inputs": {"smiles": "CCO", "solvent": "MeOH"}}
    result = {"smiles": "CCO", "experimental_lambda_max_nm": 240}
    tools = {digest(modified, ascii=True): {"payload": modified, "result": result}}
    assert not check_output("uvvis.forward", modified["inputs"], digest(result), tools)
    assert check_output("uvvis.forward", modified["inputs"], "fake", tools) == "wrong_result"
    case = {"id": "test", "tasks": ["uvvis.forward"] * 3, "prompt": "UV-Vis"}
    row = {
        **case,
        "inputs": [modified["inputs"]],
        "actual": [["uvvis.forward", "CCO"]],
        "passed": False,
        "answer": "",
        "results_sha256": [digest(result)],
        "reasons": ["steps"],
        "trace": [],
        "tokens": 0,
        "seconds": 0.1,
        "tool_errors": [],
    }
    assert "unexpected_condition" in check_trial(case, row, tools)["issues"]
