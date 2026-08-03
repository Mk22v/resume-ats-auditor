"""
Layer 1: parsing + parseability diagnostics.

Mirrors what a real ATS parser does first -- extract structured, readable
text and flag anything that would confuse a real-world parser (multi-column
layouts, tables, missing standard section headings, scanned images with no
extractable text).

Every public function returns a ParseResult. Nothing raises. If a resume is
unreadable, we say exactly why instead of crashing.
"""

from dataclasses import dataclass, field
from typing import List
import io
import re


@dataclass
class ParseIssue:
    severity: str  # "error" | "warning" | "info"
    message: str


@dataclass
class ParseResult:
    ok: bool
    raw_text: str = ""
    file_type: str = ""
    issues: List[ParseIssue] = field(default_factory=list)
    detected_sections: List[str] = field(default_factory=list)
    multi_column_suspected: bool = False
    table_suspected: bool = False
    parseability_score: int = 0  # 0-100


STANDARD_SECTIONS = [
    "experience", "work experience", "professional experience", "employment history",
    "education", "skills", "technical skills", "projects", "certifications",
    "summary", "objective", "profile",
]


def _score_and_finalize(result: ParseResult) -> ParseResult:
    score = 100
    for issue in result.issues:
        if issue.severity == "error":
            score -= 25
        elif issue.severity == "warning":
            score -= 10
        elif issue.severity == "info":
            score -= 2
    result.parseability_score = max(0, min(100, score))
    return result


def _detect_sections(text: str) -> List[str]:
    found = []
    lower = text.lower()
    for section in STANDARD_SECTIONS:
        if re.search(rf"\b{re.escape(section)}\b", lower):
            found.append(section)
    return found


def parse_pdf(file_bytes: bytes) -> ParseResult:
    result = ParseResult(ok=False, file_type="pdf")
    try:
        import pdfplumber
    except ImportError:
        result.issues.append(ParseIssue("error", "PDF support isn't installed on the server (pdfplumber missing)."))
        return _score_and_finalize(result)

    try:
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            if len(pdf.pages) == 0:
                result.issues.append(ParseIssue("error", "The PDF has no pages."))
                return _score_and_finalize(result)

            if len(pdf.pages) > 3:
                result.issues.append(ParseIssue(
                    "warning",
                    f"Resume is {len(pdf.pages)} pages. Most ATS-friendly resumes are 1-2 pages; "
                    "very long resumes can get truncated by some parsers."
                ))

            all_text = []
            column_flags = 0
            table_flags = 0

            for page in pdf.pages:
                text = page.extract_text() or ""
                all_text.append(text)

                try:
                    words = page.extract_words()
                    # Require a meaningful amount of content before trusting this
                    # heuristic -- a handful of words on a sparse page (e.g. a
                    # short test file) produces false positives with a simple
                    # median split, so we look for an actual empty vertical gap
                    # in a histogram of word positions instead.
                    if words and len(words) >= 30 and page.width:
                        bin_count = 40
                        bin_width = page.width / bin_count
                        occupied = [False] * bin_count
                        for w in words:
                            idx = min(int(w["x0"] / bin_width), bin_count - 1)
                            occupied[idx] = True

                        first_occupied = next((i for i, v in enumerate(occupied) if v), None)
                        last_occupied = next((i for i in range(bin_count - 1, -1, -1) if occupied[i]), None)

                        if first_occupied is not None and last_occupied is not None:
                            # longest run of empty bins strictly between first and last occupied bin
                            longest_gap = 0
                            current_gap = 0
                            for i in range(first_occupied, last_occupied + 1):
                                if not occupied[i]:
                                    current_gap += 1
                                    longest_gap = max(longest_gap, current_gap)
                                else:
                                    current_gap = 0

                            gap_fraction = longest_gap / bin_count
                            if gap_fraction >= 0.12:
                                column_flags += 1
                except Exception:
                    pass  # layout heuristic is best-effort, never fatal

                try:
                    tables = page.find_tables()
                    if tables:
                        table_flags += 1
                except Exception:
                    pass

            result.raw_text = "\n".join(all_text).strip()

            if not result.raw_text:
                result.issues.append(ParseIssue(
                    "error",
                    "No extractable text found. This PDF is likely a scanned image "
                    "rather than a text-based document -- real ATS software will read it as blank."
                ))
                return _score_and_finalize(result)

            if len(result.raw_text) < 200:
                result.issues.append(ParseIssue(
                    "warning",
                    "Very little text was extracted. The PDF may use images, embedded "
                    "fonts, or graphics that block text extraction."
                ))

            if column_flags > 0:
                result.multi_column_suspected = True
                result.issues.append(ParseIssue(
                    "warning",
                    "Multi-column layout detected. Many ATS parsers read columns left-to-right "
                    "across the whole line, scrambling word order. A single-column layout is safer."
                ))

            if table_flags > 0:
                result.table_suspected = True
                result.issues.append(ParseIssue(
                    "warning",
                    "Table structure detected. Tables are often misread or dropped entirely by ATS parsers."
                ))

            result.detected_sections = _detect_sections(result.raw_text)
            missing_core = [s for s in ["experience", "education", "skills"] if not any(s in d for d in result.detected_sections)]
            if missing_core:
                result.issues.append(ParseIssue(
                    "warning",
                    f"Couldn't find a clearly labeled section for: {', '.join(missing_core)}. "
                    "Use standard headings like 'Experience', 'Education', 'Skills' so parsers can find them."
                ))

            result.ok = True
            return _score_and_finalize(result)

    except Exception as e:  # noqa: BLE001 - final safety net
        result.issues.append(ParseIssue(
            "error",
            f"Couldn't read this PDF ({e.__class__.__name__}). It may be corrupted, password-protected, "
            "or in an unsupported format. Try re-saving/exporting it and uploading again."
        ))
        return _score_and_finalize(result)


