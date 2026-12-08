"""Zero-heavy-dep EPUB / PDF / TXT chapter extractor for book channels (Một Ý Đổi Đời).

Extracts ordered chapters with sentence-safe TTS chunk budgets (Pandrator-inspired)
using Python stdlib for EPUB/TXT/MD and pdftotext/pypdf/FlateDecode fallback for PDF.
"""

from __future__ import annotations

import argparse
import html
import json
import posixpath
import re
import shutil
import subprocess
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
import zlib
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from movie_life.render import _chunk_tts_sentences

MAX_EPUB_MEMBER_BYTES = 10 * 1024 * 1024
MAX_EPUB_TOTAL_BYTES = 100 * 1024 * 1024
_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_CHAPTER_HEADING_RE = re.compile(
    r"^(?:#{1,3}\s+|(?:chương|chuong|phần|phan|hồi|hoi|chapter|part|book)\s+[0-9ivxlcdm]+[\s.:—–-]*.*)$",
    re.IGNORECASE,
)


def _slugify(text: str, max_len: int = 36) -> str:
    ascii_s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    s = _SLUG_RE.sub("_", ascii_s).strip("_")
    return (s[:max_len] or "chapter").strip("_")


def _safe_xml_fromstring(data: bytes) -> ET.Element:
    head = data[:4096].upper()
    if b"<!ENTITY" in head:
        raise ValueError("Refusing XML with DTD <!ENTITY declarations")
    return ET.fromstring(data)


