"""Compare the public sample receipts to staging, using only our own submission IDs."""

import json, math, sqlite3, hashlib
from pathlib import Path
from scripts.smoke_live_precision import DIR, ROOT, live, tools, agents


def identical(a, b):
    if isinstance(a, dict):
        return (
            isinstance(b, dict)
            and a.keys() == b.keys()
            and all(identical(v, b[k]) for k, v in a.items())
        )
    if isinstance(a, list):
        return (
            isinstance(b, list)
            and len(a) == len(b)
            and all(identical(v, w) for v, w in zip(a, b))
        )
    if isinstance(a, float):
        return math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-5)
    return a == b


def main():
    rev = live.version()

    def folder(tag):
        return DIR / (tag + "-" + rev)

    pre = sqlite3.connect("file:" + str(DIR / "preview.sqlite") + "?mode=ro", uri=True)
    prod = sqlite3.connect(
        "file:" + str(ROOT / ".runtime/online-runs.sqlite") + "?mode=ro", uri=True
    )

    def receipt(tag, name):
        data = json.loads((folder(tag) / (name + ".json")).read_text())
        assert data["passed"]
        return data

    def result(tag, name):
        request = (folder(tag) / (name + ".id")).read_text()
        db = pre if tag == "staging" else prod
        row = db.execute(
            "SELECT status,result FROM runs JOIN submissions ON id=run_id WHERE request_id=?",
            (request,),
        ).fetchone()
        assert row and row[0] == "completed"
        return json.loads(row[1])

    report = dict(
        release=rev,
        provider="端砚 TokenPlan (InternAI)",
        model="Sage-A1.5",
        desktop_commit="969590e1edf63d6c3303124cdd6626fe2dcde6f1",
        predictions={},
        agents={},
        desktop=None,
    )
    for name, body in tools():
        a = result("staging", name)
        fields = [
            "records",
            "j_quantiles_hz",
            "experimental_lambda_max_nm",
            "tddft_main_bands",
            "retention_time_min",
            "peaks",
            "peaks_cm1",
            "dipole_moment_debye",
            "isotropic_polarizability_a3",
            "hsqc_predicted",
            "checkpoint_sha256",
            "geminal_sha256",
            "model",
            "prediction_profile",
            "prediction_revision",
        ]
        checked = [k for k in fields if k in a]
        assert len(checked) >= 3
        for tag in ("loopback", "public"):
            b = result(tag, name)
            assert receipt(tag, name)["checks"] == receipt("staging", name)["checks"]
            for k in checked:
                assert identical(a[k], b[k]), (name, tag, k)
        report["predictions"][name] = dict(
            **receipt("public", name),
            compared=checked,
            reference=hashlib.sha256(
                json.dumps({k: a[k] for k in checked}, sort_keys=True).encode()
            ).hexdigest(),
        )
    print(len(report["predictions"]), "sample outputs match", flush=True)
    for name, body in agents():
        report["agents"][name] = receipt("public", name)
    desktop = json.loads((ROOT / "results/precision_public_desktop.json").read_text())
    assert desktop["release"] == rev and desktop["passed"]
    report["desktop"] = desktop
    report["notes"] = [
        "Public tests used published sample inputs. The live inference cache was enabled.",
        "The single-environment silicon case intentionally selects the original model.",
        "The multi-environment silicon prediction is experimental.",
    ]
    (ROOT / "results/precision_live_20261213.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    print(len(report["agents"]), "public agent cases and browser verified", flush=True)


if __name__ == "__main__":
    main()
