"""MindSpec MS/MS client. Run with Python 3, no additional packages needed.
Public trial with shared quotas. Only submit nonconfidential structures and spectra.
Each request creates one job. The server retains results for about 24 hours.
"""
import json
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

CONFIG = "https://jiaqingxie.github.io/MindSpec.github.io/assets/service-config.json"


def fetch(url, payload=None):
    req = Request(url, data=None if payload is None else json.dumps(payload).encode(),
                  headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=30) as response:
            return json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} {exc.read(240)!r}") from None


def run(task, **inputs):
    endpoint = fetch(CONFIG)["api_base"].rstrip("/") + "/api/v1/ms"
    job = fetch(endpoint, {"task": task, "inputs": inputs})
    deadline = time.monotonic() + 600
    while job["status"] in ("queued", "running"):
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Check {endpoint}/{job['id']} before submitting again")
        time.sleep(2)
        job = fetch(endpoint + "/" + job["id"])
    if job["status"] != "completed":
        raise RuntimeError(job["error"])
    return job["result"]


if __name__ == "__main__":
    sample = "C[C@@H]1CC[C@H]2[C@H](C(=O)O[C@H]3[C@@]24[C@H]1CC[C@](O3)(OO4)C)C"
    spectrum = run("ms.forward.mechfragms", smiles=sample, instrument="Orbitrap",
                   adduct="[M+H]+", collision_energy=30)
    print("Simulated MS/MS", spectrum)
    # Replace the simulated peaks with an experimental list of [m/z, intensity] pairs.
    query = dict(peaks=spectrum["predicted_peaks"], precursor_mz=spectrum["precursor_mz"],
                 adduct=spectrum["adduct"], collision_energy=30, top_k=5)
    # Supply 1–32 SMILES via candidates or omit it to search the built-in library.
    # precursor_mz filters the neutral mass in both modes. Omit it to rank all supplied SMILES.
    for model in ("iceberg", "glacier"):
        print(model, run("ms.retrieval." + model, **query, instrument="Orbitrap",
                         tolerance_ppm=10, mass_tolerance_da=0.02))
    # CASMI scores rank hypotheses. They are not probabilities of identification.
    print("CASMI", run("ms.generation.casmi", **query, tolerance_ppm=10))
