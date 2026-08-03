"""
Turns raw resume text into a structured skill/experience profile:
    { skills[], experience_bullets[] }

Same two-path pattern as jd_extractor.py: Gemini primary, rule-based fallback,
never raises, always tells the user which path ran.
"""

from dataclasses import dataclass, field
from typing import List, Set
import re

from .gemini_client import GeminiClient
from .skill_normalizer import SkillNormalizer


@dataclass
class ResumeExtractionResult:
    ok: bool
    mode: str = ""  # "ai" | "rule_based" | "failed"
    skills: Set[str] = field(default_factory=set)
    experience_bullets: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


_AI_PROMPT_TEMPLATE = """You are analyzing a resume for an ATS-style matching tool.

Read the resume text below and extract ONLY the following as strict JSON
(no markdown, no commentary, just the JSON object):

{{
  "skills": ["list", "of", "technical", "and", "professional", "skills", "mentioned", "anywhere", "in", "the", "resume"],
  "experience_bullets": ["each", "individual", "bullet", "point", "or", "achievement", "line", "from", "the", "experience", "section", "max", "20", "items"]
}}

Rules:
- Include skills mentioned in a dedicated skills section AND skills implied by project/experience bullets.
- Keep skill names short (e.g. "Kubernetes", not "used Kubernetes for deployment").
- experience_bullets should be the actual bullet text, lightly trimmed, not summarized.

Resume text:
---
{resume_text}
---
"""


def _extract_with_ai(resume_text: str, client: GeminiClient) -> ResumeExtractionResult:
    prompt = _AI_PROMPT_TEMPLATE.format(resume_text=resume_text[:12000])
    gemini_result = client.generate_json(prompt)

    if not gemini_result.ok:
        result = ResumeExtractionResult(ok=False, mode="failed")
        result.warnings.append(gemini_result.message)
        return result

    data = gemini_result.data
    if not isinstance(data, dict):
        result = ResumeExtractionResult(ok=False, mode="failed")
        result.warnings.append("Gemini's response wasn't in the expected format. Falling back to rule-based analysis.")
        return result

    try:
        result = ResumeExtractionResult(
            ok=True,
            mode="ai",
            skills={str(s).strip() for s in data.get("skills", []) if str(s).strip()},
            experience_bullets=[str(s).strip() for s in data.get("experience_bullets", []) if str(s).strip()],
        )
        if not result.skills:
            result.warnings.append(
                "Gemini didn't find any specific skills in this resume. Double-check that your "
                "skills and experience are clearly written out as text (not embedded in images)."
            )
        return result
    except Exception as e:  # noqa: BLE001
        result = ResumeExtractionResult(ok=False, mode="failed")
        result.warnings.append(f"Gemini's response had an unexpected shape ({e.__class__.__name__}). Falling back to rule-based analysis.")
        return result


def _extract_rule_based(resume_text: str, normalizer: SkillNormalizer) -> ResumeExtractionResult:
    result = ResumeExtractionResult(ok=True, mode="rule_based")

    if not resume_text or not resume_text.strip():
        result.ok = False
        result.warnings.append("No resume text was provided.")
        return result

    result.skills = normalizer.scan_text_for_skills(resume_text)

    # crude bullet extraction: lines starting with common bullet markers, or
    # short-ish lines that look like achievement statements
    bullets = []
    for line in resume_text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped[0] in "•-*▪●" or re.match(r"^\d+[.)]\s", stripped):
            bullets.append(stripped.lstrip("•-*▪● ").strip())
    result.experience_bullets = bullets[:20]

    if not result.skills:
        result.warnings.append(
            "Rule-based scanning found no recognized skills in this resume. The curated skill "
            "list may not cover your specific stack -- results may be incomplete. "
            "Enable Gemini for deeper, non-keyword-based understanding."
        )

    return result


def extract_resume(resume_text: str, gemini_client: GeminiClient, normalizer: SkillNormalizer) -> ResumeExtractionResult:
    """
    Single entry point. Tries AI extraction first if available, falls back to
    rule-based extraction on any failure. Never raises.
    """
    if not resume_text or not resume_text.strip():
        result = ResumeExtractionResult(ok=False, mode="failed")
        result.warnings.append("No resume text was provided.")
        return result

    if gemini_client.available:
        ai_result = _extract_with_ai(resume_text, gemini_client)
        if ai_result.ok:
            return ai_result
        fallback = _extract_rule_based(resume_text, normalizer)
        fallback.warnings = ai_result.warnings + fallback.warnings
        return fallback
    else:
        result = _extract_rule_based(resume_text, normalizer)
        result.warnings.insert(0, gemini_client.disabled_reason)
        return result
