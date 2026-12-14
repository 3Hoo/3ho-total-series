import argparse
from pathlib import Path
from playwright.sync_api import sync_playwright
import pymupdf


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run", type=Path)
    p.add_argument("--chrome", type=Path)
    a = p.parse_args()
    root = a.run.resolve()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=str(a.chrome) if a.chrome else None, headless=True
        )
        page = browser.new_page()
        page.goto((root / "paper.html").as_uri())
        page.evaluate("document.fonts.ready")
        page.pdf(
            path=str(root / "paper.pdf"),
            prefer_css_page_size=True,
            print_background=True,
        )
        browser.close()
    with pymupdf.open(root / "paper.pdf") as doc:
        text = "\n".join(p.get_text() for p in doc)
        assert len(doc) > 3 and "NativeHead" in text and "LoRA" in text
        print(len(doc), "pages,", len(text), "text characters")


if __name__ == "__main__":
    main()
