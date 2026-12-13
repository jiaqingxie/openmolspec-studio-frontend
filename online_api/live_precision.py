"""Deploy the evaluated profiles together, retaining the ordinary H/C and named MS routes."""

import hashlib
import json
import logging
import subprocess
from functools import lru_cache
from pathlib import Path

from online_api import hc_service, multi_service, precision, serve, silicon_research

ROOT = hc_service.ROOT
HSQC = "nmr.hsqc.transpeaknet"
SILICON = silicon_research.TASK


def options():
    profiles = {
        task: dict(
            prediction_profile="precision", prediction_revision=precision.REVISION
        )
        for task in precision.TASKS
    }
    for task in multi_service.TASKS:
        profiles[task] = dict(
            prediction_profile="multi", prediction_revision=multi_service.version()
        )
    profiles[HSQC] = dict(
        prediction_profile="hc2", prediction_revision=hc_service.version()
    )
    profiles[SILICON] = dict(
        prediction_profile="silicon_research",
        prediction_revision=silicon_research.version(),
    )
    return profiles


@lru_cache(maxsize=1)
def version():
    return hashlib.sha256(
        Path(__file__).read_bytes() + json.dumps(options(), sort_keys=True).encode()
    ).hexdigest()[:16]


class LiveService(serve.Service):
    worker_module = "online_api.hc_worker"

    def __init__(self, args, key):
        if args.prediction_profile != "precision":
            raise ValueError(
                "Use --prediction-profile precision with the release service"
            )
        super().__init__(args, key)
        self._warm_pool.worker_module = self.worker_module
        self._profile_options = options()

    def status(self):
        return dict(
            super().status(),
            prediction_release=version(),
            prediction_modes=dict(
                tandem_ms="GLACIER + ICEBERG for generic MS/MS requests",
                proton_list="NMRGym on request, without explicit solvent",
                silicon="Experimental for multiple environments only",
                boron="Single-environment precision or multi-environment ensemble",
            ),
        )

    def _cache_put(self, key, value):
        if isinstance(value, dict) and value.get("prediction_fallback"):
            return
        super()._cache_put(key, value)

    def solution_shifts(self, task, inputs):
        base = super().solution_shifts(task, inputs)
        if task != SILICON:
            return base
        if len(base["records"][0]["environments"]) < 2:
            return dict(
                base,
                prediction_profile="baseline",
                selection_reason="single_environment",
            )
        try:
            result = subprocess.run(
                [
                    self.args.solution_python,
                    "-m",
                    "online_api.silicon_research",
                    "--apply",
                ],
                cwd=ROOT,
                input=json.dumps(base, allow_nan=False),
                text=True,
                capture_output=True,
                check=True,
                timeout=120,
            )
            value = json.loads(result.stdout)
            if (
                value.get("prediction_revision")
                != self._profile_options[SILICON]["prediction_revision"]
                or value.get("prediction_profile") != "silicon_research"
            ):
                raise ValueError("Unexpected 29Si model")
            return value
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            logging.warning("29Si fallback (%s)", type(exc).__name__)
            return dict(
                base,
                prediction_profile="baseline",
                prediction_fallback="29Si_" + type(exc).__name__,
            )


if __name__ == "__main__":
    serve.main(LiveService)
