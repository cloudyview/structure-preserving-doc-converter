# Output Schema

The converter writes one run-level manifest and one directory per source book.

## Directory Layout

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

`raw/` is omitted when `--no-raw` is used or when the source format has no raw
extract to store.

## manifest.json

Fields:

- `generated_at`: UTC ISO timestamp.
- `converter_version`: script version.
- `inputs`: input files discovered for the run.
- `output_dir`: absolute output path.
- `books`: summary objects for successfully converted files.
- `errors`: files that failed conversion with a short error message.

## toc.json

Fields:

- `book_id`: stable content-derived identifier; duplicate source outputs may
  append a source-path hash to avoid directory collisions.
- `title`: best available title from metadata, headings, or filename.
- `source_file`: absolute source path.
- `source_format`: `epub`, `pdf`, `txt`, `md`, `markdown`, `html`, or `htm`.
- `metadata`: source metadata extracted from the file.
- `toc`: source TOC entries when available.
- `sections`: generated chunk metadata without full text.
- `quality_flags`: extraction warnings and confidence markers.
- `stats`: page, section, and character counts when available.

## Markdown Front Matter

`book.md` and every chunk begin with simple YAML-compatible front matter. Complex
values are serialized as JSON strings to avoid requiring a YAML dependency.

Each section includes an HTML comment with the source reference. Downstream
pipelines can use the JSON files for exact metadata and the Markdown files for
human review or LLM processing.