def parse_docx(file_bytes: bytes) -> ParseResult:
    result = ParseResult(ok=False, file_type="docx")
    try:
        import docx
    except ImportError:
        result.issues.append(ParseIssue("error", "DOCX support isn't installed on the server (python-docx missing)."))
        return _score_and_finalize(result)

    try:
        document = docx.Document(io.BytesIO(file_bytes))

        paragraphs = [p.text for p in document.paragraphs if p.text.strip()]
        table_text = []
        table_count = 0
        for table in document.tables:
            table_count += 1
            for row in table.rows:
                for cell in row.cells:
                    if cell.text.strip():
                        table_text.append(cell.text.strip())

        result.raw_text = "\n".join(paragraphs + table_text).strip()

        if not result.raw_text:
            result.issues.append(ParseIssue(
                "error",
                "No extractable text found in this DOCX file. It may be empty, or built entirely "
                "from images/text boxes that Word's own text layer doesn't capture."
            ))
            return _score_and_finalize(result)

        if table_count > 0:
            result.table_suspected = True
            result.issues.append(ParseIssue(
                "warning",
                f"Found {table_count} table(s) in this document. Tables can be misread or reordered "
                "by ATS parsers -- prefer plain paragraphs and bullet lists."
            ))

        if len(result.raw_text) < 200:
            result.issues.append(ParseIssue(
                "warning",
                "Very little text was extracted from the document body. If your resume uses text boxes, "
                "headers/footers, or embedded graphics for content, that text is often invisible to ATS parsers."
            ))

        result.detected_sections = _detect_sections(result.raw_text)
        missing_core = [s for s in ["experience", "education", "skills"] if not any(s in d for d in result.detected_sections)]
        if missing_core:
            result.issues.append(ParseIssue(
                "warning",
                f"Couldn't find a clearly labeled section for: {', '.join(missing_core)}. "
                "Use standard headings like 'Experience', 'Education', 'Skills' so parsers can find them."
            ))

        result.ok = True
        return _score_and_finalize(result)

    except Exception as e:  # noqa: BLE001
        result.issues.append(ParseIssue(
            "error",
            f"Couldn't read this DOCX file ({e.__class__.__name__}). It may be corrupted or not a valid "
            "Word document. Try re-saving it from Word/Google Docs and uploading again."
        ))
        return _score_and_finalize(result)


def parse_resume(file_bytes: bytes, filename: str) -> ParseResult:
    """
    Single entry point. Detects type from filename extension and routes.
    Always returns a ParseResult -- never raises.
    """
    if not file_bytes:
        return ParseResult(ok=False, issues=[ParseIssue("error", "The uploaded file appears to be empty.")])

    ext = filename.lower().strip().rsplit(".", 1)[-1] if filename and "." in filename else ""

    if ext == "pdf":
        return parse_pdf(file_bytes)
    elif ext == "docx":
        return parse_docx(file_bytes)
    elif ext == "doc":
        result = ParseResult(ok=False, file_type="doc")
        result.issues.append(ParseIssue(
            "error",
            "Legacy .doc files aren't supported (only modern .docx and .pdf). "
            "Please re-save your resume as .docx or .pdf and upload again."
        ))
        return _score_and_finalize(result)
    else:
        result = ParseResult(ok=False, file_type=ext or "unknown")
        result.issues.append(ParseIssue(
            "error",
            f"Unsupported file type ('.{ext}'). Please upload a .pdf or .docx file."
        ))
        return _score_and_finalize(result)
