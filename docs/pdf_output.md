# PDF Output

`md`, `html`, `txt` and `epub` → `pdf` all go through one renderer,
`sleepyconvert/utils/pdf_render.py`, which lays the document out with reportlab.

## What is styled

- headings `h1`–`h6`, kept on the same page as the block after them
- bold, italic, underline, strikethrough, super/subscript, inline code, links
- bulleted and numbered lists, nested
- fenced or indented code blocks: shaded and monospaced, long lines wrapped
- block quotes, horizontal rules, tables with a header row
- page numbers in the footer

Markdown uses the `extra` and `sane_lists` extensions. Lists nested with 2 or 3
spaces, as prettier writes them, are re-indented first so they nest correctly.

## Limits

- images are replaced by their alt text
- fonts are Helvetica and Courier, so only Latin-1 glyphs render (no CJK or emoji)
- `~~strike~~` is not Markdown syntax in Python-Markdown; use `<del>` instead
