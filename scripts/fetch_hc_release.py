"""Resume original TU Wien prediction checkpoints using verified, bounded HTTP byte ranges."""

import concurrent.futures
import hashlib
import threading
from pathlib import Path
import subprocess
import sys
import time
import zipfile
from scripts.reference_precision_multi import ROOT, URL

MODELS = {"13c": "simply2d_13c_round2.pt", "1h": "h1_dedicated_r2.pt"}
SIZES = {"13c": 1019902459, "1h": 2058724256}


def fetch(key, threads=8):
    symbol = key.removesuffix("_r1")
    first = key != symbol
    name = MODELS[symbol].replace("2.pt", "1.pt") if first else MODELS[symbol]
    root = ROOT.parent.parent / "hc2"
    root.mkdir(exist_ok=True)
    target = root / name
    archive = "simply2d_models_" + symbol + ".zip"
    sums = ROOT / "SHA256SUMS.txt"
    if (
        hashlib.sha256(sums.read_bytes()).hexdigest()
        != "64ea640532d3789b7df59bd47ed385c22c83eee402b3538f29254a6a07e278bd"
    ):
        raise ValueError("Unexpected manifest")
    expected = next(
        t.split()[0]
        for t in sums.read_text().splitlines()
        if t.endswith("  models/" + name)
    )

    def sha(path):
        h = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest()

    if target.is_file() and sha(target) == expected:
        return
    folder = root / (key + "_parts")
    folder.mkdir(exist_ok=True)

    lock = threading.Lock()
    next_request = 0.0

    def part(info):
        nonlocal next_request
        a, b = info
        path = folder / f"{a}_{b}"
        if path.is_file() and path.stat().st_size == b - a:
            return path
        tmp = path.with_suffix(".tmp")
        attempt = 0
        while attempt < 7:
            size = tmp.stat().st_size if tmp.exists() else 0
            if size == b - a:
                tmp.replace(path)
                return path
            if size > b - a:
                raise ValueError("Too many bytes")
            with lock:
                time.sleep(max(0, next_request - time.monotonic()))
                next_request = time.monotonic() + (5.7 if first else 2.5)
            args = [
                "curl",
                "-fsSL",
                "--max-time",
                "250",
                "--connect-timeout",
                "30",
                "--range",
                f"{a+size}-{b-1}",
                URL + archive + "/content",
            ]
            with tmp.open("ab") as f:
                ret = subprocess.run(args, stdout=f, stderr=subprocess.PIPE)
                code = ret.returncode
            if b"429" in ret.stderr:
                with lock:
                    next_request = max(next_request, time.monotonic() + 90)
                print("Waiting after rate limit", time.ctime(), flush=True)
            if tmp.stat().st_size == b - a:
                tmp.replace(path)
                return path
            if code == 0:
                raise ValueError("Unexpected truncated response")
            attempt += 1
            time.sleep((attempt + 1) * 2)
        raise IOError(f"Incomplete chunk {a}-{b}")

    index = ROOT / ("hc_" + symbol + ".idx")
    if not index.exists() or index.stat().st_size != SIZES[symbol]:
        length = SIZES[symbol]
        tail = part((length - 8192, length))
        with index.open("wb") as f:
            f.seek(length - 8192)
            f.write(tail.read_bytes())
    with zipfile.ZipFile(index) as z:
        info = z.getinfo("models/" + name)
        assert (
            info.compress_type == zipfile.ZIP_STORED
            and info.file_size == info.compress_size
        )
        offset = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
    step = (1536 if first else 512) * 1024
    end = offset + info.file_size
    tasks = [(i, min(i + step, end)) for i in range(offset, end, step)]
    todo = [(a, b) for a, b in tasks if not (folder / f"{a}_{b}").exists()]
    print(name, offset, len(tasks), len(todo), time.ctime(), flush=True)
    with concurrent.futures.ThreadPoolExecutor(threads) as ex:
        futures = [ex.submit(part, t) for t in todo]
        bad = []
        for i, f in enumerate(concurrent.futures.as_completed(futures), 1):
            try:
                f.result()
            except Exception as e:
                bad.append(str(e))
            if i % 10 == 0:
                print(
                    symbol,
                    len(tasks) - len(todo) + i,
                    "/",
                    len(tasks),
                    "failed",
                    len(bad),
                    time.ctime(),
                    flush=True,
                )
    if bad:
        raise IOError(bad[:3])
    tmp = target.with_suffix(".staged")
    with tmp.open("wb") as out:
        for t in tasks:
            out.write(part(t).read_bytes())
    if sha(tmp) != expected:
        raise ValueError("Incorrect checksum")
    tmp.replace(target)
    print("Verified", name, expected, flush=True)


if __name__ == "__main__":
    fetch(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8)
