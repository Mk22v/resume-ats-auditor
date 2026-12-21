"""Explicit opt-in, redacted inputs and safe provider errors."""

import json
import os
import re
from dataclasses import dataclass

LIMIT = 12_000
DEFAULT_MODEL = "gemini-3.5-flash-lite"


def redact(text: str) -> str:
    """Best effort only. The editable preview is the final boundary."""
    text = re.sub(r"https?://\S+|www\.\S+|\S+@\S+\.\S+", "[contact]", text, flags=re.IGNORECASE)
    return re.sub(r"(?<!\w)\+?\d[\d ().-]{7,}\d(?!\w)", "[phone]", text)


@dataclass
class GeminiResult:
    ok: bool
    data: object = None
    message: str = ""


class GeminiClient:
    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.model_name = model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
        self._client = None
        self.disabled_reason = "Rules only."
        if api_key and api_key.strip():
            try:
                from google import genai

                self._client = genai.Client(
                    api_key=api_key.strip(), http_options={"timeout": 30000}
                )
            except Exception:
                self.disabled_reason = "Could not start Gemini. Using rules."

    @property
    def available(self):
        return self._client is not None

    def generate_json(self, prompt: str) -> GeminiResult:
        if not self.available:
            return GeminiResult(False, message=self.disabled_reason)
        try:
            response = self._client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config={"response_mime_type": "application/json"},
            )
            return GeminiResult(True, json.loads(response.text or ""))
        except (ValueError, TypeError):
            return GeminiResult(False, message="Invalid Gemini response. Using rules.")
        except Exception as exc:
            reason = {
                401: "Check your API key.",
                403: "Check Gemini access.",
                404: "Check the configured model.",
                429: "Gemini rate limit reached.",
            }.get(getattr(exc, "code", None), "Gemini request failed or timed out.")
            return GeminiResult(False, message=reason + " Using rules.")

    def close(self):
        if self.available:
            self._client.close()


def string_list(data, key):
    if (
        not isinstance(data, dict)
        or not isinstance(data.get(key), list)
        or len(data[key]) > 200
        or any(not isinstance(x, str) or not x.strip() for x in data[key])
    ):
        raise ValueError("Invalid list in extraction")
    return [item.strip() for item in data[key]]
