"""Compare all coordinates of matching exports using only Python's standard library."""

import argparse
import array
import ast
import json
import struct
import zipfile
from pathlib import Path


def open_array(f):
    if f.read(8) != b"\x93NUMPY\x01\x00":
        raise ValueError("Expected npy v1")
    count = struct.unpack("<H", f.read(2))[0]
    header = ast.literal_eval(f.read(count).decode("ascii"))
    if header["fortran_order"]:
        raise ValueError("Expected C order")
    return header


def compare(a, b):
    result = {}
    with (
        zipfile.ZipFile(a / "head.npz") as first,
        zipfile.ZipFile(b / "head.npz") as second,
    ):
        for name in ["control_vertices", "faces_local", "lid", "uv"]:
            with first.open(name + ".npy") as left, second.open(name + ".npy") as right:
                h = open_array(left)
                if h != open_array(right):
                    raise ValueError("Header mismatch")
                peak, total, n = 0.0, 0.0, 0
                while True:
                    x, y = left.read(16384), right.read(16384)
                    if len(x) != len(y):
                        raise ValueError("Truncated file")
                    if not x:
                        break
                    if name == "control_vertices":
                        if h["descr"] != "<f4":
                            raise ValueError("Expected float32")
                        for l, r in zip(
                            array.array("f", x), array.array("f", y), strict=True
                        ):
                            error = abs(l - r)
                            peak = max(peak, error)
                            total += error
                            n += 1
                    elif x != y:
                        raise ValueError(name)
                result[name] = (
                    {"max_error": peak, "mean_error": total / n, "count": n}
                    if n
                    else "exact"
                )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args()
    report = compare(args.first, args.second)
    print(report)
    (args.second / "coordinate_comparison.json").write_text(
        json.dumps(report, indent=2), encoding="utf8"
    )
