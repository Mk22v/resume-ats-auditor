"""PDF and DOCX extraction with best-effort layout diagnostics."""

import io
import re
from dataclasses import dataclass, field


@dataclass
class ParseIssue:
    severity: str  # "error" | "warning" | "info"
    message: str


@dataclass
class ParseResult:
    ok: bool
    raw_text: str = ""
    file_type: str = ""
    issues: list[ParseIssue] = field(default_factory=list)
    detected_sections: list[str] = field(default_factory=list)
    multi_column_suspected: bool = False
    table_suspected: bool = False
    parseability_score: int | None = None  # 0-100


STANDARD_SECTIONS = [
    "experience",
    "work experience",
    "professional experience",
    "employment history",
    "education",
    "skills",
    "technical skills",
    "projects",
    "certifications",
    "summary",
    "objective",
    "profile",
]


def _score_and_finalize(result: ParseResult) -> ParseResult:
    if not result.ok:
        return result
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


SECTION_ALIASES = {
    "work experience": "experience",
    "professional experience": "experience",
    "employment history": "experience",
    "work history": "experience",
    "technical skills": "skills",
    "core skills": "skills",
    "key skills": "skills",
    "technical expertise": "skills",
    "professional summary": "summary",
    "academic background": "education",
    "personal projects": "projects",
    "professional experience and projects": "experience",
}


def section_name(line: str):
    label = " ".join(line.casefold().strip(" \t:").split())
    label = SECTION_ALIASES.get(label, label)
    return label if label in STANDARD_SECTIONS else None


def _detect_sections(text: str) -> list[str]:
    return list(dict.fromkeys(name for line in text.splitlines() if (name := section_name(line))))


def _word_lines(container):
    """Read paragraphs and tables in order. List markers live outside Paragraph.text."""
    from docx.table import Table

    for block in container.iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                seen = set()
                for cell in row.cells:
                    if cell._tc not in seen:
                        seen.add(cell._tc)
                        yield from _word_lines(cell)
            continue
        text = block.text.strip()
        if text:
            numbered = block._p.xpath("./w:pPr/w:numPr")
            style = (block.style.name if block.style else "").lower()
            if (numbered or style.startswith(("list bullet", "list number"))) and not re.match(
                r"^(?:[•▪●*-]|\d+[.)])\s", text
            ):
                text = "• " + text
            yield text


def parse_pdf(file_bytes: bytes) -> ParseResult:
    result = ParseResult(ok=False, file_type="pdf")
    try:
        import pdfplumber
    except ImportError:
        result.issues.append(
            ParseIssue("error", "PDF support isn't installed on the server (pdfplumber missing).")
        )
        return _score_and_finalize(result)

    try:
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            if len(pdf.pages) == 0:
                result.issues.append(ParseIssue("error", "The PDF has no pages."))
                return _score_and_finalize(result)

            if len(pdf.pages) > 25:
                result.issues.append(ParseIssue("error", "Choose a résumé of 25 pages or fewer."))
                return result
            if len(pdf.pages) > 3:
                result.issues.append(
                    ParseIssue(
                        "warning",
                        f"Resume is {len(pdf.pages)} pages. Review the extracted text "
                        "for missing pages.",
                    )
                )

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
                        last_occupied = next(
                            (i for i in range(bin_count - 1, -1, -1) if occupied[i]), None
                        )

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
                result.issues.append(
                    ParseIssue(
                        "error",
                        "No extractable text found. This PDF is likely a scanned image "
                        "rather than a text-based document -- try exporting a text-based version.",
                    )
                )
                return _score_and_finalize(result)

            if len(result.raw_text) < 200:
                result.issues.append(
                    ParseIssue(
                        "warning",
                        "Very little text was extracted. The PDF may use images, embedded "
                        "fonts, or graphics that block text extraction.",
                    )
                )

            if column_flags > 0:
                result.multi_column_suspected = True
                result.issues.append(
                    ParseIssue(
                        "warning",
                        "Possible multi-column layout. Check the extracted reading order "
                        "for mixed lines.",
                    )
                )

            if table_flags > 0:
                result.table_suspected = True
                result.issues.append(
                    ParseIssue(
                        "warning",
                        "Table structure detected. Tables are often misread or dropped entirely by ATS parsers.",
                    )
                )

            result.detected_sections = _detect_sections(result.raw_text)
            missing_core = [
                s
                for s in ["experience", "education", "skills"]
                if not any(s in d for d in result.detected_sections)
            ]
            if missing_core:
                result.issues.append(
                    ParseIssue(
                        "warning",
                        f"Couldn't find a clearly labeled section for: {', '.join(missing_core)}. "
                        "Use standard headings like 'Experience', 'Education', 'Skills' so parsers can find them.",
                    )
                )

            result.ok = True
            return _score_and_finalize(result)

    except Exception as e:  # noqa: BLE001 - final safety net
        result.issues.append(
            ParseIssue(
                "error",
                f"Couldn't read this PDF ({e.__class__.__name__}). It may be corrupted, password-protected, "
                "or in an unsupported format. Try re-saving/exporting it and uploading again.",
            )
        )
        return _score_and_finalize(result)


