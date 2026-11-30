import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

import requests

DEFAULT_TAG_SYSTEM_PROMPT = (
    "Generate concise topical tags for blog posts. "
    "Return JSON only with key 'tags' containing a list of strings. "
    "Do not include # symbols."
)

DEFAULT_TAG_USER_TEMPLATE = (
    "Create exactly {{tag_count}} tags for this post text. "
    "Use lowercase words or short phrases (1-3 words each). "
    "Return only JSON in this shape: {\"tags\": [\"tag1\", \"tag2\", \"tag3\"]}.\\n\\n"
    "Post:\n{{post_text}}"
)

DEFAULT_SEO_SYSTEM_PROMPT = (
    "You generate SEO metadata for WordPress posts. "
    "Return JSON only with keys 'seo_title' and 'seo_description'."
)

DEFAULT_SEO_USER_TEMPLATE = (
    "Generate SEO title and SEO description for this post text. "
    "Requirements: SEO title up to {{seo_title_max_len}} chars, "
    "SEO description up to {{seo_description_max_len}} chars. "
    "Return only JSON in this shape: "
    "{\"seo_title\": \"...\", \"seo_description\": \"...\"}.\\n\\n"
    "Post title: {{post_title}}\\n\\n"
    "Post text:\n{{post_text}}"
)


@dataclass(frozen=True)
class MetadataConfig:
    llm_api_key: str
    llm_api_base: str
    llm_model: str
    llm_fallback_models: tuple[str, ...]
    tag_prompt_file: Path
    seo_prompt_file: Path
    tags_per_post: int
    seo_title_max_len: int
    seo_description_max_len: int

    @classmethod
    def from_env(cls, base_dir: Path) -> "MetadataConfig":
        fallback_raw = os.environ.get(
            "LLM_FALLBACK_MODELS",
            "google/gemma-4-31b-it:free,baidu/ernie-5.5-flash-preview:free,openrouter/free",
        )
        fallback_models = tuple(
            model.strip()
            for model in fallback_raw.split(",")
            if model.strip()
        )

        return cls(
            llm_api_key=os.environ.get("LLM_API_KEY", ""),
            llm_api_base=os.environ.get("LLM_API_BASE", "http://localhost:11434/v1"),
            llm_model=os.environ.get("LLM_MODEL", "qwen2.5:14b"),
            llm_fallback_models=fallback_models,
            tag_prompt_file=Path(
                os.environ.get(
                    "TAG_PROMPT_FILE",
                    base_dir / "prompts/tag_generation_prompt.json",
                )
            ),
            seo_prompt_file=Path(
                os.environ.get(
                    "SEO_PROMPT_FILE",
                    base_dir / "prompts/seo_generation_prompt.json",
                )
            ),
            tags_per_post=int(os.environ.get("WP_TAGS_PER_POST", "3")),
            seo_title_max_len=int(os.environ.get("SEO_TITLE_MAX_LEN", "60")),
            seo_description_max_len=int(os.environ.get("SEO_DESCRIPTION_MAX_LEN", "160")),
        )


def derive_title(text: str) -> str:
    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    return paragraphs[0][:200] if paragraphs else "Untitled"


