from io import BytesIO
from unittest.mock import Mock, patch

import pytest
from docx import Document
from reportlab.pdfgen.canvas import Canvas

from modules.audit import run_audit
from modules.content_quality import analyze_content_quality, quantified
from modules.gemini_client import GeminiClient, GeminiResult, redact
from modules.jd_extractor import extract_jd
from modules.resume_extractor import achievements, extract_resume
from modules.resume_parser import parse_resume
from modules.scorer import score_match
from modules.skill_normalizer import SkillNormalizer

norm = SkillNormalizer()


def client(data):
    return Mock(available=True, generate_json=Mock(return_value=GeminiResult(True, data)))


@pytest.mark.parametrize(
    "text",
    [
        "Requirements: Python, SQL\nPreferred skills: Docker",
        "Requirements\nPython, SQL\nPreferred skills\nDocker",
        "Must have Python and SQL\nNice to have Docker",
        "Required: Python, SQL; Preferred: Docker",
        "Required skills:\n- Python, SQL\nPreferred:\n- Docker\nBenefits: AWS credits",
        "Must-have: Python, SQL\nPreferred: Docker, Python\nBenefits\nAWS\nFree lunch",
    ],
)
def test_job_sections(text):
    j = extract_jd(text, None, norm)
    assert j.required_skills == {"python", "sql"}
    assert j.preferred_skills == {"docker"}


@pytest.mark.parametrize(
    ("job", "skills", "expected"),
    [
        ("PostgreSQL", "MySQL", 0),
        ("S3", "EC2", 0),
        ("C#", ".NET", 0),
        ("Kubernetes", "K8s", 100),
        ("JavaScript", "React.js", 0),
        ("JS", "JavaScript", 100),
        ("Postgres", "PostgreSQL", 100),
    ],
)
def test_real_aliases(job, skills, expected):
    assert (
        score_match(
            norm.scan_text_for_skills(job), set(), norm.scan_text_for_skills(skills)
        ).overall_match_score
        == expected
    )


@pytest.mark.parametrize("cv_ai", [False, True])
@pytest.mark.parametrize("job_ai", [False, True])
def test_mixed_modes(cv_ai, job_ai):
    j = extract_jd(
        "Required: Kubernetes",
        client({"required_skills": ["Kubernetes"], "preferred_skills": ["k8s"]})
        if job_ai
        else None,
        norm,
    )
    r = extract_resume("K8s", client({"skills": ["K8s"]}) if cv_ai else None, norm)
    assert j.required_skills == r.skills == {"kubernetes"}
    assert not j.preferred_skills
    assert (j.mode == "ai") == job_ai and (r.mode == "ai") == cv_ai


@pytest.mark.parametrize("bad", ["Python", [1], [None], None, {}, ["Invented"], [""]])
def test_invalid_shapes_and_unsupported_skills(bad):
    j = extract_jd(
        "Required: Python", client({"required_skills": bad, "preferred_skills": []}), norm
    )
    r = extract_resume("Python", client({"skills": bad}), norm)
    assert j.mode == r.mode == "rule_based"
    assert j.warnings and r.warnings
    assert j.required_skills == r.skills == {"python"}


def test_empty_distinct_from_zero():
    assert extract_resume("Python", client({"skills": []}), norm).mode == "ai"
    assert score_match(set(), set(), {"git"}).overall_match_score is None
    assert score_match({"git"}, set(), set()).overall_match_score is None
    assert score_match({"git"}, set(), {"python"}).overall_match_score == 0
    assert score_match({"git"}, {"python"}, {"git"}).overall_match_score == 75
    assert score_match(set(), {"python"}, {"python"}).overall_match_score == 100
    assert analyze_content_quality([]).quality_score is None


def test_body_and_native_lists_preserve_order():
    d = Document()
    d.add_paragraph("Experience")
    d.add_paragraph("Reduced latency by 34%.", "List Number")
    d.add_table(rows=1, cols=1).cell(0, 0).text = "Database project"
    d.add_paragraph("Skills")
    d.add_paragraph("Python", "List Bullet")
    f = BytesIO()
    d.save(f)
    result = parse_resume(f.getvalue(), "cv.docx")
    assert result.table_suspected and result.raw_text.index("Database") < result.raw_text.index(
        "Skills"
    )
    assert achievements(result.raw_text) == ["Reduced latency by 34%."]
    assert achievements("1. Built 8 services") == ["Built 8 services"]


def pdf(lines):
    f = BytesIO()
    c = Canvas(f)
    for i, line in enumerate(lines):
        c.drawString(48, 700 - 18 * i, line)
    c.showPage()
    c.save()
    return parse_resume(f.getvalue(), "test.pdf")


def test_pdf_extraction_and_failures():
    assert not pdf(["My skills, experience and education are relevant."]).detected_sections
    p = pdf(
        [
            "EXPERIENCE",
            "- Built a tool that reduced",
            "latency by 34%.",
            "Skills",
            "- Python",
            "Education",
        ]
    )
    assert achievements(p.raw_text) == ["Built a tool that reduced latency by 34%."]
    for data in [
        pdf([]),
        parse_resume(b"bad", "bad.pdf"),
        parse_resume(b"bad", "bad.docx"),
        parse_resume(b"", "file.pdf"),
        parse_resume(b"abc", "bad.doc"),
    ]:
        assert not data.ok and data.parseability_score is None and data.issues


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Built in 2024", False),
        ("Migrated to Python 3.12", False),
        ("2. Led a team", False),
        ("Reduced latency by 34%", True),
        ("Increased throughput by 2.5x", True),
        ("Served 120 users", True),
    ],
)
def test_measures(line, expected):
    assert quantified(line) == expected


def test_no_cross_stage_failure_and_corrections():
    p = pdf(["Experience", "- Reduced latency by 34%.", "Skills", "Python, MySQL"])
    with patch("modules.audit.extract_jd", side_effect=RuntimeError):
        report = run_audit(p, "Posting", p.raw_text, None, norm)
    assert not report.job.ok and report.quality.quality_score == 100
    match, rows = report.comparison({"postgresql"}, set(), report.resume.skills, norm)
    assert match.overall_match_score == 0 and "Related only" in rows[0]["Decision"]
    match, rows = report.comparison({"postgresql"}, set(), {"postgresql"}, norm)
    assert match.overall_match_score == 100 and rows[0]["Decision"] == "Confirmed manually"
    assert rows[0]["Résumé evidence"] == "No supporting line found"


def test_explicit_key_and_sanitized_errors(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    monkeypatch.setenv("GEMINI_MODEL", "chosen")
    with patch("google.genai.Client") as sdk:
        assert not GeminiClient().available
        sdk.assert_not_called()
        c = GeminiClient("dummy")
        request = sdk.return_value.models.generate_content
        request.side_effect = TimeoutError("secret text")
        result = c.generate_json("private")
        assert not result.ok and "secret" not in result.message and "timed out" in result.message
        assert request.call_args.kwargs["model"] == "chosen"
        assert "temperature" not in request.call_args.kwargs["config"]
    assert redact("me@example.com +1 888 111 2222") == "[contact] [phone]"
