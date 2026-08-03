"""
Combines JD-extraction output + resume-extraction output into a weighted
match score. This is the piece that replaces "count every shared word" with
"required skills matter a lot, preferred skills matter a little, boilerplate
doesn't count at all."
"""

from dataclasses import dataclass, field
from typing import List, Set

REQUIRED_WEIGHT = 0.75
PREFERRED_WEIGHT = 0.25


@dataclass
class MatchResult:
    ok: bool
    overall_match_score: int = 0  # 0-100
    required_matched: List[str] = field(default_factory=list)
    required_missing: List[str] = field(default_factory=list)
    preferred_matched: List[str] = field(default_factory=list)
    preferred_missing: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


def score_match(
    required_skills: Set[str],
    preferred_skills: Set[str],
    resume_skills: Set[str],
) -> MatchResult:
    """Never raises. Handles empty-set edge cases explicitly."""
    try:
        result = MatchResult(ok=True)

        required_skills = required_skills or set()
        preferred_skills = preferred_skills or set()
        resume_skills = resume_skills or set()

        if not required_skills and not preferred_skills:
            result.notes.append(
                "No required or preferred skills were identified in the job description, "
                "so a skill-match score couldn't be calculated. Double-check the JD text was pasted correctly."
            )
            result.overall_match_score = 0
            return result

        result.required_matched = sorted(required_skills & resume_skills)
        result.required_missing = sorted(required_skills - resume_skills)
        result.preferred_matched = sorted(preferred_skills & resume_skills)
        result.preferred_missing = sorted(preferred_skills - resume_skills)

        required_coverage = (
            len(result.required_matched) / len(required_skills) if required_skills else 1.0
        )
        preferred_coverage = (
            len(result.preferred_matched) / len(preferred_skills) if preferred_skills else 1.0
        )

        # If there are literally no required skills, don't let the formula
        # silently treat that as "100% required coverage" and inflate the score --
        # redistribute full weight to whichever list actually has content.
        if not required_skills:
            score = preferred_coverage * 100
        elif not preferred_skills:
            score = required_coverage * 100
        else:
            score = (required_coverage * REQUIRED_WEIGHT + preferred_coverage * PREFERRED_WEIGHT) * 100

        result.overall_match_score = round(max(0, min(100, score)))

        if result.required_missing:
            result.notes.append(
                f"Missing {len(result.required_missing)} required skill(s): {', '.join(result.required_missing[:8])}"
                + (" ..." if len(result.required_missing) > 8 else "")
            )
        if not result.required_missing and required_skills:
            result.notes.append("All identified required skills were found in the resume.")

        return result

    except Exception as e:  # noqa: BLE001 - defensive boundary
        return MatchResult(
            ok=False,
            notes=[f"Scoring hit an unexpected error ({e.__class__.__name__}) and couldn't complete."]
        )
