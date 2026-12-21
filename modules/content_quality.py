"""
Content-quality checks, independent of any specific JD: does this resume read
like a strong, quantified, active-voice resume, or a vague/passive one?

Fully offline, rule-based -- no external dependency, so this layer never
degrades regardless of API availability.
"""

import re
from dataclasses import dataclass, field

STRONG_ACTION_VERBS = {
    "led",
    "built",
    "developed",
    "designed",
    "implemented",
    "created",
    "launched",
    "improved",
    "increased",
    "reduced",
    "optimized",
    "automated",
    "architected",
    "managed",
    "delivered",
    "drove",
    "spearheaded",
    "streamlined",
    "scaled",
    "engineered",
    "deployed",
    "resolved",
    "mentored",
    "coordinated",
    "analyzed",
    "achieved",
    "accelerated",
    "generated",
    "negotiated",
    "established",
}

WEAK_PHRASES = [
    "responsible for",
    "worked on",
    "helped with",
    "involved in",
    "assisted with",
    "duties included",
    "in charge of",
    "tasked with",
]

MEASURE = re.compile(
    r"[$€£]\s?\d|\b\d+(?:[.,]\d+)?\s*(?:%|[kmb]\b|ms\b|seconds?\b|hours?\b|days?\b|x\b|"
    r"users?\b|projects?\b|requests?\b|teams?\b|clients?\b|services?\b|people\b|engineers?\b|"
    r"customers?\b|records?\b|transactions?\b|pages?\b|tests?\b|reports?\b|workflows?\b|apps?\b)",
    re.IGNORECASE,
)


def quantified(bullet):
    cleaned = re.sub(r"^\s*(?:\d+[.)]|[•▪●*-])\s+", "", bullet)
    cleaned = re.sub(
        r"\b(?:19|20)\d{2}\b(?!\s*%)|\bv(?:ersion\s*)?\d+(?:\.\d+)*\b",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return bool(MEASURE.search(cleaned))


@dataclass
class ContentQualityResult:
    ok: bool
    total_bullets_analyzed: int = 0
    bullets_with_action_verbs: int = 0
    bullets_with_quantification: int = 0
    weak_phrase_hits: list[str] = field(default_factory=list)
    quality_score: int | None = None  # 0-100
    tips: list[str] = field(default_factory=list)


def analyze_content_quality(bullets: list[str]) -> ContentQualityResult:
    """Never raises -- worst case returns a neutral/empty result with a tip."""
    try:
        if not bullets:
            return ContentQualityResult(
                ok=True,
                tips=[
                    "No individual bullet points were detected to analyze. "
                    "Make sure achievements are written as separate bulleted lines."
                ],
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

            if quantified(bullet):
                quant_hits += 1

            for phrase in WEAK_PHRASES:
                if phrase in low:
                    weak_hits.append(
                        f'"{phrase}" in: "{bullet[:70]}{"..." if len(bullet) > 70 else ""}"'
                    )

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
                "can make the action clearer."
            )
        if quant_ratio < 0.3:
            tips.append(
                f"{quant_hits}/{total} bullets include a measurable result or scale. Describe what changed and quantify only what you can verify."
            )
        if weak_hits:
            tips.append(
                f"Found {len(weak_hits)} instance(s) of vague phrasing like 'responsible for' or "
                "'worked on' -- replace with a specific action verb and outcome."
            )
        if not tips:
            tips.append(
                "Bullet quality looks strong -- good use of action verbs and quantified impact."
            )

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
            tips=[
                f"Content quality analysis hit an unexpected error ({e.__class__.__name__}) and was skipped."
            ],
        )
