"""Download selected public checkpoints using HTTP range requests with SHA256 checks."""

import sys
from concurrent.futures import ThreadPoolExecutor
import zipfile
import hashlib
from scripts.reference_precision_multi import ROOT, download

ARCHIVE = "simply2d_models_heteronuclei.zip"
SIZE = 153586695


def main(requested):
    index = ROOT / "models.idx"
    if not index.is_file():
        with index.open("wb") as f:
            f.seek(SIZE - 6695)
            f.write(download(ARCHIVE, (SIZE - 6695, SIZE)))
    sums = ROOT / "SHA256SUMS.txt"
    assert (
        hashlib.md5(sums.read_bytes()).hexdigest() == "61bd2e34dafa401612500b82b420cd29"
    )
    expected = {
        line.split()[1]: line.split()[0]
        for line in sums.read_text().splitlines()
        if line.strip()
    }
    with zipfile.ZipFile(index) as z:
        files = z.infolist()

    def fetch(bounds):
        a, b = bounds
        chunk = ROOT / f"checkpoint-{a}-{b}"
        if not chunk.exists() or chunk.stat().st_size != b - a:
            chunk.write_bytes(download(ARCHIVE, bounds))
        return a, chunk

    with ThreadPoolExecutor(max_workers=6) as ex:
        for request in requested:
            symbol, _, mode = request.partition(":")
            mode = mode or "finetune"
            assert mode in ("finetune", "scratch")
            name = f"models/heteronuclei/{symbol}_{mode}.pt"
            assert symbol in ("f19", "p31", "si29", "b11")
            i = next(i for i, n in enumerate(files) if n.filename == name)
            path = ROOT / name
            if (
                path.is_file()
                and hashlib.sha256(path.read_bytes()).hexdigest() == expected[name]
            ):
                continue
            start, end = files[i].header_offset, files[i + 1].header_offset
            step = 256 * 1024
            for j, (offset, chunk) in enumerate(
                ex.map(
                    fetch, [(i, min(end, i + step)) for i in range(start, end, step)]
                )
            ):
                with index.open("r+b") as fp:
                    fp.seek(offset)
                    fp.write(chunk.read_bytes())
                if j % 10 == 0:
                    print(name, j, flush=True)
            with zipfile.ZipFile(index) as z:
                content = z.read(name)
            assert hashlib.sha256(content).hexdigest() == expected[name]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            print("verified", name, flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
