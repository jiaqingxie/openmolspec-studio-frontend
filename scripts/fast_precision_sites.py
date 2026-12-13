"""Exact nearest-neighbor accelerator for evaluation, checked against the worker implementation."""

import ctypes
import subprocess
import tempfile
from functools import lru_cache
import numpy as np
from scripts.cache_precision_sites import WEAK, ROOT, DIR


def accelerate(model):
    library = model.base.library
    raw_search = library.nearest
    with tempfile.TemporaryDirectory(dir=DIR) as temp:
        file = temp + "/nearest.so"
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-O3",
                "-march=native",
                "-shared",
                "-fPIC",
                str(ROOT / "scripts/nearest_precision_sites.cpp"),
                "-o",
                file,
            ],
            check=True,
        )
        search = ctypes.CDLL(file).top8
    vec = ctypes.c_void_p
    search.argtypes = [vec, vec, ctypes.c_int, vec, ctypes.c_int, vec, vec]
    search.restype = None
    words = np.ascontiguousarray(np.load(WEAK / "library.npz")["words"], np.uint64)
    assert words.shape == (len(library.fingerprints), 8)
    sizes = np.bitwise_count(words).sum(1).astype(np.int32)
    checked = 0

    @lru_cache(8)
    def nearest(key):
        nonlocal checked
        fp = np.frombuffer(key, dtype=np.uint64)
        assert len(fp) == 8
        indices = np.zeros(8, np.int32)
        scores = np.zeros(8, np.float64)
        search(
            words.ctypes.data,
            sizes.ctypes.data,
            len(words),
            fp.ctypes.data,
            1,
            indices.ctypes.data,
            scores.ctypes.data,
        )
        if checked < 8 or checked % 1200 == 0:
            i, s = raw_search(np.unpackbits(fp.view(np.uint8)))
            np.testing.assert_array_equal(indices, i)
            np.testing.assert_array_equal(scores, s)
        checked += 1
        return indices, scores

    library.nearest = lambda fp: nearest(np.packbits(fp > 0).tobytes())
