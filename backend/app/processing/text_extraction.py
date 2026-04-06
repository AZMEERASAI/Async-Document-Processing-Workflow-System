"""
Extract human-readable text from uploaded files.

PDFs use PyMuPDF (fitz) only — never decode raw bytes as UTF-8.
Plain-text formats use UTF-8 text reads (not used for PDF).
"""

from __future__ import annotations

import re
from pathlib import Path

import fitz

# -----------------------------------------------------------------------------
# File type routing
# -----------------------------------------------------------------------------

_PDF_SUFFIXES = {".pdf"}
_TEXT_SUFFIXES = {
    ".txt",
    ".md",
    ".csv",
    ".log",
    ".json",
    ".xml",
    ".html",
    ".htm",
    ".rst",
}

_STOPWORDS = frozenset(
    """
    the and for that this with from have has were was are not but what when your can
    each which their will about into than then them these been other also more some
    very just over such only same both through during before after above below between
    under again further once here there when where why how all any both each few more
    most other some such than that these those upon while whilst shall should could
    would might must need using used use using our out its his her they them our you
    your my me we he she it is am are was were be being been do does did doing done
    get got getting go going went gone make made making take took taking come came
    coming see saw seeing know knew knowing think thought thinking look looked looking
    want wanted wanting give gave given find found finding work worked working call
    called help helped try tried trying let lets say said saying put puts endobj
    stream xref trailer startxref flatedecode length root type catalog pages kids count
    """.split()
)


def _is_pdf(path: Path, content_type: str | None) -> bool:
    if content_type and "pdf" in content_type.lower():
        return True
    return path.suffix.lower() in _PDF_SUFFIXES


def _is_plain_text(path: Path, content_type: str | None) -> bool:
    if content_type and content_type.lower().startswith("text/"):
        return True
    return path.suffix.lower() in _TEXT_SUFFIXES


def extract_pdf_text(path: Path, *, max_pages: int | None = None) -> str:
    """Extract text from a PDF using PyMuPDF only (no raw byte decoding)."""
    chunks: list[str] = []
    doc = fitz.open(path)
    try:
        for i, page in enumerate(doc):
            if max_pages is not None and i >= max_pages:
                break
            chunks.append(page.get_text("text"))
    finally:
        doc.close()
    return "\n".join(chunks)


def extract_plain_text_file(path: Path, *, max_chars: int = 200_000) -> str:
    """Read UTF-8 text files (not PDFs)."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:max_chars]
    except OSError:
        return ""


def extract_readable_text(
    storage_path: str,
    *,
    content_type: str | None,
    original_filename: str,
) -> tuple[str, str]:
    """
    Return (clean_text, source_note).

    source_note: 'pdf', 'text', or 'unsupported' for observability in metadata.
    """
    path = Path(storage_path)
    if not path.is_file():
        return "", "missing"

    if _is_pdf(path, content_type):
        try:
            raw = extract_pdf_text(path)
        except Exception:
            return "", "pdf"
        clean = normalize_text(raw)
        return clean, "pdf"

    if _is_plain_text(path, content_type):
        raw = extract_plain_text_file(path)
        clean = normalize_text(raw)
        return clean, "text"

    # Unknown / binary: do not decode bytes into "text" (avoids %PDF garbage in summaries).
    return "", "unsupported"


def normalize_text(text: str) -> str:
    """Collapse whitespace and strip control chars except newlines/tabs."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def title_from_text_or_filename(clean_text: str, original_filename: str) -> str:
    """Prefer first meaningful line; fallback to filename stem."""
    for line in clean_text.splitlines():
        line = line.strip()
        if len(line) >= 3 and not line.startswith("%"):
            # Skip lines that still look like PDF artifacts
            if re.match(r"^[\d\s/\\.]+$", line):
                continue
            return line[:200]
    stem = Path(original_filename).stem.replace("_", " ").replace("-", " ").strip()
    return stem[:200] if stem else original_filename[:200]


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def summary_from_text(clean_text: str, *, max_sentences: int = 3, max_chars: int = 500) -> str:
    """
    Build a short summary from the first few meaningful sentences.
    Falls back to a trimmed paragraph if sentence splitting yields little.
    """
    if not clean_text:
        return ""

    normalized = normalize_text(clean_text.replace("\n", " "))
    parts = [p.strip() for p in _SENTENCE_SPLIT.split(normalized) if p.strip()]
    meaningful = [s for s in parts if len(s.split()) >= 4 and not s.startswith("%")]

    chosen: list[str] = []
    for s in meaningful[:max_sentences]:
        chosen.append(s)
    body = " ".join(chosen).strip()

    if len(body) < 40 and normalized:
        # Fallback: beginning of document (no sentence boundaries detected)
        body = normalized[: max_chars + 80]
        body = re.sub(r"\s+", " ", body).strip()

    if len(body) > max_chars:
        body = body[: max_chars - 1].rsplit(" ", 1)[0] + "…"
    return body


_WORD_TOKEN = re.compile(r"\b[A-Za-z][A-Za-z0-9+#.-]{2,}\b")


def keywords_from_text(clean_text: str, limit: int = 12) -> list[str]:
    """Frequency-based keywords; display form follows first occurrence in the text."""
    if not clean_text:
        return []

    freq: dict[str, int] = {}
    first_display: dict[str, str] = {}

    for m in _WORD_TOKEN.finditer(clean_text):
        raw = m.group(0)
        lw = raw.lower()
        if lw in _STOPWORDS or len(lw) < 3:
            continue
        freq[lw] = freq.get(lw, 0) + 1
        first_display.setdefault(lw, raw)

    ranked = sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))
    out: list[str] = []
    for lw, _ in ranked[:limit]:
        out.append(first_display.get(lw, lw.title()))
    return out


def infer_category(clean_text: str) -> str:
    t = clean_text.lower()
    if any(k in t for k in ("invoice", "total due", "payment terms", "net 30", "amount due")):
        return "finance"
    if any(
        k in t
        for k in (
            "resume",
            "curriculum vitae",
            "education",
            "experience",
            "skills",
            "b.tech",
            "btech",
            "university",
        )
    ):
        return "resume"
    if any(k in t for k in ("employment", "cover letter", "references")):
        return "hr"
    return "general"
