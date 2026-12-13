"""Extract atom-assigned external spectra without using measured shifts for selection."""

import gzip
import json
import re
from collections import Counter
from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold
from openmolspec.solution_shifts import NUCLEI, analyte, site_features
from scripts.data_precision_multi import ROOT, WORK, base, digest


def extract(mol, entries, k, exclude):
    if mol is None:
        return "unreadable"
    truth = {}
    for e in entries:
        parsed = e.split(";")
        if len(parsed) < 3 or not parsed[2].isdigit():
            return "unassigned"
        i = int(parsed[2])
        if (
            i >= mol.GetNumAtoms()
            or mol.GetAtomWithIdx(i).GetAtomicNum() != NUCLEI[k]
            or i in truth
        ):
            return "ambiguous"
        truth[i] = float(parsed[0])
    for a in mol.GetAtoms():
        a.SetAtomMapNum(a.GetIdx() + 1)
    # Preserve the original atom order across explicit-H removal and SMILES serialization.
    try:
        s = Chem.MolToSmiles(Chem.RemoveHs(mol), canonical=False)
        tmp = Chem.MolFromSmiles(s)
        if tmp is None:
            return "invalid"
        orig = [a.GetAtomMapNum() - 1 for a in tmp.GetAtoms()]
        for a in tmp.GetAtoms():
            a.SetAtomMapNum(0)
        s = Chem.MolToSmiles(tmp, canonical=False)
        order = json.loads(tmp.GetProp("_smilesAtomOutputOrder"))
        assert len(order) == len(orig)
        orig = [orig[i] for i in order]
        m, idx = analyte(s, k)
        key = Chem.MolToInchiKey(m)[:14]
        if len(key) != 14:
            return "invalid_key"
        if key in exclude:
            return "overlap"
        sc = MurckoScaffold.MurckoScaffoldSmiles(mol=m) or key
        sites = site_features(m, k)
        if len(sites) < 2:
            return "one_environment"
        groups = [g for g, _, _ in sites]
        if set(truth) != {orig[idx[i]] for g in groups for i in g}:
            return "incomplete"
        labels = []
        for g in groups:
            values = {truth[orig[idx[i]]] for i in g}
            if len(values) != 1:
                return "inconsistent_equivalent"
            labels.append(next(iter(values)))
        return [key, s, sc, groups, 0, labels, "nmrshiftdb2"]
    except (ValueError, RuntimeError):
        return "unsupported"


def main():
    path = ROOT / ".runtime/forward-tuning/nmrshiftdb2.sd"
    nuclei = ("11B", "31P", "19F")
    exclude = {}
    for nuc in nuclei:
        with gzip.open(base(nuc) / "identity-splits.tsv.gz", "rt") as f:
            exclude[nuc] = set(line.split()[0] for line in f)
    out = {k: [] for k in nuclei}
    counts = {k: Counter() for k in nuclei}
    pat = re.compile(r"<Spectrum (11B|31P|19F) [^>]+>\n([^\n]*)")
    for block in path.read_bytes().split(b"$$$$"):
        if not any(f"<Spectrum {k} ".encode() in block for k in nuclei):
            continue
        text = block.decode("latin-1").replace("\r", "").lstrip("\n")
        for k, line in pat.findall(text):
            entries = [x for x in line.strip().split("|") if x]
            if len(entries) < 2:
                counts[k]["less_than_two_entries"] += 1
                continue
            header = next(
                (
                    i
                    for i, x in enumerate(text.splitlines())
                    if "V2000" in x or "V3000" in x
                ),
                None,
            )
            mol = (
                None
                if header is None
                else Chem.MolFromMolBlock(
                    "\n" * (3 - header) + text.split("M  END")[0] + "M  END\n",
                    removeHs=False,
                )
            )
            row = extract(mol, entries, k, exclude[k])
            if isinstance(row, str):
                counts[k][row] += 1
            else:
                out[k].append(row)
    for nuc in nuclei:
        folder = WORK / nuc
        f = folder / "external.jsonl"
        seen = set()
        with f.open("w") as stream:
            for row in out[nuc]:
                sig = json.dumps(row, allow_nan=False)
                if sig in seen:
                    counts[nuc]["duplicate"] += 1
                    continue
                assert row[0] not in exclude[nuc]
                seen.add(sig)
                stream.write(sig + "\n")
        report = dict(
            nucleus=nuc,
            source=digest(path),
            sha256=digest(f),
            split=digest(base(nuc) / "identity-splits.tsv.gz"),
            exclusions=counts[nuc],
            identities=len(set(r[0] for r in out[nuc])),
            n=len(seen),
        )
        print(nuc, report["n"], report["identities"], counts[nuc], flush=True)
        (folder / "external.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    main()
