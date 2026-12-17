"""Check local reference integrity without loading any neural network or 3D asset."""

import hashlib
import json
import zipfile
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs/direct/transfer_shape"


class Links(HTMLParser):
    count = 0

    def handle_starttag(self, tag, attrs):
        for attr, link in attrs:
            if attr in ("href", "src") and not link.startswith("https://"):
                if not (OUT / link).is_file():
                    raise FileNotFoundError(link)
                self.count += 1


def check():
    page = Links()
    page.feed((OUT / "review.html").read_text(encoding="utf8"))
    page.close()
    package = ROOT / "runs/direct/transfer/totalhead_portable.zip"
    with package.open("rb") as raw:
        digest = hashlib.file_digest(raw, "sha256").hexdigest()
    if package.with_suffix(".zip.sha256").read_text().split()[0] != digest:
        raise ValueError("Digest mismatch")
    with zipfile.ZipFile(package) as z:
        for member, expected in json.loads(z.read("SHA256.json")).items():
            with z.open(member) as f, (ROOT / member).open("rb") as orig:
                if (
                    not hashlib.file_digest(f, "sha256").hexdigest()
                    == expected
                    == hashlib.file_digest(orig, "sha256").hexdigest()
                ):
                    raise ValueError(member)
    report = json.loads((OUT / "calibration.json").read_text(encoding="utf8"))
    rows = report["rows"]
    summary = report["summary"]
    if len({(r["case"], r["view"]) for r in rows}) != 15:
        raise ValueError("Missing calibration case")
    for key in (
        "prediction",
        "original",
        "original_eye",
        "prediction_eye",
        "shuffled",
        "prior",
    ):
        if abs(sum(r[key] for r in rows) / len(rows) - summary[key]) > 1e-7:
            raise ValueError(key)
    print("Local links", page.count, "bundle", digest, "views", len(rows))


if __name__ == "__main__":
    check()
