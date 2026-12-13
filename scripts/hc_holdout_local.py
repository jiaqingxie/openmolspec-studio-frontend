"""Run production and previous precision predictions for frozen WanJuan pairs. Resume per structure."""

import json, time
import torch
from rdkit import RDLogger
from online_api import precision
from online_api.warm_worker import _run_peak_spectrum
from scripts.hc_holdout import records, WORK
from scripts.hc_local_panels import model_path


def previous(nuc, smiles):
    args = dict(
        nucleus=nuc, smiles=smiles, model_dir=str(model_path(nuc)), solvent=None
    )
    base = _run_peak_spectrum(args)
    inputs = dict(
        args, prediction_profile="precision", prediction_revision=precision.REVISION
    )
    older = precision.dispatch(base["task"], inputs, lambda _: base)
    return dict(
        web=base["records"][0],
        precision=older["records"][0],
        profile=older["prediction_profile"],
        fallback=older.get("prediction_fallback"),
    )


def run():
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(2)
    dest = WORK / "cache" / "reserve" / precision.REVISION
    dest.mkdir(exist_ok=True, parents=True)
    for i, r in enumerate(records()):
        f = dest / (r["ik14"] + ".json")
        if f.exists():
            assert json.loads(f.read_text())["smiles"] == r["smiles"]
            continue
        out = dict(smiles=r["smiles"])
        for nuc in ("1H", "13C"):
            out[nuc] = previous(nuc, r["smiles"])
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(out, allow_nan=False) + "\n")
        tmp.replace(f)
        if i % 20 == 0:
            print(i, time.ctime(), flush=True)
    print("complete", len(list(dest.glob("*.json"))))


if __name__ == "__main__":
    run()
