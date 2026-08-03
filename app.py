"""
Resume ATS Auditor
A Streamlit app that checks a resume for ATS-parseability, scores it against
a job description using a two-layer approach (classic parsing/keyword layer +
optional LLM semantic layer), and gives content-quality feedback.

FAULT TOLERANCE PRINCIPLE (applies to this whole file):
Every stage is wrapped so that a failure in one stage degrades that section
of the UI with a clear message instead of crashing the whole app. The user
should never see a raw Python traceback.
"""

import streamlit as st

from modules.resume_parser import parse_resume
from modules.gemini_client import GeminiClient
from modules.skill_normalizer import SkillNormalizer
from modules.jd_extractor import extract_jd
from modules.resume_extractor import extract_resume
from modules.scorer import score_match
from modules.content_quality import analyze_content_quality


st.set_page_config(page_title="Resume ATS Auditor", page_icon="📄", layout="wide")


# ---------------------------------------------------------------------------
# Cached, fault-tolerant resource initialization
# ---------------------------------------------------------------------------

@st.cache_resource
def get_normalizer() -> SkillNormalizer:
    return SkillNormalizer()


def get_gemini_client(api_key: str) -> GeminiClient:
    # Not cached on api_key alone being blank vs filled -- cheap to construct,
    # and we want it to react immediately if the user pastes/removes a key.
    return GeminiClient(api_key=api_key if api_key else None)


def render_issue_list(issues, empty_message: str = "No issues found."):
    if not issues:
        st.success(empty_message)
        return
    for issue in issues:
        severity = getattr(issue, "severity", "info")
        message = getattr(issue, "message", str(issue))
        if severity == "error":
            st.error(message)
        elif severity == "warning":
            st.warning(message)
        else:
            st.info(message)


def render_warnings(warnings):
    for w in warnings:
        if w:
            st.info(w)


# ---------------------------------------------------------------------------
# Sidebar - configuration
# ---------------------------------------------------------------------------

with st.sidebar:
    st.header("Settings")
    api_key_input = st.text_input(
        "Gemini API key (optional)",
        type="password",
        help="Leave blank to run in fully offline, rule-based mode. "
             "With a key, the app uses Gemini to understand the JD and resume semantically "
             "instead of just scanning for known keywords.",
    )
    st.caption(
        "Get a free key at [aistudio.google.com](https://aistudio.google.com/apikey). "
        "The key is only used in this session and is never stored."
    )

    st.divider()
    st.caption(
        "This tool always works even without an API key -- it falls back to rule-based "
        "section detection and a curated skill list. AI mode adds deeper, more accurate "
        "semantic understanding on top."
    )


gemini_client = get_gemini_client(api_key_input)
normalizer = get_normalizer()

if not normalizer.load_status.ok:
    st.sidebar.warning(normalizer.load_status.message)

if gemini_client.available:
    st.sidebar.success("Gemini AI mode: active")
else:
    st.sidebar.info(f"Offline mode: {gemini_client.disabled_reason}")


# ---------------------------------------------------------------------------
# Main layout
# ---------------------------------------------------------------------------

st.title("📄 Resume ATS Auditor")
st.caption(
    "Checks ATS-parseability, matches your resume against a job description using "
    "required-vs-preferred skill weighting (not blind keyword overlap), and reviews "
    "bullet-point quality."
)

col1, col2 = st.columns(2)

with col1:
    st.subheader("1. Upload your resume")
    resume_file = st.file_uploader("PDF or DOCX", type=["pdf", "docx"])

with col2:
    st.subheader("2. Paste the job description")
    jd_text = st.text_area("Job description text", height=220, placeholder="Paste the full job posting here...")

run_clicked = st.button("Run audit", type="primary", use_container_width=True)

st.divider()

if not run_clicked:
    st.info("Upload a resume and paste a job description, then click **Run audit**.")
    st.stop()

# --- Input validation (fault tolerance starts here: no crash on missing input) ---
if resume_file is None and not jd_text.strip():
    st.error("Please upload a resume AND paste a job description before running the audit.")
    st.stop()
elif resume_file is None:
    st.error("Please upload a resume file (PDF or DOCX).")
    st.stop()
elif not jd_text.strip():
    st.error("Please paste the job description text.")
    st.stop()

# ---------------------------------------------------------------------------
# Stage 1: Resume parsing + parseability
# ---------------------------------------------------------------------------

st.header("Step 1 -- Parseability")

try:
    file_bytes = resume_file.getvalue()
    parse_result = parse_resume(file_bytes, resume_file.name)
except Exception as e:  # noqa: BLE001 - absolute last-resort guard for the whole upload stage
    st.error(
        f"Something went wrong reading the uploaded file ({e.__class__.__name__}). "
        "Please try a different file, or re-export your resume as PDF/DOCX and try again."
    )
    st.stop()

pcol1, pcol2 = st.columns([1, 2])
with pcol1:
    st.metric("Parseability score", f"{parse_result.parseability_score}/100")
with pcol2:
    render_issue_list(parse_result.issues, empty_message="No parseability issues detected.")

if not parse_result.ok or not parse_result.raw_text.strip():
    st.error(
        "Couldn't extract usable text from this resume, so JD matching and content-quality "
        "checks can't run. Please fix the issue above (e.g. re-export as a text-based PDF/DOCX) "
        "and try again."
    )
    st.stop()

resume_text = parse_result.raw_text

with st.expander("View extracted resume text"):
    st.text(resume_text[:5000] + ("...(truncated)" if len(resume_text) > 5000 else ""))


# ---------------------------------------------------------------------------
# Stage 2: JD understanding
# ---------------------------------------------------------------------------

st.header("Step 2 -- Job description understanding")