def parse_docx(file_bytes: bytes) -> ParseResult:
    result = ParseResult(ok=False, file_type="docx")
    try:
        import docx
    except ImportError:
        result.issues.append(
            ParseIssue("error", "DOCX support isn't installed on the server (python-docx missing).")
        )
        return _score_and_finalize(result)

    try:
        from zipfile import ZipFile

        with ZipFile(io.BytesIO(file_bytes)) as package:
            if sum(item.file_size for item in package.infolist()) > 40_000_000:
                result.issues.append(ParseIssue("error", "The expanded document exceeds 40 MB."))
                return result
        document = docx.Document(io.BytesIO(file_bytes))

        result.raw_text = "\n".join(_word_lines(document)).strip()
        table_count = len(document.tables)

        if not result.raw_text:
            result.issues.append(
                ParseIssue(
                    "error",
                    "No extractable text found in this DOCX file. It may be empty, or built entirely "
                    "from images/text boxes that Word's own text layer doesn't capture.",
                )
            )
            return _score_and_finalize(result)

        if table_count > 0:
            result.table_suspected = True
            result.issues.append(
                ParseIssue(
                    "warning",
                    f"Found {table_count} table(s) in this document. Tables can be misread or reordered "
                    "by ATS parsers -- prefer plain paragraphs and bullet lists.",
                )
            )

        if len(result.raw_text) < 200:
            result.issues.append(
                ParseIssue(
                    "warning",
                    "Very little text was extracted from the document body. If your resume uses text boxes, "
                    "headers/footers, or embedded graphics for content, that text is often invisible to ATS parsers.",
                )
            )

        result.detected_sections = _detect_sections(result.raw_text)
        missing_core = [
            s
            for s in ["experience", "education", "skills"]
            if not any(s in d for d in result.detected_sections)
        ]
        if missing_core:
            result.issues.append(
                ParseIssue(
                    "warning",
                    f"Couldn't find a clearly labeled section for: {', '.join(missing_core)}. "
                    "Use standard headings like 'Experience', 'Education', 'Skills' so parsers can find them.",
                )
            )

        result.ok = True
        return _score_and_finalize(result)

    except Exception as e:  # noqa: BLE001
        result.issues.append(
            ParseIssue(
                "error",
                f"Couldn't read this DOCX file ({e.__class__.__name__}). It may be corrupted or not a valid "
                "Word document. Try re-saving it from Word/Google Docs and uploading again.",
            )
        )
        return _score_and_finalize(result)


def parse_resume(file_bytes: bytes, filename: str) -> ParseResult:
    """
    Single entry point. Detects type from filename extension and routes.
    Always returns a ParseResult -- never raises.
    """
    if len(file_bytes) > 8_000_000:
        return ParseResult(ok=False, issues=[ParseIssue("error", "Choose a file under 8 MB.")])
    if not file_bytes:
        return ParseResult(
            ok=False, issues=[ParseIssue("error", "The uploaded file appears to be empty.")]
        )

    ext = filename.lower().strip().rsplit(".", 1)[-1] if filename and "." in filename else ""

    if ext == "pdf":
        return parse_pdf(file_bytes)
    elif ext == "docx":
        return parse_docx(file_bytes)
    elif ext == "doc":
        result = ParseResult(ok=False, file_type="doc")
        result.issues.append(
            ParseIssue(
                "error",
                "Legacy .doc files aren't supported (only modern .docx and .pdf). "
                "Please re-save your resume as .docx or .pdf and upload again.",
            )
        )
        return _score_and_finalize(result)
    else:
        result = ParseResult(ok=False, file_type=ext or "unknown")
        result.issues.append(
            ParseIssue(
                "error", f"Unsupported file type ('.{ext}'). Please upload a .pdf or .docx file."
            )
        )
        return _score_and_finalize(result)
