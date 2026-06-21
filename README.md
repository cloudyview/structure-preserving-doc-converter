# Structure-Preserving Doc Converter

Convert EPUB, PDF, TXT, Markdown, and HTML collections into a Markdown-first
corpus while preserving table-of-contents structure, source locations, and
extraction quality metadata.

This repository is designed as a reusable Codex plugin and as a standalone
Python conversion utility. It is useful when raw document files are too awkward
for downstream search, chunking, review, or LLM processing, but plain text would
throw away the chapter/page/source information you still need.

中文说明见下方 [中文版本](#中文版本), or open
[README.zh-CN.md](README.zh-CN.md).

## Why This Exists

Most batch document conversion tools answer only one question: "Can I get the
text out?"

For research, corpus building, story/script generation, and AI-assisted
analysis, that is usually not enough. You also need to know:

- which book a chunk came from;
- which chapter, section, page, EPUB href, or anchor produced it;
- whether the structure came from a real table of contents or was inferred;
- whether a PDF may be scanned or otherwise low-confidence;
- how to rebuild, inspect, and audit the conversion later.

This converter keeps the text easy to work with while storing the structure in
machine-readable JSON.

## What It Produces

```text
converted-documents/
  manifest.json
  books/
    <book_id>/
      book.md
      toc.json
      chunks/
        0001-section-title.md
        0002-section-title.md
      raw/
        epub_html/
        html/
```

The important artifacts are:

- `manifest.json`: run-level summary, converted books, errors, and quality flags.
- `book.md`: one complete Markdown file per source document.
- `toc.json`: extracted or inferred table of contents, section metadata, source
  references, and stats.
- `chunks/*.md`: per-section Markdown files for downstream processing.
- `raw/`: optional EPUB/HTML source text extracts for audit and reprocessing.

## Supported Inputs

| Format | Behavior |
| --- | --- |
| EPUB | Reads package metadata, spine order, EPUB 3 nav or NCX TOC, then converts XHTML to Markdown. If TOC entries point to anchors inside one XHTML file, the converter tries to split by matching TOC titles to Markdown headings. |
| PDF | Reads metadata and outlines with `pypdf`, extracts page text with `pdfplumber` when available, and falls back to heading inference when no PDF outline exists. |
| TXT / Markdown | Preserves text and splits by Markdown headings or chapter-like lines. |
| HTML / HTM | Converts headings, paragraphs, and list-like block structure into Markdown, then splits into sections. |

## Quick Start

Run the converter directly:

```bash
python skills/structure-preserving-doc-converter/scripts/convert_documents.py \
  ./source-documents \
  --output ./converted-documents \
  --overwrite
```

Smoke-test only the first two discovered files:

```bash
python skills/structure-preserving-doc-converter/scripts/convert_documents.py \
  ./source-documents \
  --output ./converted-smoke \
  --max-files 2 \
  --overwrite
```

Limit formats:

```bash
python skills/structure-preserving-doc-converter/scripts/convert_documents.py \
  ./source-documents \
  --formats epub,pdf \
  --output ./converted-documents
```

Skip raw EPUB/HTML extracts:

```bash
python skills/structure-preserving-doc-converter/scripts/convert_documents.py \
  ./source-documents \
  --output ./converted-documents \
  --no-raw
```

Show all options:

```bash
python skills/structure-preserving-doc-converter/scripts/convert_documents.py --help
```

## Dependencies

The script uses only the Python standard library for EPUB, TXT, Markdown, and
HTML conversion.

PDF support works best with:

```bash
python -m pip install pypdf pdfplumber
```

- `pypdf` is used for PDF metadata, outlines/bookmarks, and fallback page text.
- `pdfplumber` is used for page text extraction when available.

If these packages are missing, non-PDF formats still work. PDF failures are
recorded in `manifest.json`.

## Codex Plugin Usage

This repository contains a Codex plugin manifest:

```text
.codex-plugin/plugin.json
skills/structure-preserving-doc-converter/SKILL.md
```

Once installed as a Codex plugin, ask Codex things like:

- "Convert this folder of EPUB and PDF files into structured Markdown."
- "Extract chapters from these books and keep source page metadata."
- "Build a manifest and toc.json for this document corpus."

The bundled skill tells Codex to run the script, inspect `manifest.json`, and
report quality flags instead of pretending every extraction is equally reliable.

## Quality Flags

The converter may report flags such as:

- `possible_scanned_pdf`: page text is very sparse; OCR may be required.
- `no_pdf_outline`: no PDF bookmarks/outline were available.
- `heading_inferred`: sections were inferred from heading-like text.
- `no_epub_toc`: no EPUB navigation/NCX table of contents was found.
- `epub_toc_partially_unmatched`: some EPUB TOC entries could not be matched to
  headings during anchor-level splitting.
- `book_id_disambiguated`: another source produced the same initial `book_id`,
  so a source-path hash was appended to avoid overwriting outputs.
- `encoding_repaired`: strict decoding failed and the converter used a
  replacement-tolerant text decode to salvage content.
- `empty_text`: the source produced no usable text.

Treat these as review signals before using the corpus downstream.

## Design Principles

- Markdown is the working format because it is readable, searchable, diffable,
  and friendly to chunking pipelines.
- JSON stores provenance because source paths, pages, hrefs, anchors, and
  quality flags do not fit cleanly into plain Markdown.
- Originals are never modified.
- Raw extracts are optional but useful for auditing EPUB/HTML conversion.
- The first priority is preserving actionable text and structure, not images or
  visual layout.

## Current Limitations

- Scanned PDFs require OCR before meaningful text extraction.
- PDF layout reconstruction is intentionally conservative; the script extracts
  reading text and page provenance, not pixel-perfect layout.
- EPUB anchor-level splitting depends on matching TOC titles to headings.
  Difficult or image-heavy EPUBs may need manual review.
- Footnotes, tables, and unusual typography may need project-specific cleanup.

## 中文版本

这个项目可以把 EPUB、PDF、TXT、Markdown、HTML 文档批量转换成适合后续处理的
Markdown 语料库，同时保留目录结构、来源位置和抽取质量信息。

它不是单纯“把文件转成 txt”。它会生成：

- `manifest.json`：整次转换的总清单、错误、质量标记。
- `book.md`：每本书一个完整 Markdown 文件。
- `toc.json`：目录、章节、来源页码、EPUB href/anchor、统计信息。
- `chunks/*.md`：按章节/小节拆分后的 Markdown，方便后续 LLM、搜索、脚本处理。
- `raw/`：可选的 EPUB/HTML 原始文本抽取，便于审计和二次处理。

推荐工作流：

```bash
python skills/structure-preserving-doc-converter/scripts/convert_documents.py \
  ./source-documents \
  --output ./converted-documents \
  --overwrite
```

先小规模测试：

```bash
python skills/structure-preserving-doc-converter/scripts/convert_documents.py \
  ./source-documents \
  --output ./converted-smoke \
  --max-files 2 \
  --overwrite
```

格式建议：

- Markdown 用来做人类可读和后续处理的主文本。
- `toc.json` / `manifest.json` 用来保存 Markdown 不擅长表达的结构和来源信息。
- PDF 如果没有目录或是扫描版，会通过质量标记提醒你，不会假装它已经完美抽取。

PDF 最好安装：

```bash
python -m pip install pypdf pdfplumber
```

当前限制：

- 扫描 PDF 需要先 OCR。
- PDF 重点保留文本和页码来源，不追求复刻版面。
- EPUB 内部锚点拆分依赖 TOC 标题和正文标题匹配，复杂 EPUB 可能需要人工复查。

## License

MIT
