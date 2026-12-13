"""Opt-in loopback service for the verified H/C profile on top of the multi-site preview."""

from __future__ import annotations
from functools import lru_cache
import hashlib
from online_api import multi_service

HERE = multi_service.HERE
ROOT = HERE.parent
GAPS = {"1H": 0.015, "13C": 0.0}
ROUND_ONE = {"1H": 0.25, "13C": 0.25}


@lru_cache(maxsize=1)
def version():
    paths = [
        "hc_service.py",
        "hc_worker.py",
        "hc_simply.py",
        "hc_geminal.py",
        "serve.py",
    ]
    return hashlib.sha256(
        multi_service.version().encode()
        + b"".join((HERE / p).read_bytes() for p in paths)
    ).hexdigest()[:16]


def preview():
    from online_api.serve import Service, main

    class Candidate(Service):
        def __init__(self, args, key):
            if (
                args.port != 18725
                or args.database.resolve()
                != (ROOT / ".runtime/precision/preview.sqlite").resolve()
                or args.prediction_profile != "precision"
            ):
                raise ValueError("Requires isolated preview configuration")
            super().__init__(args, key)
            self._warm_pool.worker_module = self.worker_module = "online_api.hc_worker"
            for task in multi_service.TASKS:
                self._profile_options[task] = dict(
                    prediction_profile="multi",
                    prediction_revision=multi_service.version(),
                )
            self._profile_options["nmr.hsqc.transpeaknet"] = dict(
                prediction_profile="hc2", prediction_revision=version()
            )
            for n in GAPS:
                self._profile_options["nmr.forward." + n] = dict(
                    prediction_profile="hc2", prediction_revision=version()
                )

        def _cache_put(self, key, value):
            if isinstance(value, dict) and value.get("prediction_fallback"):
                return
            super()._cache_put(key, value)

    main(Candidate)


if __name__ == "__main__":
    preview()
