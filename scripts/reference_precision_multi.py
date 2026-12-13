"""Fetch only the required, author-checksummed Simply2D tables. DOI 10.48436/3grjr-bv496."""

import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1] / ".runtime/precision/multi/simply"
URL = "https://researchdata.tuwien.ac.at/api/records/3grjr-bv496/files/"
ARCHIVE = "simply2d_data.zip"
SIZE = 284692380


def download(name, bounds=None):
    command = [
        "curl",
        "--fail",
        "--retry",
        "2",
        "--silent",
        "--show-error",
        "--location",
        "--max-time",
        "115",
    ]
    if bounds:
        a, b = bounds
        command.extend(["--range", f"{a}-{b - 1}"])
    data = subprocess.check_output(command + [URL + name + "/content"])
    if bounds and len(data) != b - a:
        raise ValueError("Incorrect archive range")
    return data


def main():
    ROOT.mkdir(exist_ok=True, parents=True)
    for name, checksum in {
        "LICENSE-CODE": "396a8825a471d518eac6239283f2f688",
        "LICENSE-DATA": "2ab724713fdaf49e4523c4503bfd068d",
        "README.md": "83e4270810f15ec51974679212b77dc6",
        "simply2d_code.zip": "eb6d40886faf9c08464cd2a51552afb2",
    }.items():
        path = ROOT / name
        if not path.exists():
            path.write_bytes(download(name))
        if hashlib.md5(path.read_bytes()).hexdigest() != checksum:
            raise ValueError("Wrong release file " + name)
    f = ROOT / "SHA256SUMS.txt"
    if not f.exists():
        f.write_bytes(download(f.name))
    assert hashlib.md5(f.read_bytes()).hexdigest() == "61bd2e34dafa401612500b82b420cd29"
    expected = {
        line.split()[1]: line.split()[0]
        for line in f.read_text().splitlines()
        if line.strip()
    }
    index = ROOT / "index.bin"
    if not index.exists():
        with index.open("wb") as x:
            x.seek(SIZE - 67380)
            x.write(download(ARCHIVE, (SIZE - 67380, SIZE)))
    with zipfile.ZipFile(index) as z:
        infos = z.infolist()
    ranges = []
    paths = []
    for i, nexti in zip(infos, infos[1:] + [None]):
        name = i.filename
        if (
            name.startswith(("data/heteronuclei/recent/", "data/benchmarks/"))
            or name.startswith("data/heteronuclei/corpora/")
            or name == "data/heteronuclei/rao_pfas_keys.csv"
            or name.startswith("data/heteronuclei/predictions/")
            and name.endswith(("/ours.csv", "/scratch.csv"))
            or name.startswith("data/heteronuclei/splits/")
            and name.endswith(".json")
            or name.startswith(("data/predictions/OL500", "data/predictions/NP400"))
            and any(
                x in name
                for x in ("/nmrnet.", "/nmrnetpp.", "/simply2d.", "/simply2d_1h.")
            )
        ):
            assert name in expected
            assert (ROOT / name).resolve().is_relative_to(ROOT)
            paths.append(name)
            if (ROOT / name).exists() and hashlib.sha256(
                (ROOT / name).read_bytes()
            ).hexdigest() == expected[name]:
                continue
            a = i.header_offset
            b = nexti.header_offset if nexti else SIZE - 1000
            if ranges and ranges[-1][1] == a and b - ranges[-1][0] < 126000:
                ranges[-1] = (ranges[-1][0], b)
            else:
                ranges.extend((j, min(j + 262144, b)) for j in range(a, b, 262144))

    def get(bounds):
        a, b = bounds
        part = ROOT / f"part-{a}-{b}"
        if not part.is_file() or part.stat().st_size != b - a:
            part.write_bytes(download(ARCHIVE, bounds))
        with index.open("r+b") as fp:
            fp.seek(a)
            fp.write(part.read_bytes())
        return bounds

    with ThreadPoolExecutor(max_workers=4) as ex:
        for a, b in ex.map(get, ranges):
            print("received", a, b, flush=True)
    with zipfile.ZipFile(index) as z:
        for n in paths:
            content = z.read(n)
            assert hashlib.sha256(content).hexdigest() == expected[n]
            dest = ROOT / n
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_bytes(content)
    print("verified", len(paths))


if __name__ == "__main__":
    main()
