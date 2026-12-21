from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
from docx import Document
from streamlit.testing.v1 import AppTest

from modules.gemini_client import GeminiResult

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def app():
    return AppTest.from_file(APP, default_timeout=30).run()


def metrics(at):
    assert not at.exception
    return {m.label: m.value for m in at.metric}


@pytest.mark.parametrize("native", [True, False])
@pytest.mark.parametrize(
    "jd",
    [
        "Requirements: Python, SQL\nPreferred skills: Docker",
        "Requirements\nPython, SQL\nPreferred skills\nDocker",
    ],
)
def test_formatting_invariance(native, jd):
    doc = Document()
    doc.add_heading("Experience", 1)
    line = "Built a Python service that reduced latency by 34% by caching frequent queries and moving recurring tasks into scheduled jobs."
    doc.add_paragraph(line if native else "- " + line, "List Bullet" if native else "Normal")
    doc.add_heading("Education", 1)
    doc.add_paragraph("BSc Computer Science, Example University")
    doc.add_heading("Skills", 1)
    doc.add_paragraph("Python, SQL, Docker")
    buf = BytesIO()
    doc.save(buf)
    at = app()
    at.file_uploader[0].upload(
        "sample.docx",
        buf.getvalue(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    at.text_area(key="posting").set_value(jd).run()
    at.button[0].click().run()
    assert metrics(at) == {
        "Parseability": "100/100",
        "Job match": "100/100",
        "Bullet quality": "100/100",
    }
    assert len(at.session_state.report.resume.experience_bullets) == 1
    assert len(at.session_state.report.job.required_skills) == 2
    assert len(at.session_state.report.job.preferred_skills) == 1
    assert metrics(at.run())["Job match"] == "100/100"


def test_failed_parse_no_score():
    at = app()
    at.file_uploader[0].upload("broken.pdf", b"bad", "application/pdf").run()
    assert at.error and not metrics(at)


def test_consent_and_local_corrections(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-testing-key")
    with (
        patch("google.genai.Client") as sdk,
        patch(
            "modules.gemini_client.GeminiClient.generate_json",
            return_value=GeminiResult(False, message="Timed out. Using rules."),
        ) as send,
    ):
        at = app()
        at.toggle(key="sample").set_value(True).run()
        at.button[0].click().run()
        assert metrics(at)["Job match"] == "69/100"
        sdk.assert_not_called()
        send.assert_not_called()
        at.toggle(key="cloud").set_value(True).run()
        assert not metrics(at)
        at.text_area(key="cv_preview").set_value("Python, SQL, Kubernetes, Docker").run()
        at.button[0].click().run()
        assert not at.exception and send.call_count == 2
        assert "Jordan" not in send.call_args.args[0]
        assert any("Timed out" in warning.value for warning in at.warning)
        at.text_area(key="confirmed").set_value("Python, SQL, Postgres, K8s, Docker, AWS").run()
        assert metrics(at)["Job match"] == "100/100" and send.call_count == 2
        at.toggle(key="cloud").set_value(False).run()
        at.text_area(key="posting").set_value("").run()
        at.button[0].click().run()
        assert metrics(at)["Job match"] == "Unable to assess"
        assert metrics(at)["Bullet quality"] == "62/100" and send.call_count == 2
        at.button[1].click().run()
        assert not metrics(at) and not at.toggle(key="sample").value
        assert "report" not in at.session_state and "parsed" not in at.session_state
