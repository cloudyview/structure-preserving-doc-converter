#!/usr/bin/env python3
"""Convert source documents into structured, source-traceable Markdown."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import posixpath
import re
import shutil
import sys
import traceback
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote
import xml.etree.ElementTree as ET


VERSION = "0.1.0"
SUPPORTED_EXTENSIONS = {
    ".epub",
    ".pdf",
    ".txt",
    ".md",
    ".markdown",
    ".html",
    ".htm",
}
TEXT_EXTENSIONS = {".txt", ".md", ".markdown"}
HTML_EXTENSIONS = {".html", ".htm"}
CHAPTER_RE = re.compile(
    r"^(chapter\s+[0-9ivxlcdm]+|part\s+[0-9ivxlcdm]+|book\s+[0-9ivxlcdm]+|"
    r"[0-9]{1,3}[\.)]\s+\S|"
    r"第[一二三四五六七八九十百千万0-9]+[章节篇回部卷]\s*\S*|"
    r"[一二三四五六七八九十]+、\S)",
    re.IGNORECASE,
)


@dataclass
class Section:
    id: str
    title: str
    level: int
    ordinal: int
    source: dict[str, Any]
    text: str


@dataclass
class Book:
    book_id: str
    title: str
    source_file: str
    source_format: str
    metadata: dict[str, Any]
    toc: list[dict[str, Any]]
    sections: list[Section]
    quality_flags: list[str]
    stats: dict[str, Any]


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def compact_inline(value: str) -> str:
    return re.sub(r"[ \t\r\n\f\v]+", " ", value).strip()


def normalize_markdown(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in value.split("\n")]
    out: list[str] = []
    blank_count = 0
    for line in lines:
        if line.strip():
            blank_count = 0
            out.append(line)
        else:
            blank_count += 1
            if blank_count <= 2:
                out.append("")
    return "\n".join(out).strip() + ("\n" if out else "")


def decode_bytes(data: bytes) -> tuple[str, str]:
    head = data[:256].decode("ascii", errors="ignore")
    declared = re.search(r"encoding=[\"']([^\"']+)[\"']", head, re.IGNORECASE)
    candidates = []
    if declared:
        candidates.append(declared.group(1))
    candidates.extend(["utf-8-sig", "utf-8", "gb18030", "big5"])
    seen: set[str] = set()
    for encoding in candidates:
        normalized = encoding.lower()
        if normalized in seen:
            continue
        seen.add(normalized)
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
        except LookupError:
            continue

    repaired_candidates: list[tuple[str, str]] = []
    for encoding in ["gb18030", "big5", "utf-8"]:
        try:
            repaired_candidates.append((data.decode(encoding, errors="replace"), f"{encoding}-replace"))
        except LookupError:
            continue
    repaired_candidates.append((data.decode("latin-1"), "latin-1"))
    return max(repaired_candidates, key=lambda item: text_decode_score(item[0]))


def text_decode_score(value: str) -> int:
    cjk = sum(1 for char in value if "\u3400" <= char <= "\u9fff")
    replacement = value.count("\ufffd")
    mojibake = sum(1 for char in value if char in "ÃÄÅÆÇÈÉÊËÌÍÎÏÐÑÒÓÔÕÖ×ØÙÚÛÜÝÞßàáâãäåæçèéêëìíîï")
    controls = sum(1 for char in value if ord(char) < 32 and char not in "\n\r\t")
    return (cjk * 6) - (replacement * 5) - (mojibake * 2) - (controls * 20)


def file_hash(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()[:12]


def source_path_hash(path: Path) -> str:
    return hashlib.sha1(str(path.resolve()).encode("utf-8")).hexdigest()[:8]


def slugify(value: str, fallback: str = "item") -> str:
    value = value.lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    value = re.sub(r"-+", "-", value).strip("-")
    return value[:64] or fallback


def safe_filename(value: str, fallback: str = "item") -> str:
    value = unquote(value).replace("\\", "/").split("/")[-1]
    stem = Path(value).stem
    suffix = Path(value).suffix.lower()
    return slugify(stem, fallback) + suffix


def yaml_quote(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def front_matter(fields: dict[str, Any]) -> str:
    lines = ["---"]
    for key, value in fields.items():
        lines.append(f"{key}: {yaml_quote(value)}")
    lines.append("---")
    lines.append("")
    return "\n".join(lines)


def first_heading(markdown: str) -> tuple[str, int] | None:
    for line in markdown.splitlines():
        match = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if match:
            return match.group(2).strip(), len(match.group(1))
    return None


def title_is_usable(value: Any) -> bool:
    if value is None:
        return False
    text = compact_inline(str(value))
    if not text or text.casefold() in {"untitled", "none", "null"}:
        return False
    controls = sum(1 for char in text if ord(char) < 32)
    private_use = sum(1 for char in text if "\ue000" <= char <= "\uf8ff")
    replacement = text.count("\ufffd")
    suspicious = sum(
        1
        for char in text
        if not (
            char.isalnum()
            or char.isspace()
            or char in ".,;:!?()[]{}'\"-/\\&+_#·•—–《》【】（）"
            or "\u3400" <= char <= "\u9fff"
        )
    )
    return controls == 0 and private_use == 0 and replacement == 0 and suspicious / max(len(text), 1) <= 0.18


def choose_title(*candidates: Any) -> str:
    for candidate in candidates:
        if title_is_usable(candidate):
            return compact_inline(str(candidate))
    for candidate in candidates:
        if candidate is not None and compact_inline(str(candidate)):
            return compact_inline(str(candidate))
    return "Untitled"


def markdown_heading_markers(markdown: str) -> list[dict[str, Any]]:
    markers: list[dict[str, Any]] = []
    for line_index, line in enumerate(markdown.splitlines()):
        match = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if match:
            markers.append(
                {
                    "title": match.group(2).strip(),
                    "line": line_index,
                    "level": len(match.group(1)),
                }
            )
    return markers


def title_match_key(value: str) -> str:
    value = html.unescape(compact_inline(value)).casefold()
    value = re.sub(r"[\W_]+", " ", value, flags=re.UNICODE)
    return compact_inline(value)


def titles_match(toc_title: str, heading_title: str) -> bool:
    toc_key_value = title_match_key(toc_title)
    heading_key_value = title_match_key(heading_title)
    if not toc_key_value or not heading_key_value:
        return False
    return (
        toc_key_value == heading_key_value
        or heading_key_value.startswith(toc_key_value + " ")
        or toc_key_value.startswith(heading_key_value + " ")
    )


def strip_duplicate_heading(markdown: str, title: str) -> str:
    lines = markdown.splitlines()
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        match = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if match and compact_inline(match.group(1)).casefold() == compact_inline(title).casefold():
            return "\n".join(lines[:index] + lines[index + 1 :]).strip()
        return markdown.strip()
    return markdown.strip()


class MarkdownHTMLParser(HTMLParser):
    heading_tags = {"h1", "h2", "h3", "h4", "h5", "h6"}
    block_tags = {
        "address",
        "article",
        "aside",
        "blockquote",
        "body",
        "dd",
        "div",
        "dl",
        "dt",
        "figcaption",
        "footer",
        "form",
        "header",
        "hr",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "ul",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self.current: list[str] = []
        self.heading_level: int | None = None
        self.list_item = False
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "noscript"}:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag in self.heading_tags:
            self.flush()
            self.heading_level = int(tag[1])
        elif tag == "li":
            self.flush()
            self.list_item = True
        elif tag == "br":
            self.current.append("\n")
        elif tag in self.block_tags:
            self.flush()

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "noscript"} and self.skip_depth:
            self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if tag in self.heading_tags or tag == "li" or tag in self.block_tags:
            self.flush()
        if tag in self.heading_tags:
            self.heading_level = None
        if tag == "li":
            self.list_item = False

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        if data:
            self.current.append(html.unescape(data))

    def flush(self) -> None:
        text = compact_inline("".join(self.current))
        self.current = []
        if not text:
            return
        if self.heading_level:
            text = f"{'#' * self.heading_level} {text}"
        elif self.list_item:
            text = f"- {text}"
        self.blocks.append(text)

    def markdown(self) -> str:
        self.flush()
        return normalize_markdown("\n\n".join(self.blocks))


class LinkHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[dict[str, Any]] = []
        self.current_href: str | None = None
        self.current_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        attrs_dict = dict(attrs)
        href = attrs_dict.get("href")
        if href:
            self.current_href = href
            self.current_text = []

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self.current_href:
            title = compact_inline("".join(self.current_text))
            if title:
                self.links.append({"title": title, "href": self.current_href, "level": 1})
            self.current_href = None
            self.current_text = []

    def handle_data(self, data: str) -> None:
        if self.current_href:
            self.current_text.append(data)


def html_to_markdown(value: str) -> str:
    parser = MarkdownHTMLParser()
    parser.feed(value)
    return parser.markdown()


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def read_xml(data: bytes) -> ET.Element:
    text, _encoding = decode_bytes(data)
    return ET.fromstring(text)


def epub_join(base_dir: str, href: str) -> str:
    href = unquote(href.split("#", 1)[0])
    joined = posixpath.normpath(posixpath.join(base_dir, href))
    return joined.lstrip("/")


def toc_key(href: str) -> str:
    return unquote(href.split("#", 1)[0]).replace("\\", "/")


def toc_fragment(href: str) -> str:
    return unquote(href.split("#", 1)[1]) if "#" in href else ""


def toc_matches_href(item: dict[str, Any], manifest_href: str, full_href: str) -> bool:
    item_href = str(item.get("href", ""))
    return toc_key(item_href) in {toc_key(manifest_href), toc_key(full_href)}


def parse_epub3_nav(text: str) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        parser = LinkHTMLParser()
        parser.feed(text)
        return parser.links

    navs = [node for node in root.iter() if local_name(node.tag) == "nav"]
    selected = navs[:1]
    for nav in navs:
        nav_type = " ".join(
            value
            for key, value in nav.attrib.items()
            if local_name(key) in {"type", "role"} and value
        )
        if "toc" in nav_type.lower():
            selected = [nav]
            break

    links: list[dict[str, Any]] = []
    for nav in selected:
        for node in nav.iter():
            if local_name(node.tag) != "a":
                continue
            href = node.attrib.get("href")
            title = compact_inline("".join(node.itertext()))
            if href and title:
                links.append({"title": title, "href": href, "level": 1})
    return links


def parse_ncx(data: bytes) -> list[dict[str, Any]]:
    root = read_xml(data)
    items: list[dict[str, Any]] = []

    def walk(node: ET.Element, level: int) -> None:
        if local_name(node.tag) == "navPoint":
            title = ""
            href = ""
            for child in node.iter():
                name = local_name(child.tag)
                if name == "text" and child.text and not title:
                    title = compact_inline(child.text)
                if name == "content" and not href:
                    href = child.attrib.get("src", "")
            if title and href:
                items.append({"title": title, "href": href, "level": level})
            next_level = level + 1
        else:
            next_level = level
        for child in list(node):
            if local_name(child.tag) == "navPoint":
                walk(child, next_level)

    for nav_map in root.iter():
        if local_name(nav_map.tag) == "navMap":
            walk(nav_map, 1)
            break
    return items


def epub_raw_path(raw_root: Path, href: str) -> Path:
    clean = posixpath.normpath(unquote(href.split("#", 1)[0])).replace("\\", "/")
    parts = [slugify(Path(part).stem, "part") + Path(part).suffix.lower() for part in clean.split("/") if part and part != ".."]
    return raw_root.joinpath(*parts) if parts else raw_root / "content.html"


def split_epub_markdown_by_toc(
    markdown: str,
    toc_items: list[dict[str, Any]],
    source: dict[str, Any],
    fallback_title: str,
    fallback_level: int,
) -> tuple[list[dict[str, Any]], list[str]]:
    flags: list[str] = []
    lines = markdown.splitlines()
    headings = markdown_heading_markers(markdown)
    markers: list[dict[str, Any]] = []
    search_after = -1

    for item in toc_items:
        title = str(item.get("title", "")).strip()
        if not title:
            continue
        matched_heading = None
        for heading in headings:
            if heading["line"] <= search_after:
                continue
            if titles_match(title, str(heading["title"])):
                matched_heading = heading
                break
        if not matched_heading:
            continue
        markers.append(
            {
                "title": title,
                "line": matched_heading["line"],
                "level": int(item.get("level") or matched_heading["level"] or 1),
                "toc_href": item.get("href", ""),
                "fragment": toc_fragment(str(item.get("href", ""))),
            }
        )
        search_after = int(matched_heading["line"])

    if len(toc_items) > 1 and len(markers) < len(toc_items):
        flags.append("epub_toc_partially_unmatched")

    if not markers:
        return [
            {
                "title": fallback_title,
                "level": fallback_level,
                "source": source,
                "text": markdown,
            }
        ], flags

    if markers[0]["line"] > 0:
        markers.insert(
            0,
            {
                "title": fallback_title,
                "line": 0,
                "level": fallback_level,
                "toc_href": "",
                "fragment": "",
            },
        )

    sections: list[dict[str, Any]] = []
    for index, marker in enumerate(markers):
        start = int(marker["line"])
        end = int(markers[index + 1]["line"]) - 1 if index + 1 < len(markers) else len(lines) - 1
        section_source = dict(source)
        if marker.get("toc_href"):
            section_source["toc_href"] = marker["toc_href"]
        if marker.get("fragment"):
            section_source["fragment"] = marker["fragment"]
        sections.append(
            {
                "title": marker["title"],
                "level": max(1, min(int(marker.get("level", 1)), 6)),
                "source": section_source,
                "text": normalize_markdown("\n".join(lines[start : end + 1])),
            }
        )
    return sections, flags


def extract_epub(path: Path, include_raw: bool) -> Book:
    quality_flags: list[str] = []
    source_hash = file_hash(path)
    book_id = f"{slugify(path.stem, 'book')}-{source_hash}"

    with zipfile.ZipFile(path) as archive:
        container = read_xml(archive.read("META-INF/container.xml"))
        rootfile = ""
        for node in container.iter():
            if local_name(node.tag) == "rootfile":
                rootfile = node.attrib.get("full-path", "")
                break
        if not rootfile:
            raise ValueError("EPUB container.xml does not declare a rootfile")

        opf_dir = posixpath.dirname(rootfile)
        package = read_xml(archive.read(rootfile))
        metadata: dict[str, Any] = {}
        manifest: dict[str, dict[str, str]] = {}
        spine_ids: list[str] = []
        spine_toc_id = ""

        for node in package.iter():
            name = local_name(node.tag)
            if name in {"title", "creator", "language", "identifier", "publisher", "date"} and node.text:
                metadata.setdefault(name, compact_inline(node.text))
            if name == "item" and node.attrib.get("id"):
                manifest[node.attrib["id"]] = {
                    "href": node.attrib.get("href", ""),
                    "media_type": node.attrib.get("media-type", ""),
                    "properties": node.attrib.get("properties", ""),
                }
            if name == "spine":
                spine_toc_id = node.attrib.get("toc", "")
            if name == "itemref" and node.attrib.get("idref"):
                spine_ids.append(node.attrib["idref"])

        toc: list[dict[str, Any]] = []
        nav_item = next(
            (
                item
                for item in manifest.values()
                if "nav" in item.get("properties", "").split()
            ),
            None,
        )
        if nav_item and nav_item.get("href"):
            nav_path = epub_join(opf_dir, nav_item["href"])
            nav_text, _encoding = decode_bytes(archive.read(nav_path))
            toc = parse_epub3_nav(nav_text)

        if not toc:
            ncx_item = manifest.get(spine_toc_id)
            if not ncx_item:
                ncx_item = next(
                    (
                        item
                        for item in manifest.values()
                        if item.get("media_type") == "application/x-dtbncx+xml"
                    ),
                    None,
                )
            if ncx_item and ncx_item.get("href"):
                toc = parse_ncx(archive.read(epub_join(opf_dir, ncx_item["href"])))

        if not toc:
            quality_flags.append("no_epub_toc")

        href_titles: dict[str, dict[str, Any]] = {}
        for item in toc:
            key = toc_key(item.get("href", ""))
            if key and key not in href_titles:
                href_titles[key] = item

        sections: list[Section] = []
        raw_entries: list[dict[str, str]] = []
        raw_root = Path("raw") / "epub_html"

        for spine_index, idref in enumerate(spine_ids, start=1):
            item = manifest.get(idref)
            if not item:
                continue
            media_type = item.get("media_type", "")
            if "html" not in media_type and "xhtml" not in media_type:
                continue
            href = item.get("href", "")
            full_href = epub_join(opf_dir, href)
            text, encoding = decode_bytes(archive.read(full_href))
            markdown = html_to_markdown(text)
            heading = first_heading(markdown)
            toc_item = href_titles.get(toc_key(href)) or href_titles.get(toc_key(full_href))
            fallback_title = (
                str(toc_item.get("title"))
                if toc_item
                else heading[0]
                if heading
                else Path(href).stem
            )
            fallback_level = int(toc_item.get("level", 1)) if toc_item else (heading[1] if heading else 1)
            toc_items_for_spine = [item for item in toc if toc_matches_href(item, href, full_href)]
            section_source = {
                "format": "epub",
                "epub_href": full_href,
                "spine_index": spine_index,
                "encoding": encoding,
            }
            split_sections, split_flags = split_epub_markdown_by_toc(
                markdown,
                toc_items_for_spine,
                section_source,
                fallback_title,
                fallback_level,
            )
            quality_flags.extend(flag for flag in split_flags if flag not in quality_flags)
            for split_section in split_sections:
                ordinal = len(sections) + 1
                title = str(split_section["title"])
                sections.append(
                    Section(
                        id=f"{ordinal:04d}-{slugify(title, 'section')}",
                        title=title,
                        level=max(1, min(int(split_section["level"]), 6)),
                        ordinal=ordinal,
                        source=dict(split_section["source"]),
                        text=str(split_section["text"]),
                    )
                )
            if include_raw:
                raw_entries.append({"href": full_href, "text": text})

    title = choose_title(metadata.get("title"), sections[0].title if sections else None, path.stem)
    if not sections:
        quality_flags.append("empty_text")

    stats = {
        "sections": len(sections),
        "characters": sum(len(section.text) for section in sections),
        "raw_entries": len(raw_entries),
    }
    metadata["raw_entries"] = raw_entries
    metadata["raw_root"] = str(raw_root)
    return Book(
        book_id=book_id,
        title=str(title),
        source_file=str(path.resolve()),
        source_format="epub",
        metadata=metadata,
        toc=toc,
        sections=sections,
        quality_flags=quality_flags,
        stats=stats,
    )


def load_pdf_reader(path: Path) -> Any:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF conversion requires pypdf; install pypdf or skip PDF files") from exc
    return PdfReader(str(path))


def extract_pdf_page_texts(path: Path, reader: Any, quality_flags: list[str]) -> list[str]:
    try:
        import pdfplumber

        with pdfplumber.open(str(path)) as pdf:
            return [page.extract_text() or "" for page in pdf.pages]
    except ImportError:
        quality_flags.append("pdfplumber_unavailable")
    except Exception:
        quality_flags.append("pdfplumber_failed")
    return [page.extract_text() or "" for page in reader.pages]


def extract_pdf_outline(reader: Any) -> list[dict[str, Any]]:
    try:
        outline = reader.outline
    except Exception:
        try:
            outline = reader.outlines
        except Exception:
            return []

    items: list[dict[str, Any]] = []

    def walk(nodes: Any, level: int) -> None:
        for node in nodes:
            if isinstance(node, list):
                walk(node, level + 1)
                continue
            title = getattr(node, "title", None)
            if title is None and hasattr(node, "get"):
                title = node.get("/Title")
            if not title:
                continue
            try:
                page = reader.get_destination_page_number(node) + 1
            except Exception:
                continue
            items.append({"title": compact_inline(str(title)), "page": page, "level": level})

    walk(outline, 1)
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, int, int]] = set()
    for item in sorted(items, key=lambda value: (value["page"], value["level"], value["title"])):
        key = (item["title"], item["page"], item["level"])
        if key not in seen:
            deduped.append(item)
            seen.add(key)
    return deduped


def page_range_text(page_texts: list[str], start: int, end: int, source_name: str) -> str:
    blocks: list[str] = []
    for page_num in range(start, end + 1):
        text = page_texts[page_num - 1].strip() if 0 <= page_num - 1 < len(page_texts) else ""
        if text:
            blocks.append(f"<!-- source: {source_name} page={page_num} -->\n\n{text}")
    return normalize_markdown("\n\n".join(blocks))


def infer_pdf_markers(page_texts: list[str]) -> list[dict[str, Any]]:
    markers: list[dict[str, Any]] = []
    for page_index, text in enumerate(page_texts, start=1):
        for line in text.splitlines()[:24]:
            title = compact_inline(line)
            if 4 <= len(title) <= 120 and CHAPTER_RE.match(title):
                markers.append({"title": title, "page": page_index, "level": 1})
                break
    return markers


def sections_from_page_markers(
    markers: list[dict[str, Any]],
    page_texts: list[str],
    source_name: str,
    source_format: str,
) -> list[Section]:
    if not page_texts:
        return []

    unique_markers: list[dict[str, Any]] = []
    seen_pages: set[int] = set()
    for marker in sorted(markers, key=lambda value: (value["page"], value.get("level", 1))):
        page = int(marker["page"])
        if page < 1 or page > len(page_texts) or page in seen_pages:
            continue
        unique_markers.append(marker)
        seen_pages.add(page)

    if not unique_markers:
        unique_markers = [{"title": "Full text", "page": 1, "level": 1}]
    elif unique_markers[0]["page"] > 1:
        unique_markers.insert(0, {"title": "Front matter", "page": 1, "level": 1})

    sections: list[Section] = []
    for index, marker in enumerate(unique_markers):
        start = int(marker["page"])
        end = (
            int(unique_markers[index + 1]["page"]) - 1
            if index + 1 < len(unique_markers)
            else len(page_texts)
        )
        ordinal = index + 1
        title = str(marker["title"])
        sections.append(
            Section(
                id=f"{ordinal:04d}-{slugify(title, 'section')}",
                title=title,
                level=max(1, min(int(marker.get("level", 1)), 6)),
                ordinal=ordinal,
                source={
                    "format": source_format,
                    "page_start": start,
                    "page_end": end,
                },
                text=page_range_text(page_texts, start, end, source_name),
            )
        )
    return sections


def extract_pdf(path: Path, _include_raw: bool) -> Book:
    quality_flags: list[str] = []
    source_hash = file_hash(path)
    reader = load_pdf_reader(path)
    page_texts = extract_pdf_page_texts(path, reader, quality_flags)
    outline = extract_pdf_outline(reader)

    metadata: dict[str, Any] = {}
    for key, value in dict(reader.metadata or {}).items():
        clean_key = str(key).lstrip("/")
        if value is not None:
            metadata[clean_key] = str(value)

    if outline:
        sections = sections_from_page_markers(outline, page_texts, path.name, "pdf")
    else:
        quality_flags.append("no_pdf_outline")
        markers = infer_pdf_markers(page_texts)
        if markers:
            quality_flags.append("heading_inferred")
        sections = sections_from_page_markers(markers, page_texts, path.name, "pdf")

    nonspace_chars = sum(len(re.sub(r"\s+", "", page)) for page in page_texts)
    if page_texts and nonspace_chars / len(page_texts) < 50:
        quality_flags.append("possible_scanned_pdf")
    if nonspace_chars == 0:
        quality_flags.append("empty_text")

    title = choose_title(metadata.get("Title"), path.stem, sections[0].title if sections else None)
    stats = {
        "pages": len(page_texts),
        "sections": len(sections),
        "characters": sum(len(section.text) for section in sections),
        "outline_items": len(outline),
    }
    return Book(
        book_id=f"{slugify(path.stem, 'book')}-{source_hash}",
        title=str(title),
        source_file=str(path.resolve()),
        source_format="pdf",
        metadata=metadata,
        toc=outline,
        sections=sections,
        quality_flags=quality_flags,
        stats=stats,
    )


def text_markers(markdown: str) -> list[dict[str, Any]]:
    markers: list[dict[str, Any]] = []
    for line_index, line in enumerate(markdown.splitlines()):
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if heading:
            markers.append(
                {
                    "title": heading.group(2).strip(),
                    "line": line_index,
                    "level": len(heading.group(1)),
                }
            )
            continue
        title = compact_inline(line)
        if 4 <= len(title) <= 120 and CHAPTER_RE.match(title):
            markers.append({"title": title, "line": line_index, "level": 1})
    return markers


def sections_from_text(markdown: str, source_format: str) -> tuple[list[Section], list[dict[str, Any]]]:
    lines = markdown.splitlines()
    markers = text_markers(markdown)
    toc = [
        {
            "title": marker["title"],
            "line": marker["line"] + 1,
            "level": marker["level"],
        }
        for marker in markers
    ]
    if not markers:
        text = normalize_markdown(markdown)
        return [
            Section(
                id="0001-full-text",
                title="Full text",
                level=1,
                ordinal=1,
                source={"format": source_format, "line_start": 1, "line_end": len(lines)},
                text=text,
            )
        ], toc

    sections: list[Section] = []
    if markers[0]["line"] > 0:
        markers.insert(0, {"title": "Front matter", "line": 0, "level": 1})
    for index, marker in enumerate(markers):
        start = int(marker["line"])
        end = int(markers[index + 1]["line"]) - 1 if index + 1 < len(markers) else len(lines) - 1
        title = str(marker["title"])
        body = normalize_markdown("\n".join(lines[start : end + 1]))
        ordinal = index + 1
        sections.append(
            Section(
                id=f"{ordinal:04d}-{slugify(title, 'section')}",
                title=title,
                level=max(1, min(int(marker["level"]), 6)),
                ordinal=ordinal,
                source={
                    "format": source_format,
                    "line_start": start + 1,
                    "line_end": end + 1,
                },
                text=body,
            )
        )
    return sections, toc


def extract_textlike(path: Path, include_raw: bool) -> Book:
    data = path.read_bytes()
    text, encoding = decode_bytes(data)
    source_format = path.suffix.lower().lstrip(".")
    metadata: dict[str, Any] = {"encoding": encoding}
    quality_flags: list[str] = []
    if "replace" in encoding:
        quality_flags.append("encoding_repaired")

    if path.suffix.lower() in HTML_EXTENSIONS:
        markdown = html_to_markdown(text)
        metadata["raw_entries"] = [{"href": path.name, "text": text}] if include_raw else []
        metadata["raw_root"] = "raw/html"
    else:
        markdown = normalize_markdown(text)

    sections, toc = sections_from_text(markdown, source_format)
    if not markdown.strip():
        quality_flags.append("empty_text")
    if not toc:
        quality_flags.append("no_explicit_headings")
    heading = first_heading(markdown)
    title = choose_title(heading[0] if heading else None, path.stem)
    stats = {
        "sections": len(sections),
        "characters": sum(len(section.text) for section in sections),
        "lines": len(markdown.splitlines()),
    }
    return Book(
        book_id=f"{slugify(path.stem, 'book')}-{file_hash(path)}",
        title=title,
        source_file=str(path.resolve()),
        source_format=source_format,
        metadata=metadata,
        toc=toc,
        sections=sections,
        quality_flags=quality_flags,
        stats=stats,
    )


def section_markdown(section: Section) -> str:
    body = strip_duplicate_heading(section.text, section.title)
    heading_level = max(1, min(section.level, 6))
    source_comment = json.dumps(section.source, ensure_ascii=False, sort_keys=True)
    parts = [f"{'#' * heading_level} {section.title}", "", f"<!-- source: {source_comment} -->"]
    if body:
        parts.extend(["", body])
    return normalize_markdown("\n".join(parts))


def write_raw_entries(book: Book, book_dir: Path) -> None:
    raw_entries = book.metadata.pop("raw_entries", [])
    raw_root = book.metadata.pop("raw_root", "")
    if not raw_entries or not raw_root:
        return
    raw_dir = book_dir / raw_root
    for index, entry in enumerate(raw_entries, start=1):
        href = entry.get("href") or f"entry-{index}.html"
        if book.source_format == "epub":
            target = epub_raw_path(book_dir / raw_root, href)
        else:
            target = raw_dir / safe_filename(href, f"entry-{index}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(entry.get("text", ""), encoding="utf-8")


def write_book(book: Book, output_dir: Path, overwrite: bool) -> dict[str, Any]:
    book_dir = output_dir / "books" / book.book_id
    if book_dir.exists():
        if not overwrite:
            raise FileExistsError(f"{book_dir} already exists; use --overwrite")
        shutil.rmtree(book_dir)
    chunks_dir = book_dir / "chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)

    write_raw_entries(book, book_dir)

    chunk_summaries: list[dict[str, Any]] = []
    for section in book.sections:
        chunk_name = f"{section.ordinal:04d}-{slugify(section.title, 'section')}.md"
        chunk_path = chunks_dir / chunk_name
        chunk_path.write_text(
            front_matter(
                {
                    "book_id": book.book_id,
                    "section_id": section.id,
                    "title": section.title,
                    "source": section.source,
                }
            )
            + section_markdown(section),
            encoding="utf-8",
        )
        chunk_summaries.append(
            {
                "id": section.id,
                "title": section.title,
                "level": section.level,
                "ordinal": section.ordinal,
                "source": section.source,
                "chunk_file": str(chunk_path.relative_to(book_dir)),
                "characters": len(section.text),
            }
        )

    book_markdown = front_matter(
        {
            "book_id": book.book_id,
            "title": book.title,
            "source_file": book.source_file,
            "source_format": book.source_format,
            "quality_flags": book.quality_flags,
        }
    )
    book_markdown += f"# {book.title}\n\n"
    book_markdown += "\n\n".join(section_markdown(section) for section in book.sections)
    (book_dir / "book.md").write_text(normalize_markdown(book_markdown), encoding="utf-8")

    toc_data = {
        "book_id": book.book_id,
        "title": book.title,
        "source_file": book.source_file,
        "source_format": book.source_format,
        "metadata": book.metadata,
        "toc": book.toc,
        "sections": chunk_summaries,
        "quality_flags": book.quality_flags,
        "stats": book.stats,
    }
    (book_dir / "toc.json").write_text(
        json.dumps(toc_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {
        "book_id": book.book_id,
        "title": book.title,
        "source_file": book.source_file,
        "source_format": book.source_format,
        "book_dir": str(book_dir.resolve()),
        "sections": len(book.sections),
        "quality_flags": book.quality_flags,
        "stats": book.stats,
    }


def discover_inputs(inputs: list[str], formats: set[str]) -> list[Path]:
    files: list[Path] = []
    for raw_input in inputs:
        path = Path(raw_input)
        if path.is_dir():
            for child in path.rglob("*"):
                if child.is_file() and child.suffix.lower().lstrip(".") in formats:
                    files.append(child)
        elif path.is_file() and path.suffix.lower().lstrip(".") in formats:
            files.append(path)
    return sorted(dict.fromkeys(path.resolve() for path in files))


def convert_one(path: Path, include_raw: bool) -> Book:
    suffix = path.suffix.lower()
    if suffix == ".epub":
        return extract_epub(path, include_raw)
    if suffix == ".pdf":
        return extract_pdf(path, include_raw)
    if suffix in TEXT_EXTENSIONS or suffix in HTML_EXTENSIONS:
        return extract_textlike(path, include_raw)
    raise ValueError(f"Unsupported extension: {suffix}")


def ensure_unique_book_id(book: Book, used_ids: set[str]) -> None:
    if book.book_id not in used_ids:
        used_ids.add(book.book_id)
        return

    original_book_id = book.book_id
    suffix = source_path_hash(Path(book.source_file))
    candidate = f"{original_book_id}-{suffix}"
    counter = 2
    while candidate in used_ids:
        candidate = f"{original_book_id}-{suffix}-{counter}"
        counter += 1

    book.book_id = candidate
    used_ids.add(candidate)
    book.metadata["original_book_id"] = original_book_id
    if "book_id_disambiguated" not in book.quality_flags:
        book.quality_flags.append("book_id_disambiguated")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert EPUB, PDF, TXT, Markdown, and HTML into structured Markdown with provenance metadata."
    )
    parser.add_argument("inputs", nargs="+", help="Input files or directories.")
    parser.add_argument(
        "-o",
        "--output",
        default="converted-documents",
        help="Output directory. Default: converted-documents",
    )
    parser.add_argument(
        "--formats",
        default="epub,pdf,txt,md,markdown,html,htm",
        help="Comma-separated extensions to include. Default: epub,pdf,txt,md,markdown,html,htm",
    )
    parser.add_argument("--max-files", type=int, default=0, help="Limit files for smoke tests.")
    parser.add_argument("--no-raw", action="store_true", help="Do not store raw EPUB/HTML text extracts.")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing generated book directories.")
    parser.add_argument("--quiet", action="store_true", help="Only print the final manifest path.")
    parser.add_argument("--tracebacks", action="store_true", help="Include tracebacks in manifest errors.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    formats = {item.strip().lower().lstrip(".") for item in args.formats.split(",") if item.strip()}
    unsupported = formats - {ext.lstrip(".") for ext in SUPPORTED_EXTENSIONS}
    if unsupported:
        raise SystemExit(f"Unsupported --formats values: {', '.join(sorted(unsupported))}")

    output_dir = Path(args.output).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    inputs = discover_inputs(args.inputs, formats)
    if args.max_files:
        inputs = inputs[: args.max_files]

    manifest: dict[str, Any] = {
        "generated_at": now_utc(),
        "converter_version": VERSION,
        "inputs": [str(path) for path in inputs],
        "output_dir": str(output_dir),
        "books": [],
        "errors": [],
    }

    used_book_ids: set[str] = set()
    for path in inputs:
        if not args.quiet:
            print(f"Converting {path}")
        try:
            book = convert_one(path, include_raw=not args.no_raw)
            ensure_unique_book_id(book, used_book_ids)
            summary = write_book(book, output_dir, overwrite=args.overwrite)
            manifest["books"].append(summary)
        except Exception as exc:
            error: dict[str, Any] = {"source_file": str(path), "error": str(exc)}
            if args.tracebacks:
                error["traceback"] = traceback.format_exc()
            manifest["errors"].append(error)
            if not args.quiet:
                print(f"  ERROR: {exc}", file=sys.stderr)

    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(str(manifest_path))
    return 1 if manifest["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
