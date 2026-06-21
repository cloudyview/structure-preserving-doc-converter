---
name: structure-preserving-doc-converter
description: Convert EPUB, PDF, TXT, Markdown, and HTML source documents into structured Markdown plus toc.json and manifest.json provenance metadata. Use when Codex needs batch document conversion, reliable text extraction, chapter/section preservation, source page or EPUB href traceability, or a reusable corpus format for downstream LLM/script processing.
---

# Structure Preserving Doc Converter

## Overview

Use this skill to turn source document collections into a Markdown-first corpus
without throwing away structure or provenance. The bundled script creates a full
book Markdown file, per-section chunks, a `toc.json`, and a run-level
`manifest.json`.

## Default Output Format

Prefer Markdown for working text and JSON for structure/provenance.

- Markdown is easy to diff, chunk, search, and feed into downstream tools.
- `toc.json` keeps hierarchy, source page ranges, EPUB hrefs, and extraction
  flags that plain Markdown cannot represent reliably.
- Optional raw extracts preserve EPUB XHTML or HTML text for later reprocessing.

Read `references/output-schema.md` when a task needs details about the generated
directory layout or JSON fields.

## Quick Start

Run the converter script from any working directory:

```bash
python path/to/skills/structure-preserving-doc-converter/scripts/convert_documents.py \
  path/to/source-documents \
  --output path/to/converted-documents \
  --overwrite
```

Use `--max-files 2` for a smoke test before converting a large library.

## Workflow

1. Inspect the source folder and identify `.epub`, `.pdf`, `.txt`, `.md`,
   `.markdown`, `.html`, and `.htm` files.
2. Run `scripts/convert_documents.py` with an explicit `--output` directory.
3. Check `manifest.json` for errors and quality flags.
4. Review each `books/<book_id>/toc.json` before using chunks downstream.
5. If PDF files have `possible_scanned_pdf` or `no_pdf_outline`, treat the
   extracted structure as lower confidence and consider OCR or manual TOC repair.

## Format Behavior

- EPUB: read package metadata, spine order, EPUB 3 nav or NCX TOC when present,
  and convert XHTML content into Markdown chunks.
- PDF: read metadata and outlines with `pypdf` when available, extract page text
  with `pdfplumber` when available, and fall back to heading inference if no
  outline exists.
- TXT/Markdown: preserve text and split sections from Markdown headings or
  chapter-like lines.
- HTML: convert block structure and headings into Markdown, then split sections.

## Commands

Show options:

```bash
python scripts/convert_documents.py --help
```

Convert a folder recursively:

```bash
python scripts/convert_documents.py ./source-books --output ./converted-books --overwrite
```

Skip raw EPUB/HTML extracts:

```bash
python scripts/convert_documents.py ./source-books --output ./converted-books --no-raw
```

Limit formats:

```bash
python scripts/convert_documents.py ./source-books --formats epub,pdf --output ./converted-books
```

## Quality Rules

- Do not claim the conversion is complete until `manifest.json` has been read.
- Report files listed under `errors`.
- Report quality flags that affect downstream use, especially
  `possible_scanned_pdf`, `no_pdf_outline`, `heading_inferred`, and
  `book_id_disambiguated`, `encoding_repaired`, and `empty_text`.
- Keep originals untouched. Write all generated artifacts to the output folder.
