"""Compose independent audit stages and explain the evidence behind a match."""

from dataclasses import dataclass

from .content_quality import ContentQualityResult, analyze_content_quality, quantified
from .jd_extractor import JDExtractionResult, extract_jd
from .resume_extractor import ResumeExtractionResult, achievements, extract_resume
from .resume_parser import ParseResult
from .scorer import score_match
from .skill_normalizer import related


@dataclass
class Report:
    parsed: ParseResult
    job: JDExtractionResult
    resume: ResumeExtractionResult
    quality: ContentQualityResult
    job_text: str
    cv_text: str

    def comparison(self, required, preferred, skills, normalizer):
        preferred = preferred - required
        match = score_match(required, preferred, skills)
        job_lines = normalizer.evidence(self.job_text, required | preferred)
        resume_lines = normalizer.evidence(self.cv_text, skills)
        rows = []
        for name in sorted(required) + sorted(preferred):
            found = name in skills
            related_names = related(name, skills)
            reason = "No match"
            if found:
                reason = (
                    "Direct or alias match" if name in self.resume.skills else "Confirmed manually"
                )
            elif related_names:
                reason = "Related only · " + ", ".join(related_names)
            rows.append(
                {
                    "Priority": "Required" if name in required else "Preferred",
                    "Skill": name,
                    "Job wording": self.job.evidence.get(
                        name, job_lines.get(name, "Entered manually")
                    ),
                    "Résumé evidence": resume_lines.get(name, "No supporting line found")
                    if found
                    else "No supporting line found",
                    "Decision": reason,
                }
            )
        return match, rows

    def suggestions(self, match):
        tips = [
            issue.message for issue in self.parsed.issues if issue.severity in ("error", "warning")
        ]
        if match.required_missing:
            tips.append(
                "If accurate, show where you used " + ", ".join(match.required_missing[:3]) + "."
            )
        if self.quality.weak_phrase_hits:
            tips.append(
                "Replace vague phrasing with your specific contribution. "
                + self.quality.weak_phrase_hits[0]
            )
        for line in self.resume.experience_bullets:
            if not quantified(line):
                tips.append(f"What changed? Add an outcome or scale you can verify for “{line}”")
                break
        if not self.resume.experience_bullets:
            tips.append(
                "Use separate bullets under Experience or Projects so achievements can be reviewed."
            )
        if self.quality.total_bullets_analyzed and not self.quality.bullets_with_action_verbs:
            tips.append("Start an achievement with a specific action verb.")
        return tips[:3]


def run_audit(parsed, job_text, cv_text, client, normalizer):
    # Writing feedback always uses original source lines, never generated text.
    bullets = achievements(parsed.raw_text)
    quality = analyze_content_quality(bullets)
    try:
        job = extract_jd(job_text, client, normalizer)
    except Exception:
        job = JDExtractionResult(
            False, warnings=["Job extraction failed. Enter requirements manually."]
        )
    try:
        resume = extract_resume(cv_text, client, normalizer)
    except Exception:
        resume = ResumeExtractionResult(
            False, warnings=["Skill extraction failed. Enter skills manually."]
        )
    resume.experience_bullets = bullets
    return Report(parsed, job, resume, quality, job_text, cv_text)
