"""
Fault-tolerant wrapper around the Gemini API.

Design principle for this whole project: NOTHING in this module raises an
exception out to the caller. Every function returns a small result object
with a `.ok` flag, `.data`, and a human-readable `.message` explaining what
happened. Callers (the extractor modules) use this to decide whether to use
the AI-powered path or fall back to rule-based logic -- the user is always
told which path was used.
"""

from dataclasses import dataclass
from typing import Optional, Any
import os
import json


@dataclass
class GeminiResult:
    ok: bool
    data: Optional[Any] = None
    message: str = ""


class GeminiClient:
    """
    Thin, defensive wrapper. Safe to construct even with no API key --
    it just reports itself as unavailable rather than crashing the app.
    """

    def __init__(self, api_key: Optional[str] = None, model: str = "gemini-2.5-flash"):
        self.model_name = model
        self.available = False
        self.disabled_reason = ""
        self._client = None

        key = api_key or os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            self.disabled_reason = "No Gemini API key configured. Running in offline rule-based mode."
            return

        try:
            from google import genai  # google-genai SDK
            self._client = genai.Client(api_key=key)
            self.available = True
        except ImportError:
            self.disabled_reason = (
                "The 'google-genai' package isn't installed. Running in offline rule-based mode."
            )
        except Exception as e:  # noqa: BLE001 - intentionally broad, this is a defensive boundary
            self.disabled_reason = f"Could not initialize Gemini client ({e.__class__.__name__}). Running in offline rule-based mode."

    def generate_json(self, prompt: str) -> GeminiResult:
        """
        Ask Gemini for a JSON response and parse it defensively.
        Never raises. Always returns a GeminiResult.
        """
        if not self.available:
            return GeminiResult(ok=False, message=self.disabled_reason or "Gemini is not available.")

        try:
            response = self._client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config={
                    "response_mime_type": "application/json",
                    "temperature": 0.2,
                },
            )
            raw_text = getattr(response, "text", None)
            if not raw_text:
                return GeminiResult(ok=False, message="Gemini returned an empty response. Falling back to rule-based analysis.")

            cleaned = raw_text.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.strip("`")
                if cleaned.lower().startswith("json"):
                    cleaned = cleaned[4:]
                cleaned = cleaned.strip()

            try:
                parsed = json.loads(cleaned)
            except json.JSONDecodeError as je:
                return GeminiResult(
                    ok=False,
                    message=f"Gemini's response wasn't valid JSON ({je}). Falling back to rule-based analysis.",
                )

            return GeminiResult(ok=True, data=parsed, message="Gemini analysis succeeded.")

        except Exception as e:  # noqa: BLE001 - defensive boundary; network/quota/auth errors all land here
            reason = e.__class__.__name__
            return GeminiResult(
                ok=False,
                message=f"Gemini request failed ({reason}: {str(e)[:150]}). Falling back to rule-based analysis.",
            )
