"""Verify saved Sage trials against the fixed draw and real per-input tool outputs. No model calls."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from scripts.harness_triples import SUBJECTS, draw_sample
from scripts.run_sage_triples import BASE, MODEL, SAMPLE_SHA, atomic, stamp


def digest(value, *, ascii=False):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=ascii, allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def check_output(task, fields, result_hash, tools):
    payload = {"task": task, "inputs": fields}
    tool = tools.get(digest(payload, ascii=True))
    if not tool or tool["payload"] != payload:
        return "missing_tool"
    value = tool["result"]
    if digest(value) != result_hash or value.get("task", task) != task:
        return "wrong_result"
    ids = (
        [value["smiles"]] if value.get("smiles") else [d.get("smiles") for d in value.get("records", [])]
    )
    # Some models use RDKit canonical SMILES for acetone.
    if not ids or any({"CC(C)=O": "CC(=O)C"}.get(s, s) != fields["smiles"] for s in ids):
        return "wrong_molecule"


def check_trial(case, row, tools):
    issues = list(row["reasons"])
    if not row["passed"] and not issues:
        issues.append("failed")
    if any(row[k] != v for k, v in case.items()):
        issues.append("sample_mismatch")
    expected = list(zip(case["tasks"], SUBJECTS))
    observed = [(a[0], a[1]) for a in row["actual"] if a[0] != "LLM"]
    if row["actual"] and row["actual"][-1][0] == "LLM" and observed == expected:
        issues = [i for i in issues if i not in ("task_or_molecule", "unfinished")]
        issues.append("summary_length" if "(length)" in (row.get("error") or "") else "summary_error")
    if expected != observed or len(row["results_sha256"]) != 3:
        issues.append("steps")
    for (task, smiles), fields, raw_hash in zip(observed, row["inputs"], row["results_sha256"]):
        if not fields or fields.get("smiles") != smiles:
            issues.append("input")
            continue
        planned = {"smiles": smiles}
        if task == "nmr.hsqc.transpeaknet":
            planned["solvent"] = "CDCl3"
        if task.startswith("ms.forward."):
            planned.update(adduct="[M+H]+", instrument="Orbitrap", collision_energy=30.0)
        if fields != planned:
            issues.append("unexpected_condition")
        error = check_output(task, fields, raw_hash, tools)
        if error:
            issues.append(error)
    served = [t for t in row["trace"] if t.get("http") == 200 and not t.get("truncated")]
    if (
        len(served) < 2
        or any(t.get("model") != MODEL or not t.get("tokens") for t in served)
        or not served[0]["tools"]
        or served[-1]["tools"]
        or row.get("provider_error")
        or not row.get("answer")
    ):
        issues.append("sage")
    proposed = [
        (p[1], p[2]) for t in served for p in t.get("proposals", []) if p[0] == "spectra_predict"
    ]
    text = (row.get("answer") or "").lower()
    subjects = [
        ("乙醇", "ethanol", "cco", "ethyl alcohol"),
        ("苯", "benzene", "c1ccccc1"),
        ("丙酮", "acetone", "cc(=o)c", "cc(c)=o", "propanone"),
    ]
    return dict(
        id=case["id"],
        prompt=case["prompt"],
        steps=observed,
        issues=sorted(set(issues)),
        calls=len(served),
        tokens=row["tokens"],
        seconds=row["seconds"],
        hashes=row["results_sha256"],
        explicit_proposals=proposed == expected,
        named_all=all(any(alias in text for alias in aliases) for aliases in subjects),
        tool_errors=len(row["tool_errors"]),
        http_retries=sum(t.get("http") != 200 for t in row["trace"]),
        truncated_retries=sum(bool(t.get("truncated")) for t in row["trace"]),
    )


def audit(folder):
    if hashlib.sha256((folder / "sample.json").read_bytes()).hexdigest() != SAMPLE_SHA:
        raise ValueError("Frozen sample changed")
    cases = {c["id"]: c for c in draw_sample()}
    if (folder / "ids").is_file():
        cases = {key: cases[key] for key in (folder / "ids").read_text().split()}
    tools = {f.stem: json.loads(f.read_text()) for f in (folder / "tools").glob("*.json")}
    rows = []
    receipts = Counter()
    for f in sorted((folder / "records").glob("*.json")):
        data = json.loads(f.read_text())
        row = check_trial(cases[f.stem], data, tools)
        for t in data["trace"]:
            if t.get("http") == 200:
                if t.get("request_id"):
                    receipts[t["request_id"]] += 1
                else:
                    row["issues"].append("missing_receipt")
        rows.append(row)
    if any(n > 1 for n in receipts.values()):
        raise ValueError("Repeated provider request ID")
    ok = [r for r in rows if not r["issues"]]
    stats = dict(
        completed=len(rows),
        passed=len(ok),
        failed=len(rows) - len(ok),
        remaining=len(cases) - len(rows),
        chinese=sum(r["id"].startswith("zh") for r in rows),
        english=sum(r["id"].startswith("en") for r in rows),
        original_calls=len(receipts),
        tokens=sum(r["tokens"] for r in rows),
        saved_tool_inputs=len(tools),
        candidate_review=[r["id"] for r in rows if not r["named_all"]],
        proposals_differed=[r["id"] for r in rows if not r["explicit_proposals"]],
        failures={r["id"]: r["issues"] for r in rows if r["issues"]},
        tool_errors=sum(r["tool_errors"] for r in rows),
        http_retries=sum(r["http_retries"] for r in rows),
    )
    return stats, rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    stats, rows = audit(args.folder)
    print(json.dumps(stats, ensure_ascii=False))
    if args.output:
        results = dict(
            model=MODEL,
            endpoint=BASE,
            seed=20261213,
            sample_sha256=SAMPLE_SHA,
            service_sha256=(args.folder / "source.sha256").read_text().strip(),
            checked_at=stamp(),
            summary=stats,
            cases=rows,
        )
        atomic(args.output, json.dumps(results, ensure_ascii=False, indent=2) + "\n")
