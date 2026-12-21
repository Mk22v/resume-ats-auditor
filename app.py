"""Streamlit résumé audit. No uploads or personalized results are cached globally."""

import os
from pathlib import Path

import streamlit as st

from modules.audit import run_audit
from modules.gemini_client import LIMIT, GeminiClient, redact
from modules.resume_parser import parse_resume
from modules.skill_normalizer import SkillNormalizer

EXAMPLES = Path(__file__).parent / "examples"
st.set_page_config(page_title="Resume ATS Auditor", page_icon="📄", layout="wide")
state = st.session_state


@st.cache_resource
def dictionary():
    return SkillNormalizer()


def invalidate():
    for key in ("report", "required", "preferred", "confirmed"):
        state.pop(key, None)


def reset_preview():
    invalidate()
    for key in ("cv_preview", "jd_preview"):
        state.pop(key, None)


def change_document():
    reset_preview()
    state.pop("parsed", None)


def switch_source():
    change_document()
    state.posting = (EXAMPLES / "job.txt").read_text(encoding="utf-8") if state.sample else ""


def clear_session():
    generation = state.get("generation", 0) + 1
    state.clear()
    state["generation"] = generation
    state.update(sample=False, cloud=False, posting="")


def display_score(value):
    return "Unable to assess" if value is None else f"{value}/100"


def edit_skills(label, names, key):
    if key not in state:
        state[key] = ", ".join(sorted(names))
    value = st.text_area(label, key=key, height=88)
    return normalizer.normalize_set(value.replace("\n", ",").split(","))


def report_view(report):
    corrections = st.container()
    # Render editors after the summary, but read their values before computing scores.
    summary = corrections.container()
    with corrections.expander("Review and correct extracted skills"):
        st.caption(
            "Separate skills with commas or line breaks. Edits update this report locally. Only confirm skills you can support."
        )
        a, b, c = st.columns(3)
        with a:
            required = edit_skills("Required", report.job.required_skills, "required")
        with b:
            preferred = (
                edit_skills("Preferred", report.job.preferred_skills, "preferred") - required
            )
        with c:
            skills = edit_skills("Résumé skills", report.resume.skills, "confirmed")
    match, rows = report.comparison(required, preferred, skills, normalizer)
    with summary:
        st.subheader("Your review")
        columns = st.columns(3)
        columns[0].metric("Parseability", display_score(report.parsed.parseability_score))
        columns[1].metric("Job match", display_score(match.overall_match_score))
        columns[2].metric("Bullet quality", display_score(report.quality.quality_score))
        st.caption("These are editing heuristics. They cannot predict a hiring decision.")
        mode = {"rule_based": "Rules", "ai": "Gemini"}
        for name, stage in [("Job", report.job), ("Résumé", report.resume)]:
            for warning in stage.warnings:
                st.warning(f"{name} · {warning}")
        if match.overall_match_score is None and report.job.ok:
            st.info(" ".join(match.notes))
        if report.quality.quality_score is None:
            st.info(" ".join(report.quality.tips))
        tips = report.suggestions(match)
        if tips:
            st.markdown("#### Suggested edits")
            for index, tip in enumerate(tips, 1):
                st.text(f"{index}. {tip}")
        st.caption(
            f"Job extraction · {mode.get(report.job.mode) if report.job.ok else 'Unavailable'}   |   Résumé extraction · {mode.get(report.resume.mode) if report.resume.ok else 'Unavailable'}   |   Writing review · Rules"
        )
    tab1, tab2, tab3 = st.tabs(["Skill evidence", "Achievements", "Extracted text"])
    with tab1:
        if rows:
            st.markdown(
                f"**Required** {len(match.required_matched)}/{len(required)}  ·  **Preferred** {len(match.preferred_matched)}/{len(preferred)}"
            )
            st.caption(
                "Required skills carry 75% and preferred skills 25%. A single group carries 100%. Required takes precedence. Related skills earn no credit."
            )
            st.dataframe(rows, hide_index=True, width="stretch", row_height=65)
            with st.expander("Read complete source lines"):
                for row in rows:
                    st.text("\n".join(f"{key} · {value}" for key, value in row.items()))
        else:
            st.info("Enter or correct requirements to compare skills.")
    with tab2:
        st.caption(
            "Half the score comes from opening action verbs and half from measurable outcomes or scale. Each vague phrase costs five points, up to 30."
        )
        st.text(f"{report.quality.total_bullets_analyzed} bullets reviewed")
        for bullet in report.resume.experience_bullets:
            st.text("• " + bullet)
        for tip in report.quality.tips:
            st.info(tip)
    with tab3:
        st.caption(
            "Check reading order and missing content. Each layout warning subtracts 10 points. Detection is approximate."
        )
        for issue in report.parsed.issues:
            st.warning(issue.message)
        st.text(report.parsed.raw_text)


