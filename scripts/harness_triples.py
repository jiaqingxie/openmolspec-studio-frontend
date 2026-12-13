"""Shared input matrix for the route unit tests and the Sage integration run."""

from itertools import product
from pathlib import Path

ETHANOL_TASKS = (
    "nmr.forward.1H",
    "nmr.forward.13C",
    "nmr.cosy.forward",
    "nmr.hmbc.forward",
    "nmr.hsqc.transpeaknet",
    "nmr.forward.jcoupling",
    "nmr.relaxation.noe_t1_forward",
    "ms.forward.glacier",
    "ms.forward.iceberg",
    "ms.eims.forward",
    "vibrational.forward",
    "vibrational.exp_ir.forward",
    "vibrational.exp_raman.forward",
    "vibrational.dipole",
    "vibrational.polarizability",
    "uvvis.forward",
    "chromatography.hplc_rt",
)
SUBJECTS = ("CCO", "c1ccccc1", "CC(=O)C")
_FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
INTENTS = dict(line.split("\t") for line in (_FIXTURES / "harness_intents.tsv").read_text().splitlines())
ZH_INTENTS = dict(
    line.split("\t") for line in (_FIXTURES / "harness_intents_zh.tsv").read_text().splitlines()
)


def prediction_phrases(intents):
    return {
        task: (
            intents[task]
            .removeprefix("predict ")
            .removeprefix("calculate ")
            .removeprefix("预测")
            .removeprefix("计算")
        )
        for task in ETHANOL_TASKS
    }


def triples(intents):
    phrases = prediction_phrases(intents)
    for a, b, c in product(phrases, repeat=3):
        x, y, z = phrases[a], phrases[b], phrases[c]
        prompt = (
            f"Predict {x} of ethanol, {y} of benzene and {z} of acetone"
            if intents is INTENTS
            else f"预测乙醇的{x}、苯的{y}和丙酮的{z}"
        )
        yield prompt, (a, b, c)


def draw_sample():
    """IDs index the original Cartesian product, one-based within each language."""
    import random

    rng = random.Random(20261213)
    rows = []
    for language, phrases in [("zh", ZH_INTENTS), ("en", INTENTS)]:
        matrix = list(triples(phrases))
        for i in rng.sample(range(len(matrix)), 400):
            prompt, tasks = matrix[i]
            rows.append(dict(id=f"{language}-{i + 1:04}", prompt=prompt, tasks=list(tasks)))
    rng.shuffle(rows)
    return rows
