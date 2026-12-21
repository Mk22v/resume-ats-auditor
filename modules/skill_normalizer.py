"""Canonical aliases and the source lines behind them."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "skill_synonyms.json"

# Related experience is useful context but does not earn match credit.
FAMILIES = (
    {"sql", "t-sql", "mysql", "postgresql", "sqlite"},
    {"aws", "amazon web services", "s3", "ec2"},
    {"nosql", "mongodb", "dynamodb", "cassandra"},
    {"docker", "containerization"},
    {"c#", ".net"},
    {"git", "version control"},
    {"terraform", "infrastructure as code"},
    {"angular", "angularjs"},
    {"ci/cd", "continuous integration", "continuous delivery", "continuous deployment"},
    {"agile", "scrum", "kanban"},
    {"spring", "spring boot"},
)


def related(skill: str, present: set[str]) -> list[str]:
    return sorted(
        {item for group in FAMILIES if skill in group for item in group & present if item != skill}
    )


@dataclass
class SkillNormalizerLoadResult:
    ok: bool
    message: str


def _tokens(value):
    return " ".join(value.casefold().split())


def _pattern(names):
    # A single pass consumes the longest whole alias first, including React.js.
    choices = "|".join(
        re.escape(n).replace(r"\ ", r"\s+") for n in sorted(names, key=lambda n: (-len(n), n))
    )
    return re.compile(r"(?<![\w])(?:" + choices + r")(?![\w])", re.IGNORECASE)


class SkillNormalizer:
    def __init__(self, data_path=DATA_PATH):
        self.alias_to_canonical = {}
        self.pattern = None
        try:
            raw = json.loads(Path(data_path).read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not raw:
                raise ValueError
            for name, variants in raw.items():
                if not isinstance(variants, list):
                    raise ValueError
                for value in [name, *variants]:
                    if not isinstance(value, str) or not value.strip():
                        raise ValueError
                    key = _tokens(value)
                    if self.alias_to_canonical.setdefault(key, name) != name:
                        raise ValueError
            self.pattern = _pattern(self.alias_to_canonical)
            self.load_status = SkillNormalizerLoadResult(True, f"Loaded {len(raw)} skills.")
        except (OSError, ValueError):
            self.alias_to_canonical.clear()
            self.load_status = SkillNormalizerLoadResult(
                False, "Skill dictionary unavailable. Review or enter skills manually."
            )

    def normalize(self, skill: str) -> str:
        cleaned = _tokens(skill).strip(",;: ").rstrip(".")
        return self.alias_to_canonical.get(cleaned, cleaned)

    def normalize_set(self, skills) -> set[str]:
        return {name for skill in skills if (name := self.normalize(skill))}

    def evidence(self, text: str, extra=()) -> dict[str, str]:
        """First exact source line per skill. Allow literal, previously unknown terms."""
        unknown = self.normalize_set(extra) - set(self.alias_to_canonical)
        pattern = _pattern(set(self.alias_to_canonical) | unknown) if unknown else self.pattern
        found = {}
        if pattern:
            for line in text.splitlines():
                for match in pattern.finditer(line):
                    found.setdefault(self.normalize(match.group()), line.strip())
        return found

    def scan_text_for_skills(self, text: str) -> set[str]:
        return set(self.evidence(text))
