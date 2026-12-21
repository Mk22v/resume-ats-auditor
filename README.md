# Resume ATS Auditor

Review a PDF or DOCX résumé against a job posting. Inspect extracted text, compare required and preferred skills, and find bullet points worth revising. All three checks work without a model or an API key. The scores describe these checks only. They cannot predict a hiring decision.

![Example audit of a fictional backend engineer](docs/demo.png)

## Try the example

Clone the project and open its folder. The tested runtime is Python 3.12.

```sh
git clone https://github.com/Mk22v/resume-ats-auditor.git
cd resume-ats-auditor
```

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

### macOS or Linux

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Select **Use the fictional example** and **Run audit**. The app pairs [Jordan Lee's résumé](examples/resume.docx) ([plain text](examples/resume.txt)) with a [backend job posting](examples/job.txt). Check the evidence tab, then try removing a skill in **Review and correct extracted skills**. The local calculation updates without contacting a provider.

| Check | Sample result | How to interpret it |
| --- | --- | --- |
| Parseability | 100/100 | The parser found the core headings and no layout warnings. Read the extracted text to verify it. |
| Job match | 69/100 | 3 of 4 required skills and 1 of 2 preferred skills. K8s counts as Kubernetes. MySQL is related to PostgreSQL but earns no PostgreSQL credit. |
| Bullet quality | 62/100 | Two of three start with recognized verbs and two report measurable outcomes. “Worked on” incurs a five-point deduction. A year alone is insufficient. |

## How to use the review

1. Upload a text PDF or DOCX (up to 8 MB, 25 PDF pages or 40 MB of expanded DOCX content). Leave the job blank for a writing and layout review. Check **Extracted text** for missing or reordered content.
2. **Skill evidence** shows the job line and supporting résumé line for each match. Review differences and correct required, preferred and confirmed skills as needed. Manually confirmed skills are labeled. Only add accurate details.
3. Use **Achievements** to check the original bullet wording. The app suggests up to three edits. Changing source inputs clears stale results. **Clear session** resets the current app session.

### Method and limits

- Parseability starts at 100. Each warning costs 10 points. A failed parse has no score. Column and table detection is approximate. There is no OCR, and headers, text boxes and unusual reading order can lose content.
- Matching uses a [curated dictionary](data/skill_synonyms.json) and [job section rules](data/boilerplate_keywords.json). It can miss niche skills, negation and unconventional headings. Rules do not measure experience duration or proficiency. Required coverage carries 75%, preferred 25%. A sole populated group gets full weight and duplicate skills count as required. The displayed score uses Python rounding. Missing skill evidence or missing requirements yields **Unable to assess**. A valid comparison with no overlap scores zero.
- Writing feedback uses the original experience and project bullets. Opening verbs and quantified outcomes or scale each carry 50%. Vague phrases cost five points each up to 30. A missing bullet list has no score. These checks are heuristics. A count can describe scale without demonstrating impact.
- In the included regression tests, the same document and job with inline or standalone headings and Word or typed bullets gave identical scores in all four combinations. These small synthetic checks establish formatting consistency only.

## Privacy and optional Gemini

**Rules only** is the default, even if a key is configured. In a hosted instance the app server receives uploads and job text. For private work, run locally. The app keeps reports in session state and only shares the skill dictionary across sessions. Clearing the session cannot recall a request sent to a provider.

Select **Use Google Gemini** to enable editable previews. Review and remove personal details. The contact masker is incomplete, especially for names and addresses. Only the previews, each limited to 12,000 characters, are used in model prompts. Selecting **Send previews and run audit** sends one request per nonempty input. JSON and skill mentions are checked against the preview. If a request fails, that stage uses rules on the preview. Writing feedback always uses the original locally parsed text.

Supply a key via the password field, a process variable or a top-level Streamlit secret named `GEMINI_API_KEY`. The example environment file documents names only. There is no automatic `.env` loader. Use `GEMINI_MODEL` to override `gemini-3.5-flash-lite`. Check [model availability](https://aistudio.google.com/docs/deprecations) and provider terms before enabling it. Never commit keys or real résumés.

## Hosting

For a hosted sample, point Streamlit Community Cloud at this repository, the branch containing these changes and `app.py` on Python 3.12. Use the sample first and leave secrets unset for rules-only access. Limit access before collecting real documents. Verify **Clear session** and test a malformed file after deployment.

## Development

Run from the repository root with the virtual environment active.

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
ruff check .
ruff format --check .
```

The GitHub Actions workflow runs these offline checks on Python 3.12 after installation. Run `python scripts/demo.py` with Chrome installed for a separate browser smoke test that refreshes the screenshot using a temporary profile. No browser is needed by pytest.

To update the pinned dependencies, edit the `.in` files and regenerate both lists with [uv](https://docs.astral.sh/uv/).

```sh
uv pip compile requirements.in --python-version 3.12 --universal --no-annotate --no-header -o requirements.txt
uv pip compile requirements-dev.in --python-version 3.12 --universal --no-annotate --no-header -o requirements-dev.txt
```