normalizer = dictionary()
st.title("Resume ATS Auditor")
st.caption(
    "Check what the parser reads, trace job requirements to your résumé and review your achievements."
)
with st.sidebar:
    st.header("Analysis settings")
    cloud = st.toggle("Use Google Gemini", key="cloud", on_change=reset_preview)
    if cloud:
        st.warning(
            "Running the audit sends the two previews below to Google Gemini. Each input is limited to 12,000 characters. Review them before submitting."
        )
        key = (
            st.text_input(
                "Gemini API key", type="password", key="credential", on_change=invalidate
            ).strip()
            or os.getenv("GEMINI_API_KEY", "").strip()
        )
        if not key:
            st.info("Provide a key or switch to rules only.")
    else:
        key = ""
        st.success("Rules only · No model requests")
    st.caption(
        "On a hosted app, uploads reach the app server even in rules-only mode. Run locally to keep files on your device."
    )
    st.button("Clear session", on_click=clear_session, width="stretch")
    if not normalizer.load_status.ok:
        st.warning(normalizer.load_status.message)
    st.caption(
        "Offline matching uses a curated vocabulary. Check the extracted skills for omissions."
    )

sample = st.toggle("Use the fictional example", on_change=switch_source, key="sample")
a, b = st.columns(2)
with a:
    if sample:
        st.subheader("Jordan Lee")
        st.caption("Sample DOCX · Backend engineer")
        data = (EXAMPLES / "resume.docx").read_bytes()
        name = "resume.docx"
        st.download_button("Download sample résumé", data, file_name=name, on_click="ignore")
    else:
        upload = st.file_uploader(
            "Résumé · PDF or DOCX",
            type=["pdf", "docx"],
            key=f"file{state.get('generation', 0)}",
            on_change=change_document,
            max_upload_size=8,
        )
        data = upload.getvalue() if upload else None
        name = upload.name if upload else ""
with b:
    jd = st.text_area(
        "Job description (optional)",
        height=138,
        key="posting",
        on_change=reset_preview,
    )
if data is not None and "parsed" not in state:
    state.parsed = parse_resume(data, name)
parsed = state.get("parsed")
if parsed and not parsed.ok:
    for issue in parsed.issues:
        st.error(issue.message)
    st.stop()

cv = parsed.raw_text if parsed else ""
if cloud and parsed:
    st.subheader("Review what goes to Google")
    st.caption(
        "Email, web links and common phone numbers are masked where detected. Remove names and other private details yourself. Writing feedback uses the original résumé locally."
    )
    if max(len(cv), len(jd)) > LIMIT:
        st.warning(
            "Long text was truncated. Review the excerpts or use rules only for the full document."
        )
    if "cv_preview" not in state:
        state.cv_preview = redact(cv)[:LIMIT]
        state.jd_preview = redact(jd)[:LIMIT]
    cv = st.text_area(
        "Résumé preview",
        key="cv_preview",
        max_chars=LIMIT,
        on_change=invalidate,
    )
    jd = st.text_area("Job preview", key="jd_preview", max_chars=LIMIT, on_change=invalidate)

if st.button(
    "Send previews and run audit" if cloud else "Run audit",
    type="primary",
    disabled=not cv.strip() or (cloud and not key),
):
    invalidate()
    client = GeminiClient(key) if cloud else None
    try:
        if client and not client.available:
            st.warning(client.disabled_reason)
        state.report = run_audit(parsed, jd, cv, client, normalizer)
    finally:
        if client:
            client.close()
if "report" in state:
    st.divider()
    report_view(state.report)
