"""
Skill normalization: maps spelling/naming variants ("JS", "js", "javascript")
to one canonical skill name, so matching doesn't fail on cosmetic differences.

This is the bridge-the-vocabulary-gap layer that plain keyword matching lacks.
"""

from dataclasses import dataclass
from typing import Dict, List, Set
import json
import os
import re


DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "skill_synonyms.json")


@dataclass
class SkillNormalizerLoadResult:
    ok: bool
    message: str = ""


class SkillNormalizer:
    def __init__(self, data_path: str = DATA_PATH):
        self.alias_to_canonical: Dict[str, str] = {}
        self.canonical_skills: List[str] = []
        self.load_status = SkillNormalizerLoadResult(ok=False)
        self._load(data_path)

    def _load(self, path: str) -> None:
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            for canonical, aliases in raw.items():
                self.canonical_skills.append(canonical)
                for alias in aliases:
                    self.alias_to_canonical[alias.lower().strip()] = canonical
            self.load_status = SkillNormalizerLoadResult(ok=True, message=f"Loaded {len(self.canonical_skills)} skill groups.")
        except FileNotFoundError:
            self.load_status = SkillNormalizerLoadResult(
                ok=False,
                message="Skill synonym data file missing -- normalization will use exact-text matching only, no synonym bridging."
            )
        except json.JSONDecodeError as e:
            self.load_status = SkillNormalizerLoadResult(
                ok=False,
                message=f"Skill synonym data file is malformed ({e}) -- normalization will use exact-text matching only."
            )
        except Exception as e:  # noqa: BLE001
            self.load_status = SkillNormalizerLoadResult(
                ok=False,
                message=f"Couldn't load skill synonyms ({e.__class__.__name__}) -- using exact-text matching only."
            )

    def normalize(self, raw_skill: str) -> str:
        """Return the canonical form of a skill string, or the cleaned original if unknown."""
        if not raw_skill:
            return ""
        cleaned = raw_skill.lower().strip().strip(".,;:")
        return self.alias_to_canonical.get(cleaned, cleaned)

    def normalize_set(self, raw_skills: List[str]) -> Set[str]:
        return {self.normalize(s) for s in raw_skills if s and s.strip()}

    def scan_text_for_skills(self, text: str) -> Set[str]:
        """
        Best-effort: scan free text for any known alias appearing as a whole
        word/phrase, and return the set of canonical skills found. Used as the
        offline fallback when structured extraction (LLM) isn't available.
        """
        if not text:
            return set()
        lower = " " + re.sub(r"\s+", " ", text.lower()) + " "
        found = set()
        for alias, canonical in self.alias_to_canonical.items():
            pattern = r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])"
            if re.search(pattern, lower):
                found.add(canonical)
        return found
