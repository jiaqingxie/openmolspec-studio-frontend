"""Resume H/C weights in a single queue. Share conservative rate limits across the four files."""

import concurrent.futures
import hashlib, sys, os, subprocess, time, re, zipfile, threading
from pathlib import Path
from scripts.fetch_hc_release import ROOT, URL, SIZES, MODELS
from scripts.hc_public_panels import WORK, checksums

OUT = WORK / "ranges"
OUT.mkdir(exist_ok=True)
lock = threading.Lock()
next_allowed = 0


def pause(delay):
    global next_allowed
    with lock:
        next_allowed = max(next_allowed, time.monotonic() + delay)


def permit():
    global next_allowed
    while True:
        with lock:
            eta = next_allowed - time.monotonic()
            if eta <= 0:
                next_allowed = time.monotonic() + 4.2
                return
        time.sleep(max(0.1, eta))


def read_bytes(t):
    key, a, b, path = t
    symbol = key.removesuffix("_r1")
    url = URL + "simply2d_models_" + symbol + ".zip/content"
    tmp = path.with_suffix(".tmp")
    if path.is_file() and path.stat().st_size == b - a:
        return path
    for _ in range(10):
        size = tmp.stat().st_size if tmp.exists() else 0
        if size == b - a:
            break
        if not 0 <= size < b - a:
            raise IOError("Wrong partial length")
        part = path.with_suffix(f".{size}.received")
        if part.exists() and 0 < part.stat().st_size <= b - a - size:
            with tmp.open("ab") as out:
                out.write(part.read_bytes())
            continue
        permit()
        cmd = [
            "curl",
            "-sSL",
            "--fail",
            "--connect-timeout",
            "20",
            "--max-time",
            "360",
            "-D",
            "-",
            "--range",
            f"{a+size}-{b-1}",
            "-o",
            str(part),
            url,
        ]
        res = subprocess.run(cmd, capture_output=True)
        headers = res.stdout.decode("latin1").lower()
        retry = re.findall(r"retry-after:\s*(\d+)", headers)
        if " 429 " in headers:
            seconds = max(30, int(retry[-1]) + 3 if retry else 100)
            pause(seconds)
            print("rate pause", seconds, time.ctime(), flush=True)
            continue
        if (
            f"content-range: bytes {a+size}-{b-1}/{SIZES[symbol]}" not in headers
            or not part.exists()
        ):
            print("range retry", key, a, res.returncode, time.ctime(), flush=True)
            time.sleep(20)
            continue
        if part.stat().st_size > b - a - size:
            raise IOError("Range overrun")
        with tmp.open("ab") as f:
            f.write(part.read_bytes())
        if tmp.stat().st_size == b - a:
            break
    if not tmp.exists() or tmp.stat().st_size != b - a:
        raise IOError("Incomplete part")
    tmp.replace(path)
    return path


def plan(key):
    symbol = key.removesuffix("_r1")
    filename = (
        MODELS[symbol] if key == symbol else MODELS[symbol].replace("2.pt", "1.pt")
    )
    dest = WORK / filename
    expected = checksums()["models/" + filename]
    if dest.is_file() and sha(dest) == expected:
        return [], [], dest, expected
    with zipfile.ZipFile(ROOT / ("hc_" + symbol + ".idx")) as z:
        info = z.getinfo("models/" + filename)
        base = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
    end = base + info.file_size
    step = 524288 if key == symbol else 1572864
    tasks = []
    parts = []
    start = None

    def add(a, b):
        p = OUT / f"{key}_{a}_{b}"
        parts.append(p)
        if not p.exists():
            tasks.append((key, a, b, p))

    for a in range(base, end, step):
        b = min(end, a + step)
        path = WORK / (key + "_parts") / f"{a}_{b}"
        if path.exists() and path.stat().st_size == b - a:
            if start is not None:
                add(start, a)
                start = None
            parts.append(path)
        else:
            if start is None:
                start = a
            if b - start >= 1572864 or b == end:
                add(start, b)
                start = None
    return tasks, parts, dest, expected


def sha(file):
    h = hashlib.sha256()
    with file.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def seal(parts, dest, expected):
    if not parts:
        return
    tmp = dest.with_suffix(".staged")
    with tmp.open("wb") as f:
        for p in parts:
            f.write(p.read_bytes())
    if sha(tmp) != expected:
        raise RuntimeError("Checkpoint checksum mismatch " + dest.name)
    tmp.replace(dest)
    print("verified", dest.name, time.ctime(), flush=True)


def main():
    keys = ["13c", "1h", "13c_r1", "1h_r1"]
    all_parts = {k: plan(k) for k in keys}
    tasks = []
    left = {}
    for k, (todo, parts, dest, expected) in all_parts.items():
        print(k, len(todo), sum(b - a for _, a, b, _ in todo), flush=True)
        left[k] = len(todo)
        if not todo:
            seal(parts, dest, expected)
        tasks.extend(todo)
    with concurrent.futures.ThreadPoolExecutor(26) as ex:
        futures = {ex.submit(read_bytes, t): t for t in tasks}
        for j, f in enumerate(concurrent.futures.as_completed(futures)):
            k = futures[f][0]
            f.result()
            left[k] -= 1
            if not left[k]:
                seal(*all_parts[k][1:])
            if j % 5 == 0:
                print("remaining", left, time.ctime(), flush=True)


if __name__ == "__main__":
    main()
