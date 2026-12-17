"""Stitch the verified best outputs of all executed TotalHead methods into runs/all_methods_best_compare.png."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"


def _crop_cell(im: Image.Image, n_cols: int, n_rows: int, col: int, row: int, sz: int = 256) -> Image.Image:
    w, h = im.size
    cw = w / n_cols
    ch = h / n_rows
    box = (int(round(col * cw)), int(round(row * ch)), int(round((col + 1) * cw)), int(round((row + 1) * ch)))
    return im.crop(box).convert("RGB").resize((sz, sz), Image.Resampling.LANCZOS)


def main() -> None:
    cache: Dict[Path, Image.Image] = {}

    def load(rel: str) -> Image.Image:
        p = RUNS / rel
        if p not in cache:
            cache[p] = Image.open(p)
        return cache[p]

    rows: List[Tuple[str, List[Tuple[str, str, int, int, int, int]]]] = [
        (
            "1. Neural Template Deform | audit-v3 base-v3 (akane/ICT fixed topology morphs)",
            [
                ("audit-v3/master_audit_sheet.png", "Input", 7, 6, 0, 5),
                ("audit-v3/master_audit_sheet.png", "Front", 7, 6, 1, 5),
                ("audit-v3/master_audit_sheet.png", "3Q", 7, 6, 2, 5),
                ("audit-v3/master_audit_sheet.png", "Wire", 7, 6, 4, 5),
                ("audit-v3/master_audit_sheet.png", "Blink", 7, 6, 5, 5),
            ],
        ),
        (
            "2. Track 2A: AR Native Quad | BPT & TotalHead-AR (3090) & Pointer-AR",
            [
                ("retopo_bench/track2a_vs_2b_compare.png", "Amarillo Input HP", 6, 3, 0, 0),
                ("retopo_bench/track2a_vs_2b_compare.png", "BPT (qr=0.65 nm=1)", 6, 3, 1, 0),
                ("totalhead-ar-v2-3090-mid/audit_best/ar_audit_sheet.png", "TotalHead-AR (3090)", 6, 2, 1, 0),
                ("ar-pointer-exp/audit_best/ar_audit_sheet.png", "Pointer-AR", 6, 2, 1, 0),
                ("retopo_bench/track2a_vs_2b_compare.png", "BPT Raccoon", 6, 3, 1, 2),
            ],
        ),
        (
            "3A. Track 2B on Multi-Part Assets | e2e_v2_2 (Snow / Rain / Raccoon)",
            [
                ("e2e_v2_2/e2e_rig_sheet.png", "Snow Rest+Rig", 5, 5, 0, 2),
                ("e2e_v2_2/e2e_rig_sheet.png", "Snow JawOpen", 5, 5, 1, 2),
                ("e2e_v2_2/e2e_rig_sheet.png", "Rain Blink", 5, 5, 2, 1),
                ("e2e_v2_2/e2e_rig_sheet.png", "Raccoon Rest+Rig", 5, 5, 0, 3),
                ("retopo_bench/track2a_vs_2b_compare.png", "Raccoon 2B Wire", 6, 3, 4, 2),
            ],
        ),
        (
            "3B. Track 2B Single-Image Best Silhouette | Hi3D -> QF Guard -> Texture/SDF -> HairDeck",
            [
                ("tatsumaki_e2e/tatsumaki_v2_compare_sheet.png", "v2 Hi3D HP", 5, 3, 1, 0),
                ("tatsumaki_e2e/tatsumaki_v2_compare_sheet.png", "v2 QF Wire (bnd=0)", 5, 3, 3, 0),
                ("tatsumaki_e2e/tatsumaki_v2_compare_sheet.png", "v2 Textured Front", 5, 3, 1, 1),
                ("tatsumaki_e2e/tatsumaki_v2_compare_sheet.png", "v2 SDF Cel +45", 5, 3, 3, 1),
                ("tatsumaki_e2e/final_with_hair/tatsumaki_v2_hair_audit.png", "v2 + HairDeck", 5, 1, 0, 0),
            ],
        ),
        (
            "4. Phase 1 Naive Non-Rigid Wrap (akane onto Hi3D) | 5-Parts + Real Gaze + HairDeck",
            [
                ("phase1_tatsumaki/tatsumaki_phase1_audit_sheet.png", "Phase 1 Quad Wire", 5, 3, 2, 0),
                ("phase1_tatsumaki/tatsumaki_phase1_audit_sheet.png", "Phase 1 5-Parts", 5, 3, 3, 0),
                ("phase1_tatsumaki/tatsumaki_phase1_audit_sheet.png", "Blink (Eyelids)", 5, 3, 1, 1),
                ("phase1_tatsumaki/tatsumaki_phase1_audit_sheet.png", "LookLeft (Gaze)", 5, 3, 2, 1),
                ("phase1_tatsumaki/tatsumaki_phase1_audit_sheet.png", "With HairDeck", 5, 3, 3, 2),
            ],
        ),
    ]

    sz = 256
    hdr_h = 28
    row_h = hdr_h + sz
    sheet = Image.new("RGB", (5 * sz, len(rows) * row_h), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)

    for r_i, (title, cells) in enumerate(rows):
        y0 = r_i * row_h
        draw.rectangle([0, y0, 5 * sz, y0 + hdr_h - 1], fill=(28, 32, 38))
        draw.text((8, y0 + 7), title, fill=(235, 240, 245))
        for c_i, (rel, lbl, ncols, nrows, c, r) in enumerate(cells):
            tile = _crop_cell(load(rel), ncols, nrows, c, r, sz=sz)
            x, y = c_i * sz, y0 + hdr_h
            sheet.paste(tile, (x, y))
            draw.rectangle([x + 4, y + 4, x + 175, y + 20], fill=(0, 0, 0))
            draw.text((x + 8, y + 6), lbl, fill=(225, 235, 240))

    out_p = RUNS / "all_methods_best_compare.png"
    sheet.save(out_p)
    print("Saved:", out_p, sheet.size)


if __name__ == "__main__":
    main()
