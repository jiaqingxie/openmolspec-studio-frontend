"""Regressions for the combined release. No checkpoints, API key, or network required."""

from types import SimpleNamespace
import subprocess

import pytest

from online_api import live_precision as live


@pytest.fixture
def service(monkeypatch):
    def setup(self, args, key):
        self.args = args
        self._warm_pool = SimpleNamespace()
        self._profile_options = {}

    monkeypatch.setattr(live.serve.Service, "__init__", setup)
    monkeypatch.setattr(live.silicon_research, "version", lambda: "si")
    return live.LiveService(
        SimpleNamespace(prediction_profile="precision", solution_python="test"), None
    )


def test_combined_profiles(service):
    cfg = service._profile_options
    assert set(cfg) == set(live.precision.TASKS) | {live.SILICON}
    assert (
        service.worker_module
        == service._warm_pool.worker_module
        == "online_api.hc_worker"
    )
    assert {k for k, v in cfg.items() if v["prediction_profile"] == "hc2"} == {
        live.HSQC
    }
    assert {
        k for k, v in cfg.items() if v["prediction_profile"] == "multi"
    } == live.multi_service.TASKS
    for nuc in ["1H", "13C"]:
        assert (
            cfg[f"nmr.forward.{nuc}"]["prediction_revision"] == live.precision.REVISION
        )
    assert "ms.forward.glacier" not in cfg
    assert "ms.forward.iceberg" not in cfg


def test_no_fallback_cache(service, monkeypatch):
    stored = {}
    monkeypatch.setattr(
        live.serve.Service, "_cache_put", lambda s, k, v: stored.update({k: v})
    )
    service._cache_put("bad", {"prediction_fallback": "failed_component"})
    service._cache_put("good", {"prediction_profile": "precision"})
    assert list(stored) == ["good"]


@pytest.mark.parametrize("mode", ["single", "multiple", "wrong", "timeout"])
def test_silicon_scope(service, monkeypatch, mode):
    rows = [{}] if mode == "single" else [{}, {}]
    base = {"records": [{"environments": rows}]}
    monkeypatch.setattr(live.serve.Service, "solution_shifts", lambda *a: base)

    def apply(*args, **kwargs):
        assert mode != "single"
        if mode == "timeout":
            raise subprocess.TimeoutExpired("si", 120)
        revision = "old" if mode == "wrong" else "si"
        return SimpleNamespace(
            stdout=live.json.dumps(
                dict(
                    base,
                    prediction_profile="silicon_research",
                    prediction_revision=revision,
                )
            )
        )

    monkeypatch.setattr(live.subprocess, "run", apply)
    assert service.solution_shifts("nmr.forward.19F", {}) is base
    result = service.solution_shifts(live.SILICON, {})
    assert result["prediction_profile"] == (
        "silicon_research" if mode == "multiple" else "baseline"
    )
    assert bool(result.get("prediction_fallback")) == (mode in ("timeout", "wrong"))
    assert result["records"] == base["records"]


def test_no_implicit_profile():
    with pytest.raises(ValueError):
        live.LiveService(SimpleNamespace(prediction_profile="baseline"), None)
