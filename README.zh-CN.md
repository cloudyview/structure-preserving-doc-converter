# 保留结构与来源的文档转换器

将 EPUB、PDF、TXT、Markdown、HTML 文档集合转换成 Markdown 优先的语料库，
同时保留目录结构、来源位置和抽取质量元数据。

主 README 以英文为主：[README.md](README.md)。

## 适合什么场景

当你想把一批书籍、资料、研究文本交给后续脚本、搜索系统或 LLM 工作流处理时，
直接处理 PDF/EPUB 往往不方便；但如果只转成纯 TXT，又会丢失章节、页码、来源文件
等重要信息。

这个工具的目标是：

- 抽取可操作文本；
- 尽量保留章、节、目录结构；
- 保留 PDF 页码、EPUB href/anchor、源文件路径；
- 标记低置信度抽取，例如扫描 PDF、缺失目录、推断标题；
- 输出适合后续自动化处理的 Markdown + JSON。

## 输出结构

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

核心文件：

- `manifest.json`：整次转换的总清单、错误和质量标记。
- `book.md`：每本书一个完整 Markdown 文件。
- `toc.json`：目录、章节、来源位置、统计信息。
- `chunks/*.md`：每章或每节一个 Markdown 文件，方便后续处理。
- `raw/`：可选的 EPUB/HTML 原始文本抽取。

## 快速开始

```bash
python skills/structure-preserving-doc-converter/scripts/convert_documents.py \
  ./source-documents \
  --output ./converted-documents \
  --overwrite
```

先测试前两个文件：

```bash
python skills/structure-preserving-doc-converter/scripts/convert_documents.py \
  ./source-documents \
  --output ./converted-smoke \
  --max-files 2 \
  --overwrite
```

只处理 EPUB 和 PDF：

```bash
python skills/structure-preserving-doc-converter/scripts/convert_documents.py \
  ./source-documents \
  --formats epub,pdf \
  --output ./converted-documents
```

## 依赖

EPUB、TXT、Markdown、HTML 主要依赖 Python 标准库。

PDF 推荐安装：

```bash
python -m pip install pypdf pdfplumber
```

- `pypdf`：读取 PDF 元数据、书签/目录、备用文本抽取。
- `pdfplumber`：按页抽取 PDF 文本。

## 质量标记

常见质量标记：

- `possible_scanned_pdf`：疑似扫描 PDF，需要 OCR。
- `no_pdf_outline`：PDF 没有书签/目录。
- `heading_inferred`：章节是从正文标题样式推断出来的。
- `no_epub_toc`：EPUB 没有可用目录。
- `epub_toc_partially_unmatched`：部分 EPUB 目录条目没有匹配到正文标题。
- `book_id_disambiguated`：另一个源文件生成了相同的初始 `book_id`，已追加源路径哈希以避免覆盖输出。
- `encoding_repaired`：严格解码失败，转换器使用容错解码尽量恢复文本。
- `empty_text`：没有抽取到有效文本。

## 格式建议

- Markdown 作为主文本格式，方便阅读、搜索、diff 和分块。
- JSON 保存结构和来源信息，因为页码、href、anchor、质量标记不适合只塞进 Markdown。
- 原始文件不会被修改。

## 当前限制

- 扫描 PDF 需要先 OCR。
- PDF 不追求复刻视觉版面，重点是文字、页码和结构。
- EPUB 内部锚点拆分依赖目录标题与正文标题匹配，复杂文件需要复查。

## 许可证

MIT
