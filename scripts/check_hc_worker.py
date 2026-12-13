"""Verify the isolated worker's outputs, same-molecule permutations, lists and version isolation."""

import hashlib, json, sys, time
from pathlib import Path
from online_api import serve, precision, hc_service, multi_service
from scripts.check_precision_agent import BASE
from scripts.hc_local_panels import model_path


def main():
    worker = serve.WarmWorkerPool(BASE)
    worker.worker_module = "online_api.hc_worker"
    info = dict(revision=hc_service.version(), cases={}, seconds={})

    def infer(name, s, nuc, solvent=None, rev=hc_service.version(), **opts):
        req = dict(
            smiles=s,
            nucleus=nuc,
            model_dir=str(model_path(nuc)),
            solvent=solvent,
            prediction_profile="hc2",
            prediction_revision=rev,
            **opts,
        )
        t = time.monotonic()
        out = worker.call(sys.executable, "online_api.peak_spectrum", req, timeout=240)
        info["seconds"][name] = time.monotonic() - t
        rec = out["records"][0]
        print(
            name,
            out.get("prediction_profile"),
            out.get("prediction_fallback"),
            len(rec["peaks"]),
            round(info["seconds"][name], 3),
            flush=True,
        )
        assert rec["smiles"] == s and rec["nucleus"] == nuc and out["unit"] == "ppm"
        if rev != hc_service.version():
            assert out.get("prediction_fallback") == "candidate_revision_mismatch"
            return out
        if opts.get("proton_list"):
            assert out["prediction_profile"] == "precision" and out.get("nmrgym")
        else:
            assert out["prediction_profile"] == "hc2" and not out.get(
                "prediction_fallback"
            )
            assert out["prediction_revision"] == hc_service.version()
            assert rec.get("solvent") == solvent
            assert rec["prediction_ppm"] == [p["shift_ppm"] for p in rec["peaks"]]
            assert rec["atom_indices"] == [p["atom_indices"] for p in rec["peaks"]]
            if nuc == "1H":
                assert sum(rec["integrals"]) == rec["total_protons"]
        info["cases"][name] = out
        return rec

    try:
        smiles = serve.COMMON_MOLECULES
        h = infer("ethanol", smiles["ethanol"], "1H")
        assert h["total_protons"] == 6 and h["retained_sites"] == [2]
        a = infer("acetone", smiles["acetone"], "13C")
        b = infer("benzene", smiles["benzene"], "13C")
        assert (
            len(a["sites"]) == 2
            and len(b["sites"]) == 1
            and b["sites"][0]["atom_count"] == 6
        )
        solvent = infer("solvent", smiles["ethanol"], "1H", "CDCl3")
        assert solvent["prediction_ppm"] != h["prediction_ppm"]
        h2 = infer("repeat", smiles["ethanol"], "1H")
        assert h2 == h
        inv = infer("reverse", "OCC", "1H")
        for j in (0, 1):
            get = lambda rec, i: next(
                v["shift_ppm"] for v in rec["sites"] if i in v["atom_indices"]
            )
            assert abs(get(h, j) - get(inv, 2 - j)) < 0.001
        infer("special", smiles["aspirin"], "1H", proton_list=True)
        infer("aspirin", smiles["aspirin"], "1H")
        infer("old", smiles["ethanol"], "1H", rev="stale")
        for label, idx in [("OL500", 64), ("OL500", 89), ("NP400", 359)]:
            path = (
                BASE
                / ".runtime/precision/hc2/cache"
                / label
                / ("fold-" + precision.REVISION)
                / (str(idx) + ".json")
            )
            data = json.loads(path.read_text())
            assert data.get("error")
            r = infer("recheck", data["smiles"], "13C", data["solvent"])
            info["cases"].pop("recheck")
            info.setdefault("recovered", []).append(
                dict(
                    label=label, idx=idx, sites=len(r["sites"]), previous=data["error"]
                )
            )
        try:
            infer("invalid", "C1CC", "13C")
        except ValueError:
            info["invalid_rejected"] = True
        else:
            raise AssertionError("Invalid structure accepted")
        info["passed"] = True
        (BASE / "results/precision_worker_hc.json").write_text(
            json.dumps(info, ensure_ascii=False, indent=2) + "\n"
        )
    finally:
        worker.close()


if __name__ == "__main__":
    main()
