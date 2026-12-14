import argparse
import json
from pathlib import Path
import statistics as st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run", type=Path)
    a = ap.parse_args()
    pack = json.loads((a.run / "pack/manifest.json").read_text("utf8"))["cases"]
    cfg = json.loads((a.run / "model/config.json").read_text())
    hist = [
        json.loads(l) for l in (a.run / "model/history.jsonl").read_text().splitlines()
    ]
    out = {
        "config": cfg,
        "train_views": sum(len(c["views"]) for c in pack if c["split"] == "train"),
        "test_views": sum(len(c["views"]) for c in pack if c["split"] == "test"),
        "cases": [
            {
                k: c[k]
                for k in [
                    "id",
                    "family",
                    "split",
                    "V",
                    "F",
                    "n_quads",
                    "known_pose_vertices",
                ]
            }
            | {"view_count": len(c["views"])}
            for c in pack
        ],
        "training_seconds": sum(l["seconds"] for l in hist),
        "peak_bytes": max(l["peak_allocated_bytes"] for l in hist),
        "training_epochs": len(hist),
        "checkpoints": {},
    }
    lines = [
        "|원본|제작 계열|분할|그림|정점|면|쿼드|",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    for c in out["cases"]:
        lines.append(
            f"|{c['id']}|{c['family']}|{c['split']}|{c['view_count']}|{c['V']:,}|{c['F']:,}|{c['n_quads']:,}|"
        )
    lines += [
        "",
        "|epoch|대상|면적 표본 거리 ↓|검색 기준선 ↓|역할 F1 ↑|사용 정점 % ↑|비다양체 변 % ↓|유효 표면 뷰|구조 미거부|",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for ep in (1, 12):
        metrics = json.loads((a.run / f"eval-{ep:03}/metrics.json").read_text("utf8"))
        out["checkpoints"][str(ep)] = []
        for case in metrics["cases"]:
            vs = case["views"]
            mean = lambda key: (
                st.mean(v[key] for v in vs if v[key] is not None)
                if any(v[key] is not None for v in vs)
                else None
            )
            base = [
                v["retrieval"]["surface_distance"]
                for v in vs
                if v["retrieval"] is not None
                and v["retrieval"]["surface_distance"] is not None
            ]
            non = [
                v["geometry"]["nonmanifold_edge_fraction"]
                for v in vs
                if v["geometry"]["nonmanifold_edge_fraction"] is not None
            ]
            q = dict(
                case=case["case"],
                split=case["split"],
                surface=mean("surface_distance"),
                retrieval=st.mean(base) if base else None,
                distance=mean("symmetric_vertex_distance"),
                f1=mean("role_surface_macro_f1"),
                used=st.mean(v["geometry"]["used_vertex_fraction"] for v in vs),
                nonmanifold=st.mean(non) if non else None,
                surface_views=sum(v["surface_distance"] is not None for v in vs),
                not_rejected=sum(v["topology_screen"] != "reject" for v in vs),
                views=len(vs),
            )
            out["checkpoints"][str(ep)].append(q)
            fmt = lambda x: "—" if x is None else f"{x:.4f}"
            lines.append(
                f"|{ep}|{q['case']} ({q['split']})|{fmt(q['surface'])}|{fmt(q['retrieval'])}|{fmt(q['f1'])}|{q['used'] * 100:.1f}|{fmt(None if q['nonmanifold'] is None else 100 * q['nonmanifold'])}|{q['surface_views']}/{len(vs)}|{q['not_rejected']}/{len(vs)}|"
            )
    (a.run / "summary.json").write_text(json.dumps(out, indent=2), encoding="utf8")
    (a.run / "tables.md").write_text("\n".join(lines) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
