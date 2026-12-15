"""Render docs/SUBMISSION.md to docs/TailXray-Round2-Submission.html (print it to PDF with Chrome)."""
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[1]
CSS = """
@page { size: A4; margin: 12mm 13mm; }
body { font: 9pt/1.38 Arial, Helvetica, sans-serif; color: #14212a; margin: 0; }
h1 { font-size: 16pt; margin: 0 0 4px; }
h2 { font-size: 11pt; margin: 10px 0 3px; color: #18262f; }
p { margin: 0 0 5px; }
ol, ul { margin: 2px 0 5px; padding-left: 17px; }
li { margin: 0 0 3px; }
table { width: 100%; border-collapse: collapse; margin: 3px 0 5px; font-size: 8.3pt; }
th, td { text-align: left; padding: 3px 5px; border-bottom: 1px solid #c9d5db; vertical-align: top; }
th { background: #18262f; color: #ecede6; }
pre { background: #eef3f5; padding: 5px 8px; border-radius: 3px; font-size: 8pt; margin: 3px 0; white-space: pre-wrap; }
code { font-family: Consolas, "Courier New", monospace; font-size: 8.3pt; }
a { color: #14212a; }
"""
md = (ROOT / "docs" / "SUBMISSION.md").read_text(encoding="utf-8")
body = markdown.markdown(md, extensions=["tables", "fenced_code"])
html = f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Tail X-ray: Round 2 submission</title><style>{CSS}</style></head><body>{body}</body></html>'
out = ROOT / "docs" / "TailXray-Round2-Submission.html"
out.write_text(html, encoding="utf-8")
print(out)
