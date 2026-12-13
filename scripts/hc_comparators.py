"""Fetch all available author-released predictions for OL500, OL500-1H and NP400."""

import hashlib
import zipfile
from concurrent.futures import ThreadPoolExecutor
from scripts.reference_precision_multi import ROOT, ARCHIVE, download


def main():
    checksum = ROOT / "SHA256SUMS.txt"
    if (
        hashlib.sha256(checksum.read_bytes()).hexdigest()
        != "64ea640532d3789b7df59bd47ed385c22c83eee402b3538f29254a6a07e278bd"
    ):
        raise ValueError("Bad checksums")
    hashes = {
        r.split()[1]: r.split()[0]
        for r in checksum.read_text().splitlines()
        if r.strip()
    }
    idx = ROOT / "index.bin"
    with zipfile.ZipFile(idx) as z:
        files = z.infolist()
    ranges = []
    targets = []
    for f, g in zip(files, files[1:]):
        name = f.filename
        if not name.startswith(
            (
                "data/predictions/OL500/",
                "data/predictions/OL500_1H/",
                "data/predictions/NP400/",
            )
        ):
            continue
        dest = ROOT / name
        assert name in hashes and dest.resolve().is_relative_to(ROOT)
        if (
            dest.is_file()
            and hashlib.sha256(dest.read_bytes()).hexdigest() == hashes[name]
        ):
            continue
        targets.append(name)
        if ranges and g.header_offset - ranges[-1][0] < 262144:
            ranges[-1] = (ranges[-1][0], g.header_offset)
        else:
            ranges.append((f.header_offset, g.header_offset))
    print("needed", len(targets), len(ranges), flush=True)

    def get(ab):
        a, b = ab
        p = ROOT / f"comp-{a}-{b}"
        if not p.exists() or p.stat().st_size != b - a:
            p.write_bytes(download(ARCHIVE, ab))
        with idx.open("r+b") as fp:
            fp.seek(a)
            fp.write(p.read_bytes())

    with ThreadPoolExecutor(5) as ex:
        for i, _ in enumerate(ex.map(get, ranges)):
            print(i, flush=True)
    with zipfile.ZipFile(idx) as z:
        for name in targets:
            raw = z.read(name)
            assert hashlib.sha256(raw).hexdigest() == hashes[name]
            (ROOT / name).write_bytes(raw)
    print("verified", len(targets))


if __name__ == "__main__":
    main()
