# EPUB Conversions

The `txt` and `epub` document pairs (and every pair involving them) go through one
hub in `sleepyconvert/utils/epub_shared.py`:

```txt
source file --readDocument--> HtmlDocument --writeDocument--> target file
```

`HtmlDocument` is a title plus ordered `DocSection`s (chapter title + HTML body),
the directory relative images resolve against, and a modified time.

## Readers

| Source | How it becomes HTML                                                         |
| ------ | --------------------------------------------------------------------------- |
| `md`   | Python-Markdown with `extra`, `sane_lists`, `toc` (tables, fences, ids)     |
| `html` | `<body>` contents; title from `<title>`, else first `<h1>`                  |
| `txt`  | Paragraphs at blank lines, line breaks kept, markup escaped                 |
| `pdf`  | Text only (pypdf), wrapped lines reflowed into paragraphs                   |
| `epub` | Spine documents in order, images inlined as `data:` URIs                    |

The title falls back to the file name stem.

## Chapters

`splitHtmlIntoSections` splits at top-level `<h1>` when there are two or more,
else at `<h2>`, else keeps one chapter. A lone wrapper (`<main>`, `<div>`, …) is
looked through. PDFs get one chapter per 10 pages ("Pages 1–10").

## EPUB writer

`writeEpub` produces EPUB 3 with an EPUB 2 `toc.ncx` fallback (older Kobo
firmware reads only the NCX):

```txt
mimetype                 # first entry, stored uncompressed (spec requirement)
META-INF/container.xml   # points at OEBPS/content.opf
OEBPS/content.opf        # metadata, manifest, spine
OEBPS/nav.xhtml          # EPUB 3 table of contents
OEBPS/toc.ncx            # EPUB 2 table of contents
OEBPS/style.css          # e-ink friendly stylesheet
OEBPS/section<N>.xhtml   # one per chapter
OEBPS/images/img<N>.*    # embedded images
```

Each chapter is sanitized before writing:

- scripts, styles, forms, media and inline SVG are removed;
- unknown tags (e.g. `<o:p>`, custom elements) are unwrapped, keeping their text;
- only a small attribute allowlist survives (`href`, `src`, `alt`, `id`, …);
- local and `data:` images are embedded; WebP/BMP/etc. are re-encoded as PNG;
  remote images become their `[alt text]`;
- `#anchor` links are rewritten to the chapter holding the anchor; links to
  other local files are unwrapped (those files are not in the book).

Each chapter is then checked to be well-formed XML. If it is not, that chapter
falls back to plain text so one bad chapter never makes the book unreadable.

Output is deterministic for the same input (fixed zip timestamps, identifier
derived from the content), which keeps downstream caches stable.

## Limits

- PDF → anything is text only: no images, tables or layout.
- `→ pdf` output keeps headings, emphasis, lists, code, quotes and tables (see [pdf_output.md](pdf_output.md)); images become alt text and only Latin-1 glyphs render.
