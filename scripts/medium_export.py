"""Build a Medium-ready copy of the blog post in docs/blog/medium/.

    uv run --with markdown python scripts/medium_export.py

Medium has no tables and can't see images on your disk, so this:
- renders each markdown table as a PNG in the post's style (Medium shows it as an image);
- copies every image into docs/blog/medium/img/, numbered in the order they appear;
- writes post.html: open it in a browser, select all, paste into Medium's editor. Headings, bold,
  lists, links and code keep their formatting. Where an image goes, a line "IMAGE n: file" marks
  the spot: drag that file from img/ onto the line (Medium uploads it) and delete the marker.
"""
from __future__ import annotations

import html
import re
import shutil
import subprocess
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "blog" / "recipe-cart.md"
OUT = ROOT / "docs" / "blog" / "medium"
IMG = OUT / "img"

TABLE_CSS = """
body { margin: 0; background: #FBF7F0; font-family: 'Source Sans 3', 'Segoe UI', system-ui, sans-serif; }
.wrap { display: inline-block; padding: 28px; background: #FBF7F0; }
table { border-collapse: separate; border-spacing: 0; background: #fff; border: 1px solid #E8E0D3;
  border-radius: 14px; overflow: hidden; font-size: 20px; color: #1E2A24; min-width: 720px; }
th { background: #1F6F50; color: #fff; text-align: left; padding: 14px 20px; font-weight: 600; }
td { padding: 13px 20px; border-top: 1px solid #F0E9DD; }
tr:nth-child(even) td { background: #FFFBF4; }
td:not(:first-child), th:not(:first-child) { text-align: right; }
"""


def _tables(md: str) -> list[tuple[int, int, str]]:
    """(start, end, table markdown) for each run of lines starting with '|'."""
    out, lines, i = [], md.split("\n"), 0
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line) + 1)
    while i < len(lines):
        if lines[i].startswith("|"):
            j = i
            while j < len(lines) and lines[j].startswith("|"):
                j += 1
            out.append((offsets[i], offsets[j] - 1, "\n".join(lines[i:j])))
            i = j
        else:
            i += 1
    return out


def _cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


def _table_html(table_md: str) -> str:
    rows = [r for r in table_md.split("\n") if not re.fullmatch(r"\|?[\s:|-]+\|?", r)]
    inline = lambda c: markdown.markdown(c).removeprefix("<p>").removesuffix("</p>")  # noqa: E731
    head = "".join(f"<th>{inline(c)}</th>" for c in _cells(rows[0]))
    body = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in _cells(r)) + "</tr>" for r in rows[1:])
    return (f"<!doctype html><meta charset='utf-8'><style>{TABLE_CSS}</style>"
            f"<div class='wrap'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>")


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    IMG.mkdir(parents=True)
    md = SRC.read_text()

    # Tables -> PNG, replaced by an image reference.
    jobs = []
    for k, (start, end, table) in reversed(list(enumerate(_tables(md), 1))):
        page = OUT / f"_table{k}.html"
        page.write_text(_table_html(table))
        png = OUT / f"_table{k}.png"
        jobs.append((page, png))
        md = md[:start] + f"![Table {k}]({png.name})" + md[end:]
    if jobs:
        subprocess.run(["node", str(ROOT / "tests" / "e2e" / "render_tables.js"),
                        *[str(p) for job in jobs for p in job]], check=True,
                       env={**__import__("os").environ,
                            "NODE_PATH": subprocess.run(["npm", "root", "-g"], capture_output=True,
                                                        text=True).stdout.strip()})

    # Images -> numbered copies and a marker line where each goes.
    n = 0

    def image(m: re.Match) -> str:
        nonlocal n
        n += 1
        alt, ref = m.group(1), m.group(2)
        src = (OUT / ref) if ref.startswith("_table") else (SRC.parent / ref).resolve()
        name = f"{n:02d}-{Path(ref).stem.lstrip('_')}.png"
        shutil.copy(src, IMG / name)
        return f"**IMAGE {n}: img/{name}** ({alt})"

    md = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", image, md)
    for f in OUT.glob("_table*"):
        f.unlink()

    body = markdown.markdown(md, extensions=["fenced_code"])
    (OUT / "post.html").write_text(
        "<!doctype html><meta charset='utf-8'><title>Recipe Cart: Medium copy</title>"
        "<style>body{max-width:720px;margin:40px auto;font:19px/1.6 Georgia,serif;color:#222}"
        "strong{color:inherit} p>strong:only-child{background:#FFF1D6;padding:2px 6px}"
        "pre{background:#f4f4f4;padding:12px;overflow:auto;font-size:14px}</style>" + body)
    print(f"wrote {OUT.relative_to(ROOT)}/post.html and {n} images in img/")


if __name__ == "__main__":
    main()
