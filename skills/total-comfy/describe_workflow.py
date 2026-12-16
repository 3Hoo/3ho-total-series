"""Create missing handwritten sidecars and remove retired generated blocks. No server calls."""
import argparse
from pathlib import Path

from run_workflow import resolve_workflow

START = "<!-- comfy-interface:start -->"
END = "<!-- comfy-interface:end -->"


def update_description(path):
    sidecar = path.with_suffix('.md')
    exists = sidecar.exists()
    old = sidecar.read_text(encoding='utf-8') if exists else (
        f"# {path.stem}\n\n## 용도\n작성 필요.\n\n## 입력 설명\n작성 필요: 호출 키, 의미, 제약.\n\n"
        "## 출력 설명\n작성 필요: 최종 결과와 성공 기준.\n\n## 실행 환경·주의사항\n작성 필요.\n\n"
        "## 실행 예시\n작성 필요.\n")
    if START in old or END in old:
        if old.count(START) != 1 or old.count(END) != 1 or old.index(START) > old.index(END):
            raise ValueError(f"Invalid generated markers; refusing to overwrite {sidecar}")
        start, end = old.index(START), old.index(END) + len(END)
        new = old[:start] + old[end:]
    else:
        new = old
    changed = not exists or new != old
    if changed:
        sidecar.write_text(new, encoding='utf-8')
    return sidecar, changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workflow', nargs='*', help='Bundled filenames or explicit paths; omitted = all bundled workflows')
    args = parser.parse_args()
    paths = [resolve_workflow(p) for p in args.workflow] if args.workflow else sorted((Path(__file__).parent / 'workflows').glob('*.json'))
    for path in paths:
        sidecar, changed = update_description(path)
        print('REVIEW_MANUAL_SECTIONS' if changed else 'UNCHANGED', sidecar)


if __name__ == '__main__':
    main()
