"""
Content-quality checks, independent of any specific JD: does this resume read
like a strong, quantified, active-voice resume, or a vague/passive one?

Fully offline, rule-based -- no external dependency, so this layer never
degrades regardless of API availability.
"""

from dataclasses import dataclass, field
from typing import List
import re

STRONG_ACTION_VERBS = {
    "led", "built", "developed", "designed", "implemented", "created", "launched",
    "improved", "increased", "reduced", "optimized", "automated", "architected",
    "managed", "delivered", "drove", "spearheaded", "streamlined", "scaled",
    "engineered", "deployed", "resolved", "mentored", "coordinated", "analyzed",
    "achieved", "accelerated", "reduced", "generated", "negotiated", "established",
}

WEAK_PHRASES = [
    "responsible for", "worked on", "helped with", "involved in", "assisted with",
    "duties included", "in charge of", "tasked with",
]

QUANTIFICATION_PATTERN = re.compile(r"(\d+(\.\d+)?\s?%|\$\s?\d+|\b\d+[kKmMbB]?\+?\b)")


@dataclass
class ContentQualityResult:
    ok: bool
    total_bullets_analyzed: int = 0
    bullets_with_action_verbs: int = 0
    bullets_with_quantification: int = 0
    weak_phrase_hits: List[str] = field(default_factory=list)
    quality_score: int = 0  # 0-100
    tips: List[str] = field(default_factory=list)


def analyze_content_quality(bullets: List[str]) -> ContentQualityResult:
    """Never raises -- worst case returns a neutral/empty result with a tip."""
    try:
        if not bullets:
            return ContentQualityResult(
                ok=True,
                tips=["No individual bullet points were detected to analyze. "
                      "Make sure achievements are written as separate bulleted lines."]
            )

        total = len(bullets)
        verb_hits = 0
        quant_hits = 0
        weak_hits = []

        for bullet in bullets:
            low = bullet.lower().strip()
            first_word = low.split(" ")[0].strip(".,;:") if low else ""
            # allow a leading bullet char already stripped upstream; also check
            # first meaningful word for a strong verb
            if first_word in STRONG_ACTION_VERBS:
                verb_hits += 1

            if QUANTIFICATION_PATTERN.search(bullet):
                quant_hits += 1

            for phrase in WEAK_PHRASES:
                if phrase in low:
                    weak_hits.append(f'"{phrase}" in: "{bullet[:70]}{"..." if len(bullet) > 70 else ""}"')

        verb_ratio = verb_hits / total if total else 0
        quant_ratio = quant_hits / total if total else 0
        weak_penalty = min(30, len(weak_hits) * 5)

        score = round((verb_ratio * 50) + (quant_ratio * 50)) - weak_penalty
        score = max(0, min(100, score))

        tips = []
        if verb_ratio < 0.5:
            tips.append(
                f"Only {verb_hits}/{total} bullets start with a strong action verb "
                "(e.g. Led, Built, Improved). Rewriting bullets to start with an action verb "
                "reads stronger to both ATS and human reviewers."
            )
        if quant_ratio < 0.3:
            tips.append(
                f"Only {quant_hits}/{total} bullets include a number, percentage, or metric. "
                "Quantified achievements (e.g. 'reduced load time by 40%') are one of the "
                "strongest signals of impact."
            )
        if weak_hits:
            tips.append(
                f"Found {len(weak_hits)} instance(s) of vague phrasing like 'responsible for' or "
                "'worked on' -- replace with a specific action verb and outcome."
            )
        if not tips:
            tips.append("Bullet quality looks strong -- good use of action verbs and quantified impact.")

        return ContentQualityResult(
            ok=True,
            total_bullets_analyzed=total,
            bullets_with_action_verbs=verb_hits,
            bullets_with_quantification=quant_hits,
            weak_phrase_hits=weak_hits[:10],
            quality_score=score,
            tips=tips,
        )

    except Exception as e:  # noqa: BLE001 - this layer must never crash the app
        return ContentQualityResult(
            ok=False,
            tips=[f"Content quality analysis hit an unexpected error ({e.__class__.__name__}) and was skipped."]
        )
