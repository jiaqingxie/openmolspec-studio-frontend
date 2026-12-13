"""Collect the linked reports and reproducibility files without including any private runtime directory."""

import hashlib
import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"


def main():
    doc = ROOT / "docs/manuscript/precision_20261213.md"
    checks = json.loads((RESULTS / "precision_acceptance.json").read_text())
    assert checks["passed"]
    si = json.loads((RESULTS / "precision_silicon_acceptance.json").read_text())
    assert (
        si["isolated"]
        and si["passed"]
        and si["precision_revision"] == checks["revision"]
    )
    for k, v in si["sha256"].items():
        assert hashlib.sha256((RESULTS / k).read_bytes()).hexdigest() == v
    names = [doc]
    for key in re.findall(r"\]\((\.\..*?)\)", doc.read_text()):
        path = (doc.parent / key).resolve()
        assert path.is_relative_to(ROOT) and path.suffix in {
            ".md",
            ".json",
            ".pdf",
            ".png",
            ".py",
        }
        names.append(path)
    names.extend(RESULTS / k for k in checks["sha256"])
    names.extend(
        ROOT / x
        for x in (
            "scripts/verify_precision_acceptance.py",
            "scripts/verify_precision_release.py",
            "scripts/export_precision_release.py",
            "scripts/precision_brief.py",
            "scripts/bundle_precision_evidence.py",
            "scripts/check_precision_agent.py",
            "scripts/check_precision_ms.py",
            "scripts/check_precision_desktop.py",
            "scripts/compare_precision_proton.py",
            "scripts/choose_proton_positions.py",
            "scripts/fit_proton_positions.py",
            "online_api/proton_sites.py",
            "online_api/proton_ensemble.py",
            "scripts/cache_precision_sites.py",
            "scripts/graph_precision_sites.py",
            "scripts/fit_precision_sites.py",
            "scripts/select_precision_sites.py",
            "scripts/refine_precision_sites.py",
            "scripts/score_precision_sites.py",
            "scripts/full_precision_sites.py",
            "scripts/audit_precision_sites.py",
            "scripts/rescore_precision_sites.py",
            "scripts/stratify_precision_sites.py",
            "scripts/compare_precision_sites.py",
            "scripts/transfer_precision_sites.py",
            "scripts/select_precision_silicon.py",
            "scripts/refine_precision_silicon.py",
            "scripts/audit_precision_silicon.py",
            "scripts/domain_precision_silicon.py",
            "scripts/multisite_precision_silicon.py",
            "scripts/crossfit_precision_silicon.py",
            "online_api/silicon_research.py",
            "scripts/check_silicon_research.py",
            "scripts/verify_silicon_research.py",
            "scripts/start_silicon_preview.sh",
            "online_api/silicon_kernel.py",
            "tests/test_silicon_kernel.py",
            "scripts/fast_precision_sites.py",
            "scripts/nearest_precision_sites.cpp",
            "scripts/score_precision_hsqc.py",
            "scripts/prepare_precision_hsqc.py",
        )
    )
    out = RESULTS / "precision_evidence_zh.zip"
    index = {}
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:
        for p in sorted(set(names)):
            rel = p.relative_to(ROOT)
            assert rel.parts[0] in ("docs", "scripts", "results", "online_api", "tests")
            data = p.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if p.name in checks["sha256"]:
                assert digest == checks["sha256"][p.name]
            index[str(rel)] = digest
            z.writestr(str(rel), data)
        z.writestr(
            "README.md",
            "# MindSpec 网页预测复核\n\n先看[两页简报](results/precision_brief_zh.pdf)，再看[完整报告](docs/manuscript/precision_20261213.md)和[验收记录](results/precision_acceptance.json)。\n\n此包汇集报告引用的记录及复核脚本。运行脚本需要现有项目、数据和模型环境。权重补充包另存，详见[模型文件清单](results/precision_release.json)。\n",
        )
        z.writestr("SHA256SUMS", "".join(f"{h}  {p}\n" for p, h in index.items()))
    with ZipFile(out) as bundle:
        assert bundle.testzip() is None
        assert all(
            hashlib.sha256(bundle.read(k)).hexdigest() == v for k, v in index.items()
        )
        print(checks["revision"], len(index), out.stat().st_size)


if __name__ == "__main__":
    main()