def normalize_tag(raw: str) -> str:
    cleaned = raw.strip().lower().replace("_", " ").replace("-", " ")
    cleaned = re.sub(r"[^\w\s]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def load_prompt_config(prompt_file: Path, default_system: str, default_user_template: str) -> tuple[str, str]:
    try:
        with prompt_file.open("r", encoding="utf-8") as file_handle:
            config = json.load(file_handle)
    except Exception as exc:
        print(f"Warning: could not read prompt file '{prompt_file}': {exc}")
        return default_system, default_user_template

    system_prompt = str(config.get("system", "")).strip() or default_system
    user_template = str(config.get("user_template", "")).strip() or default_user_template
    return system_prompt, user_template


class MetadataGenerator:
    def __init__(self, config: MetadataConfig) -> None:
        self.config = config

    @staticmethod
    def _truncate(text: str, max_len: int = 400) -> str:
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) <= max_len:
            return text
        return text[: max_len - 3] + "..."

    @staticmethod
    def _extract_json_object(raw: str) -> dict | None:
        # Some models wrap JSON in markdown fences or extra prose. Try to salvage first object.
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?", "", cleaned, flags=re.IGNORECASE).strip()
            cleaned = re.sub(r"```$", "", cleaned).strip()

        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            return None

        try:
            return json.loads(match.group(0))
        except Exception:
            return None

    def _call_llm_json(self, system_prompt: str, user_prompt: str) -> dict | None:
        api_key = self.config.llm_api_key
        if not api_key and self.config.llm_api_base.startswith("http://localhost:11434"):
            # Ollama ignores Authorization value but some OpenAI-compatible clients still expect it.
            api_key = "local-anything"
        if not api_key:
            print("Error: LLM_API_KEY is missing in env")
            return None

        llm_url = f"{self.config.llm_api_base.rstrip('/')}/chat/completions"
        models_to_try = [self.config.llm_model, *self.config.llm_fallback_models]
        unique_models: list[str] = []
        seen: set[str] = set()

        for model in models_to_try:
            if model in seen:
                continue
            seen.add(model)
            unique_models.append(model)

        for idx, model in enumerate(unique_models):
            print(f"Info: trying LLM model '{model}'")

            payload = {
                "model": model,
                "temperature": 0.2,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }

            response = requests.post(
                llm_url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=60,
            )

            if not response.ok:
                error_text = response.text
                status = response.status_code
                is_retryable_model_issue = (
                    status == 429
                    or "rate-limited" in error_text.lower()
                    or "unavailable for free" in error_text.lower()
                )

                if is_retryable_model_issue and idx < len(unique_models) - 1:
                    print(
                        f"Warning: model '{model}' unavailable/rate-limited (status={status}). "
                        "Trying fallback model."
                    )
                    continue

                print(f"Error: LLM call failed for model '{model}' (status={status})")
                print(f"Error details: {self._truncate(error_text, 800)}")
                return None

            try:
                payload_json = response.json()
                content_text = payload_json["choices"][0]["message"]["content"]
                if not isinstance(content_text, str):
                    content_text = str(content_text)

                try:
                    parsed = json.loads(content_text)
                    if model != self.config.llm_model:
                        print(f"Info: using fallback model '{model}'")
                    return parsed
                except json.JSONDecodeError:
                    extracted = self._extract_json_object(content_text)
                    if extracted is not None:
                        if model != self.config.llm_model:
                            print(f"Info: using fallback model '{model}'")
                        print(
                            f"Warning: model '{model}' returned non-JSON wrapper; "
                            "successfully extracted JSON object."
                        )
                        return extracted

                    print(
                        "Error: could not parse LLM JSON response "
                        f"for model '{model}'. Content snippet: "
                        f"{self._truncate(content_text, 600)}"
                    )

                    if idx < len(unique_models) - 1:
                        print(
                            f"Warning: trying fallback model after parse failure for '{model}'."
                        )
                        continue

                    return None

            except Exception as exc:
                print(
                    "Error: unexpected response format "
                    f"for model '{model}': {exc}. "
                    f"Raw body snippet: {self._truncate(response.text, 600)}"
                )
                if idx < len(unique_models) - 1:
                    print(
                        f"Warning: trying fallback model after malformed response from '{model}'."
                    )
                    continue
                return None

        return None

    def generate_tags(self, text: str) -> list[str]:
        system_prompt, user_template = load_prompt_config(
            self.config.tag_prompt_file,
            DEFAULT_TAG_SYSTEM_PROMPT,
            DEFAULT_TAG_USER_TEMPLATE,
        )

        user_prompt = user_template.replace("{{tag_count}}", str(self.config.tags_per_post)).replace(
            "{{post_text}}", text[:4000]
        )

        parsed = self._call_llm_json(system_prompt, user_prompt)
        if not parsed:
            return []

        raw_tags = parsed.get("tags", [])
        tags: list[str] = []
        for raw in raw_tags:
            normalized = normalize_tag(str(raw))
            if not normalized:
                continue
            if normalized not in tags:
                tags.append(normalized)
            if len(tags) >= self.config.tags_per_post:
                break
        return tags

    def generate_seo(self, post_title: str, text: str) -> tuple[str, str]:
        system_prompt, user_template = load_prompt_config(
            self.config.seo_prompt_file,
            DEFAULT_SEO_SYSTEM_PROMPT,
            DEFAULT_SEO_USER_TEMPLATE,
        )

        user_prompt = (
            user_template.replace("{{seo_title_max_len}}", str(self.config.seo_title_max_len))
            .replace("{{seo_description_max_len}}", str(self.config.seo_description_max_len))
            .replace("{{post_title}}", post_title)
            .replace("{{post_text}}", text[:5000])
        )

        parsed = self._call_llm_json(system_prompt, user_prompt)
        if not parsed:
            fallback_description = re.sub(r"\s+", " ", text).strip()[: self.config.seo_description_max_len]
            return post_title[: self.config.seo_title_max_len], fallback_description

        seo_title = str(parsed.get("seo_title", "")).strip()[: self.config.seo_title_max_len]
        seo_description = str(parsed.get("seo_description", "")).strip()[: self.config.seo_description_max_len]

        if not seo_title:
            seo_title = post_title[: self.config.seo_title_max_len]
        if not seo_description:
            seo_description = re.sub(r"\s+", " ", text).strip()[: self.config.seo_description_max_len]

        return seo_title, seo_description
