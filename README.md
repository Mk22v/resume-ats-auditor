# Resume ATS Auditor

A Streamlit app that checks how a resume would fare against a real 2026-style
ATS pipeline: a **parseability check**, a **weighted skill-match score**
against a job description, and a **content-quality review** of bullet points.

Live demo: _add your Streamlit Community Cloud link here after deploying_

## Why this exists

Most "ATS checker" toy projects do one thing wrong: they treat the job
description as one flat block of text and count how many words overlap with
the resume. That means a sentence like *"we offer competitive benefits"*
gets weighted the same as *"must have 3+ years of Kubernetes"* -- which is
not how real screening works and produces meaningless scores.

This project instead follows how ATS + AI screening actually works as of
2026 (see the architecture section below): resumes and job descriptions are
first *parsed into structured data*, and only the structured data is
compared -- with required skills weighted far more heavily than
nice-to-haves, and benefits/EEO/perks boilerplate excluded entirely.

## Architecture

Two layers, matching how real hiring pipelines work in 2026:

**Layer 1 -- classic ATS (parsing + keyword layer)**
- `modules/resume_parser.py` extracts text from PDF/DOCX and flags anything
  a real ATS parser would choke on: multi-column layouts, tables, scanned
  images with no extractable text, missing standard section headings.

**Layer 2 -- semantic understanding layer**
- `modules/jd_extractor.py` and `modules/resume_extractor.py` turn raw text
  into structured data (`required_skills`, `preferred_skills`,
  `responsibilities` / `skills`, `experience_bullets`).
- **Primary path:** Gemini reads the JD/resume and understands *which parts
  are requirements vs nice-to-haves vs boilerplate* -- genuine semantic
  understanding, not string matching.
- **Offline fallback:** if no API key is set (or a request fails for any
  reason), a rule-based path takes over: section-header detection
  (Requirements / Preferred / Responsibilities / Benefits) plus a curated
  skill-synonym dictionary (`data/skill_synonyms.json`) so "K8s" and
  "Kubernetes" are recognized as the same skill. The app clearly labels
  which mode produced each result.

**Scoring** (`modules/scorer.py`) then combines the two skill sets with
required skills weighted at 75% and preferred at 25% -- missing a required
skill hurts the score meaningfully; missing a nice-to-have barely moves it.

**Content quality** (`modules/content_quality.py`) is a separate, always-on
offline check for action-verb usage, quantified achievements, and vague
phrasing ("responsible for", "worked on") -- independent of any JD.

## Fault tolerance

This was a hard requirement for the project, not an afterthought:

- Every module function returns a result object (`ok`, data, `warnings`/`issues`)
  instead of raising. Nothing propagates an unhandled exception to the UI.
- Every external dependency (PDF/DOCX parsing, the Gemini API, the skill
  synonym file) is wrapped in its own try/except with a specific,
  human-readable message about *what* went wrong and *what to do about it*.
- If the Gemini API key is missing, invalid, rate-limited, or returns
  malformed data, the app automatically falls back to the offline rule-based
  path and tells the user this happened -- it never just fails silently or
  crashes.
- If one analysis stage fails (e.g. content-quality), the rest of the app
  still renders using whatever data succeeded.

## Setup

```bash
git clone <your-repo-url>
cd resume-ats-auditor
python -m venv venv
venv\Scripts\activate        # Windows PowerShell
pip install -r requirements.txt
streamlit run app.py
```

Gemini API key (optional -- the app works fully without it):

```bash
copy .env.example .env       # Windows
# then edit .env and add your key, or just paste it into the sidebar in-app
```

Get a free key at https://aistudio.google.com/apikey

## Deploying to Streamlit Community Cloud

1. Push this repo to GitHub (see commands below).
2. Go to https://share.streamlit.io, sign in with GitHub, and pick this repo,
   branch `main`, main file `app.py`.
3. (Optional) In the app's "Secrets" settings, add:
   ```
   GEMINI_API_KEY = "your-key-here"
   ```
   so visitors get AI-powered analysis without needing their own key.

## Pushing to GitHub (Windows / PowerShell)

```powershell
cd resume-ats-auditor
git init
git add .
git commit -m "Resume ATS Auditor: two-layer parsing + weighted JD matching"
git branch -M main
git remote add origin https://github.com/<your-username>/resume-ats-auditor.git
git push -u origin main
```

## Project structure

```
resume-ats-auditor/
├── app.py                     # Streamlit UI + orchestration
├── modules/
│   ├── resume_parser.py       # Layer 1: PDF/DOCX parsing + parseability checks
│   ├── gemini_client.py       # Fault-tolerant Gemini API wrapper
│   ├── jd_extractor.py        # Layer 2: JD -> structured requirements (AI + fallback)
│   ├── resume_extractor.py    # Layer 2: resume -> structured skills (AI + fallback)
│   ├── skill_normalizer.py    # Synonym/alias normalization
│   ├── scorer.py              # Weighted required/preferred match scoring
│   └── content_quality.py     # Action-verb / quantification / vague-phrase checks
├── data/
│   ├── skill_synonyms.json    # Curated skill alias map
│   └── boilerplate_keywords.json  # Section headers + boilerplate blocklist
├── requirements.txt
├── .env.example
└── README.md
```

## Known limitations

- The offline fallback's skill recognition is limited to the curated list in
  `data/skill_synonyms.json` -- it will miss niche or very new technologies.
  This is disclosed to the user in-app whenever offline mode is active.
- Section-header detection in offline mode assumes reasonably standard JD
  formatting; unusually structured postings may be scanned as one block.