class _XHTMLTextExtractor(HTMLParser):
    _BLOCK_TAGS = frozenset({"p", "div", "li", "blockquote", "section", "article", "br", "tr", "h1", "h2", "h3", "h4"})
    _HEADING_TAGS = frozenset({"h1", "h2", "h3", "title"})
    _SKIP_TAGS = frozenset({"script", "style", "head", "svg", "nav"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_heading: str | None = None
        self.headings: list[str] = []
        self._cur: list[str] = []
        self.blocks: list[str] = []

    def _flush(self) -> None:
        if not self._cur:
            return
        txt = re.sub(r"\s+", " ", "".join(self._cur)).strip()
        self._cur.clear()
        if txt:
            self.blocks.append(unicodedata.normalize("NFC", txt))
            if self._in_heading and txt not in self.headings:
                self.headings.append(unicodedata.normalize("NFC", txt))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower().split(":")[-1]
        if t in self._SKIP_TAGS and t != "head":
            self._skip_depth += 1
            return
        if t in ("script", "style"):
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t in self._BLOCK_TAGS:
            self._flush()
        if t in self._HEADING_TAGS:
            self._in_heading = t

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower().split(":")[-1]
        if t in ("script", "style", "svg", "nav") and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if t in self._BLOCK_TAGS or t in self._HEADING_TAGS:
            self._flush()
        if t == self._in_heading:
            self._in_heading = None

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._cur.append(data)

    def close(self) -> None:
        self._flush()
        super().close()


def _extract_epub_raw_chapters(epub_path: Path) -> tuple[dict[str, str], list[tuple[str, str]]]:
    meta: dict[str, str] = {"title": epub_path.stem, "author": "", "language": "vi"}
    chapters: list[tuple[str, str]] = []
    with zipfile.ZipFile(epub_path, "r") as zf:
        total_uncompressed = sum(i.file_size for i in zf.infolist())
        if total_uncompressed > MAX_EPUB_TOTAL_BYTES:
            raise ValueError(f"EPUB uncompressed size {total_uncompressed} exceeds {MAX_EPUB_TOTAL_BYTES} limit")
        names = set(zf.namelist())
        if "META-INF/container.xml" not in names:
            raise ValueError("Invalid EPUB: missing META-INF/container.xml")
        c_root = _safe_xml_fromstring(zf.read("META-INF/container.xml"))
        opf_rel = ""
        for el in c_root.iter():
            if el.tag.endswith("rootfile") and el.attrib.get("full-path"):
                opf_rel = el.attrib["full-path"]
                break
        if not opf_rel or opf_rel not in names:
            raise ValueError(f"Invalid EPUB: OPF package '{opf_rel}' not found")

        opf_dir = posixpath.dirname(opf_rel)
        opf_root = _safe_xml_fromstring(zf.read(opf_rel))

        manifest: dict[str, tuple[str, str]] = {}
        spine_ids: list[str] = []
        toc_id = ""
        nav_href = ""

        for el in opf_root.iter():
            tag = el.tag.split("}")[-1].lower()
            txt = (el.text or "").strip()
            if tag == "title" and txt and meta["title"] == epub_path.stem:
                meta["title"] = unicodedata.normalize("NFC", txt)
            elif tag == "creator" and txt and not meta["author"]:
                meta["author"] = unicodedata.normalize("NFC", txt)
            elif tag == "language" and txt:
                meta["language"] = txt
            elif tag == "item":
                iid = el.attrib.get("id", "")
                href = unquote(el.attrib.get("href", "")).split("#", 1)[0]
                mtype = el.attrib.get("media-type", "")
                props = el.attrib.get("properties", "")
                if iid and href:
                    full_href = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
                    manifest[iid] = (full_href, mtype)
                    if "nav" in props.split():
                        nav_href = full_href
            elif tag == "spine":
                toc_id = el.attrib.get("toc", "")
            elif tag == "itemref":
                idref = el.attrib.get("idref", "")
                if idref and el.attrib.get("linear", "yes") != "no":
                    spine_ids.append(idref)

        toc_labels: dict[str, str] = {}
        if toc_id and toc_id in manifest:
            ncx_path = manifest[toc_id][0]
            if ncx_path in names and zf.getinfo(ncx_path).file_size <= MAX_EPUB_MEMBER_BYTES:
                try:
                    ncx_root = _safe_xml_fromstring(zf.read(ncx_path))
                    ncx_dir = posixpath.dirname(ncx_path)
                    for np in ncx_root.iter():
                        if np.tag.split("}")[-1] == "navPoint":
                            lbl = ""
                            src = ""
                            for sub in np:
                                st = sub.tag.split("}")[-1]
                                if st == "navLabel":
                                    for t_el in sub.iter():
                                        if t_el.tag.split("}")[-1] == "text" and t_el.text:
                                            lbl = unicodedata.normalize("NFC", t_el.text.strip())
                                            break
                                elif st == "content" and sub.attrib.get("src"):
                                    raw_s = unquote(sub.attrib["src"]).split("#", 1)[0]
                                    src = posixpath.normpath(posixpath.join(ncx_dir, raw_s)) if ncx_dir else posixpath.normpath(raw_s)
                            if src and lbl and src not in toc_labels:
                                toc_labels[src] = lbl
                except Exception:
                    pass

        for idref in spine_ids:
            if idref not in manifest:
                continue
            member, mtype = manifest[idref]
            if member == nav_href or member not in names:
                continue
            if "html" not in mtype.lower() and not member.lower().endswith((".xhtml", ".html", ".htm", ".xml")):
                continue
            info = zf.getinfo(member)
            if info.file_size > MAX_EPUB_MEMBER_BYTES:
                raise ValueError(f"EPUB chapter '{member}' exceeds {MAX_EPUB_MEMBER_BYTES} byte limit")
            raw_html = zf.read(member).decode("utf-8", errors="replace")
            parser = _XHTMLTextExtractor()
            parser.feed(raw_html)
            parser.close()
            body = "\n\n".join(parser.blocks).strip()
            if not body:
                continue
            title = toc_labels.get(member) or (parser.headings[0] if parser.headings else Path(member).stem)
            chapters.append((title, body))

    return meta, chapters


def _extract_pdf_text(pdf_path: Path) -> str:
    for mod_name in ("fitz", "pypdf"):
        try:
            mod = __import__(mod_name)
            if mod_name == "fitz":
                doc = mod.open(str(pdf_path))
                return "\n\n".join(page.get_text("text") for page in doc)
            reader = mod.PdfReader(str(pdf_path))
            return "\n\n".join((p.extract_text() or "") for p in reader.pages)
        except Exception:
            pass

    if shutil.which("pdftotext"):
        proc = subprocess.run(
            ["pdftotext", "-enc", "UTF-8", str(pdf_path), "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout

    raw = pdf_path.read_bytes()
    pieces: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, flags=re.DOTALL):
        buf = m.group(1)
        try:
            buf = zlib.decompress(buf)
        except Exception:
            pass
        if b"Tj" in buf or b"TJ" in buf:
            for lit in re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", buf):
                pieces.append(lit.decode("latin-1", errors="ignore"))
            for arr in re.findall(rb"\[(.*?)\]\s*TJ", buf, flags=re.DOTALL):
                segs = [s.decode("latin-1", errors="ignore") for s in re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", arr)]
                if segs:
                    pieces.append("".join(segs))
    joined = "\n".join(p.strip() for p in pieces if p.strip())
    if not joined:
        raise RuntimeError(
            f"Cannot extract text from PDF {pdf_path.name} (install poppler-utils pdftotext or pypdf, or provide .epub/.txt)"
        )
    return joined


def _split_plain_text_chapters(raw_text: str, default_title: str) -> list[tuple[str, str]]:
    clean = unicodedata.normalize("NFC", html.unescape(raw_text)).replace("\r\n", "\n")
    chapters: list[tuple[str, list[str]]] = []
    cur_title = default_title
    cur_lines: list[str] = []
    for ln in clean.splitlines():
        s = ln.strip()
        if s and len(s) <= 100 and _CHAPTER_HEADING_RE.match(s):
            if "\n".join(cur_lines).strip():
                chapters.append((cur_title, cur_lines))
            cur_title = re.sub(r"^#{1,3}\s+", "", s).strip()
            cur_lines = []
        else:
            cur_lines.append(ln)
    if "\n".join(cur_lines).strip():
        chapters.append((cur_title, cur_lines))
    return [(t, re.sub(r"\n{3,}", "\n\n", "\n".join(lns)).strip()) for t, lns in chapters if "\n".join(lns).strip()]


def extract_book_chapters(
    book_path: Path,
    out_dir: Path | None = None,
    max_chunk_chars: int = 350,
    min_chapter_chars: int = 120,
) -> dict[str, Any]:
    """Extract ordered chapters + 350-char sentence-packed TTS chunk counts from EPUB/PDF/TXT/MD."""
    if not book_path.is_file():
        raise FileNotFoundError(f"Book file not found: {book_path}")
    ext = book_path.suffix.lower()
    if ext == ".epub":
        meta, raw_chapters = _extract_epub_raw_chapters(book_path)
    elif ext == ".pdf":
        meta = {"title": book_path.stem, "author": "", "language": "vi"}
        raw_chapters = _split_plain_text_chapters(_extract_pdf_text(book_path), book_path.stem)
    elif ext in (".txt", ".md"):
        meta = {"title": book_path.stem, "author": "", "language": "vi"}
        raw_chapters = _split_plain_text_chapters(book_path.read_text(encoding="utf-8", errors="replace"), book_path.stem)
    else:
        raise ValueError(f"Unsupported book format {ext!r} (expected .epub, .pdf, .txt, or .md)")

    substantial = [(t, b) for t, b in raw_chapters if len(b) >= min_chapter_chars]
    selected = substantial if substantial else raw_chapters
    if not selected:
        raise ValueError(f"No readable chapters found in {book_path.name}")

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)

    out_chapters: list[dict[str, Any]] = []
    for idx, (title, body) in enumerate(selected, start=1):
        words = len(body.split())
        tts_chunks = _chunk_tts_sentences(body, max_chars=max_chunk_chars)
        slug = _slugify(title)
        ch_file: str | None = None
        if out_dir is not None:
            fp = out_dir / f"ch_{idx:02d}_{slug}.txt"
            fp.write_text(f"# {title}\n\n{body}\n", encoding="utf-8")
            ch_file = str(fp)
        out_chapters.append(
            {
                "index": idx,
                "title": title,
                "slug": slug,
                "chars": len(body),
                "words": words,
                "estimated_tts_min": round(words / 145.0, 2),
                "tts_chunk_budget_chars": max_chunk_chars,
                "tts_chunks_count": len(tts_chunks),
                "preview": body[:240],
                "file": ch_file,
                "text": body if out_dir is None else None,
            }
        )

    result: dict[str, Any] = {
        "ok": True,
        "source_file": str(book_path),
        "format": ext.lstrip("."),
        "title": meta["title"],
        "author": meta["author"],
        "language": meta["language"],
        "chapter_count": len(out_chapters),
        "total_words": sum(c["words"] for c in out_chapters),
        "chapters": out_chapters,
    }
    if out_dir is not None:
        idx_path = out_dir / "chapters_index.json"
        idx_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result["index_json"] = str(idx_path)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract book chapters (EPUB/PDF/TXT/MD) for Một Ý Đổi Đời")
    parser.add_argument("book", type=Path, help="Path to .epub, .pdf, .txt, or .md file")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory for chapter .txt files and chapters_index.json")
    parser.add_argument("--max-chunk-chars", type=int, default=350)
    parser.add_argument("--min-chapter-chars", type=int, default=120)
    args = parser.parse_args()
    res = extract_book_chapters(
        args.book,
        out_dir=args.out_dir,
        max_chunk_chars=args.max_chunk_chars,
        min_chapter_chars=args.min_chapter_chars,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
