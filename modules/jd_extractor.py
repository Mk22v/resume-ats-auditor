"""
Turns a raw job description into structured data:
    { role_title, role_summary, required_skills[], preferred_skills[], responsibilities[] }

Primary path: Gemini reads the whole JD and understands which parts are
requirements vs nice-to-haves vs boilerplate (benefits/EEO/perks), the way a
real LLM-screening layer does in 2026.

Fallback path (no API key / API failure): rule-based section header detection
+ known-skill scanning, so the app still works -- just with a clearly lower
fidelity, and the user is told which mode ran.
"""

from dataclasses import dataclass, field
from typing import List, Set
import json
import os
import re

from .gemini_client import GeminiClient
from .skill_normalizer import SkillNormalizer

BOILERPLATE_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "boilerplate_keywords.json")


@dataclass
class JDExtractionResult:
    ok: bool
    mode: str = ""  # "ai" | "rule_based" | "failed"
    role_title: str = ""
    role_summary: str = ""
    required_skills: Set[str] = field(default_factory=set)
    preferred_skills: Set[str] = field(default_factory=set)
    responsibilities: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def _load_boilerplate_config() -> dict:
    default = {
        "boilerplate_line_markers": [],
        "required_section_headers": ["requirements", "qualifications"],
        "preferred_section_headers": ["preferred", "nice to have"],
        "responsibilities_section_headers": ["responsibilities"],
        "boilerplate_section_headers": ["benefits", "perks", "about us"],
    }
    try:
        with open(BOILERPLATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default  # never fatal -- degrade to a minimal built-in list


_AI_PROMPT_TEMPLATE = """You are analyzing a job description for an ATS-style resume matching tool.

Read the job description below and extract ONLY the following as strict JSON
(no markdown, no commentary, just the JSON object):

{{
  "role_title": "the job title",
  "role_summary": "1-2 sentence summary of what this role actually is",
  "required_skills": ["list", "of", "explicitly", "required", "hard", "skills", "and", "technologies"],
  "preferred_skills": ["list", "of", "nice-to-have", "or", "bonus", "skills"],
  "responsibilities": ["short phrase for each core responsibility, max 6 items"]
}}

Rules:
- Only include skills that are actually about the role's technical/professional requirements.
- Do NOT include benefits, perks, compensation, EEO statements, or "about the company" content anywhere.
- If a skill is described as "must have", "required", or has no qualifier, put it in required_skills.
- If a skill is described as "nice to have", "preferred", "bonus", or "a plus", put it in preferred_skills.
- Keep skill names short (e.g. "Kubernetes", not "experience with Kubernetes").

Job description:
---
{jd_text}
---
"""


def _extract_with_ai(jd_text: str, client: GeminiClient) -> JDExtractionResult:
    prompt = _AI_PROMPT_TEMPLATE.format(jd_text=jd_text[:12000])  # guard against runaway input
    gemini_result = client.generate_json(prompt)

    if not gemini_result.ok:
        result = JDExtractionResult(ok=False, mode="failed")
        result.warnings.append(gemini_result.message)
        return result

    data = gemini_result.data
    if not isinstance(data, dict):
        result = JDExtractionResult(ok=False, mode="failed")
        result.warnings.append("Gemini's response wasn't in the expected format. Falling back to rule-based analysis.")
        return result

    try:
        result = JDExtractionResult(
            ok=True,
            mode="ai",
            role_title=str(data.get("role_title", "")).strip(),
            role_summary=str(data.get("role_summary", "")).strip(),
            required_skills={str(s).strip() for s in data.get("required_skills", []) if str(s).strip()},
            preferred_skills={str(s).strip() for s in data.get("preferred_skills", []) if str(s).strip()},
            responsibilities=[str(s).strip() for s in data.get("responsibilities", []) if str(s).strip()],
        )
        if not result.required_skills and not result.preferred_skills:
            result.warnings.append(
                "Gemini didn't find any specific skills in this JD. It may be very generic, "
                "or written in an unusual format -- consider double-checking the results below."
            )
        return result
    except Exception as e:  # noqa: BLE001 - defensive: malformed AI response shape
        result = JDExtractionResult(ok=False, mode="failed")
        result.warnings.append(f"Gemini's response had an unexpected shape ({e.__class__.__name__}). Falling back to rule-based analysis.")
        return result


def _extract_rule_based(jd_text: str, normalizer: SkillNormalizer) -> JDExtractionResult:
    config = _load_boilerplate_config()
    result = JDExtractionResult(ok=True, mode="rule_based")

    if not jd_text or not jd_text.strip():
        result.ok = False
        result.warnings.append("The job description is empty.")
        return result

    lines = [l.strip() for l in jd_text.split("\n") if l.strip()]

    current_bucket = "unclassified"
    buckets = {"required": [], "preferred": [], "responsibilities": [], "boilerplate": [], "unclassified": []}

    def matches_any(line: str, markers: list) -> bool:
        low = line.lower()
        return any(m in low for m in markers)

    for line in lines:
        low = line.lower().strip(" :-")
        # Section header detection -- short lines that look like headings
        is_headerlike = len(line) < 60
        if is_headerlike and matches_any(low, config["required_section_headers"]):
            current_bucket = "required"
            continue
        if is_headerlike and matches_any(low, config["preferred_section_headers"]):
            current_bucket = "preferred"
            continue
        if is_headerlike and matches_any(low, config["responsibilities_section_headers"]):
            current_bucket = "responsibilities"
            continue
        if is_headerlike and matches_any(low, config["boilerplate_section_headers"]):
            current_bucket = "boilerplate"
            continue

        # Boilerplate line-level filter regardless of current bucket
        if matches_any(low, config["boilerplate_line_markers"]):
            buckets["boilerplate"].append(line)
            continue

        buckets[current_bucket].append(line)

    # If nothing was ever classified into required/preferred (no headers found),
    # treat everything not in boilerplate/unclassified-that-looks-boilerplate as required.
    required_text = " ".join(buckets["required"] + (buckets["unclassified"] if not buckets["required"] and not buckets["preferred"] else []))
    preferred_text = " ".join(buckets["preferred"])

    result.required_skills = normalizer.scan_text_for_skills(required_text)
    result.preferred_skills = normalizer.scan_text_for_skills(preferred_text) - result.required_skills
    result.responsibilities = buckets["responsibilities"][:6]

    # first non-boilerplate line is a reasonable guess at the title if it's short
    if lines and len(lines[0]) < 80:
        result.role_title = lines[0]

    if not result.required_skills and not result.preferred_skills:
        result.warnings.append(
            "Rule-based scanning found no recognized skills in this JD. The curated skill "
            "list may not cover this role's terminology -- results may be incomplete. "
            "Enable Gemini for deeper, non-keyword-based understanding."
        )

    if not buckets["required"] and not buckets["preferred"]:
        result.warnings.append(
            "No 'Requirements'/'Preferred' style section headers were found, so the whole JD "
            "was scanned as one block (minus recognized boilerplate). Results may be less precise "
            "than with clearly labeled JD sections."
        )

    return result


def extract_jd(jd_text: str, gemini_client: GeminiClient, normalizer: SkillNormalizer) -> JDExtractionResult:
    """
    Single entry point. Tries AI extraction first if available, falls back to
    rule-based extraction on any failure. Never raises.
    """
    if not jd_text or not jd_text.strip():
        result = JDExtractionResult(ok=False, mode="failed")
        result.warnings.append("No job description text was provided.")
        return result

    if gemini_client.available:
        ai_result = _extract_with_ai(jd_text, gemini_client)
        if ai_result.ok:
            return ai_result
        # AI path failed -- fall back, but keep the AI failure reason visible to the user
        fallback = _extract_rule_based(jd_text, normalizer)
        fallback.warnings = ai_result.warnings + fallback.warnings
        return fallback
    else:
        result = _extract_rule_based(jd_text, normalizer)
        result.warnings.insert(0, gemini_client.disabled_reason)
        return result