try:
    jd_result = extract_jd(jd_text, gemini_client, normalizer)
except Exception as e:  # noqa: BLE001
    st.error(f"Unexpected error analyzing the job description ({e.__class__.__name__}). Skipping JD matching.")
    jd_result = None

if jd_result is None or not jd_result.ok:
    st.error("Could not extract structured information from the job description.")
    if jd_result:
        render_warnings(jd_result.warnings)
    st.stop()

mode_label = {"ai": "Gemini (semantic understanding)", "rule_based": "Offline rule-based"}.get(jd_result.mode, jd_result.mode)
st.caption(f"Analysis mode: **{mode_label}**")
render_warnings(jd_result.warnings)

jcol1, jcol2, jcol3 = st.columns(3)
with jcol1:
    st.markdown("**Role**")
    st.write(jd_result.role_title or "(not detected)")
    if jd_result.role_summary:
        st.caption(jd_result.role_summary)
with jcol2:
    st.markdown(f"**Required skills** ({len(jd_result.required_skills)})")
    st.write(", ".join(sorted(jd_result.required_skills)) or "(none detected)")
with jcol3:
    st.markdown(f"**Preferred skills** ({len(jd_result.preferred_skills)})")
    st.write(", ".join(sorted(jd_result.preferred_skills)) or "(none detected)")


# ---------------------------------------------------------------------------
# Stage 3: Resume skill extraction
# ---------------------------------------------------------------------------

st.header("Step 3 -- Resume skill extraction")

try:
    resume_extraction = extract_resume(resume_text, gemini_client, normalizer)
except Exception as e:  # noqa: BLE001
    st.error(f"Unexpected error analyzing the resume content ({e.__class__.__name__}). Skipping skill match.")
    resume_extraction = None

if resume_extraction is None or not resume_extraction.ok:
    st.error("Could not extract skills from the resume.")
    if resume_extraction:
        render_warnings(resume_extraction.warnings)
    st.stop()

mode_label_r = {"ai": "Gemini (semantic understanding)", "rule_based": "Offline rule-based"}.get(resume_extraction.mode, resume_extraction.mode)
st.caption(f"Analysis mode: **{mode_label_r}**")
render_warnings(resume_extraction.warnings)
st.write(", ".join(sorted(resume_extraction.skills)) or "(no recognized skills found)")


# ---------------------------------------------------------------------------
# Stage 4: Weighted match score
# ---------------------------------------------------------------------------

st.header("Step 4 -- JD match score")

try:
    match_result = score_match(jd_result.required_skills, jd_result.preferred_skills, resume_extraction.skills)
except Exception as e:  # noqa: BLE001
    st.error(f"Unexpected error computing the match score ({e.__class__.__name__}).")
    match_result = None

if match_result is None or not match_result.ok:
    st.error("Could not compute a match score.")
    if match_result:
        render_warnings(match_result.notes)
else:
    mcol1, mcol2 = st.columns([1, 2])
    with mcol1:
        st.metric("Match score", f"{match_result.overall_match_score}/100")
    with mcol2:
        render_warnings(match_result.notes)

    scol1, scol2 = st.columns(2)
    with scol1:
        st.markdown(f"**Required skills matched** ({len(match_result.required_matched)}/{len(jd_result.required_skills)})")
        st.write(", ".join(match_result.required_matched) or "(none)")
        st.markdown(f"**Required skills missing** ({len(match_result.required_missing)})")
        st.write(", ".join(match_result.required_missing) or "(none)")
    with scol2:
        st.markdown(f"**Preferred skills matched** ({len(match_result.preferred_matched)}/{len(jd_result.preferred_skills)})")
        st.write(", ".join(match_result.preferred_matched) or "(none)")
        st.markdown(f"**Preferred skills missing** ({len(match_result.preferred_missing)})")
        st.write(", ".join(match_result.preferred_missing) or "(none)")


# ---------------------------------------------------------------------------
# Stage 5: Content quality (independent of JD, always runs offline)
# ---------------------------------------------------------------------------

st.header("Step 5 -- Content quality")

try:
    quality_result = analyze_content_quality(resume_extraction.experience_bullets)
except Exception as e:  # noqa: BLE001
    st.error(f"Unexpected error analyzing content quality ({e.__class__.__name__}). Skipping this section.")
    quality_result = None

if quality_result is None or not quality_result.ok:
    st.warning("Content quality analysis could not complete.")
    if quality_result:
        render_warnings(quality_result.tips)
else:
    qcol1, qcol2 = st.columns([1, 2])
    with qcol1:
        st.metric("Content quality score", f"{quality_result.quality_score}/100")
        st.caption(f"{quality_result.total_bullets_analyzed} bullet(s) analyzed")
    with qcol2:
        for tip in quality_result.tips:
            st.info(tip)
    if quality_result.weak_phrase_hits:
        with st.expander("Vague phrasing found"):
            for hit in quality_result.weak_phrase_hits:
                st.write(f"- {hit}")


# ---------------------------------------------------------------------------
# Overall summary
# ---------------------------------------------------------------------------

st.divider()
st.header("Overall summary")

scores = []
if parse_result:
    scores.append(("Parseability", parse_result.parseability_score))
if match_result and match_result.ok:
    scores.append(("JD match", match_result.overall_match_score))
if quality_result and quality_result.ok:
    scores.append(("Content quality", quality_result.quality_score))

if scores:
    cols = st.columns(len(scores))
    for c, (label, value) in zip(cols, scores):
        c.metric(label, f"{value}/100")
    overall = round(sum(v for _, v in scores) / len(scores))
    st.metric("Overall ATS readiness", f"{overall}/100")
else:
    st.warning("Not enough data was available to compute an overall score.")
