import argparse
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai._interactions import APIError
from google.genai.interactions import FileCitation, Interaction


DEFAULT_MODEL = "gemini-3.5-flash-lite"
ARTICLE_BASE = "https://support.optisigns.com/hc/en-us/articles/"
ABSTENTION = "I couldn't verify an answer in the uploaded support articles."
ANSWER_FORMAT = {
    "type": "text",
    "mime_type": "application/json",
    "schema": {
        "type": "object",
        "properties": {
            "answer": {
                "type": ["string", "null"],
                "description": (
                    "The concise answer in Markdown, only if the retrieved support articles "
                    "directly answer the question about the requested feature or workflow. If "
                    "the articles only describe related features or lack the requested information, "
                    "return null. Do not list alternatives or speculate in that case."
                ),
            },
        },
        "required": ["answer"],
    },
}


def _article_url(annotation: FileCitation) -> str | None:
    metadata = annotation.custom_metadata or {}
    url = metadata.get("article_url")
    if isinstance(url, str) and re.fullmatch(rf"{re.escape(ARTICLE_BASE)}[0-9]+(?:-\S+)?", url):
        return url

    article_id = metadata.get("article_id", "")
    if isinstance(article_id, str) and re.fullmatch(r"[0-9]+", article_id):
        return ARTICLE_BASE + article_id

    match = re.fullmatch(r"([0-9]+)(?:-[a-z0-9-]+)?\.md", annotation.file_name or "")
    return ARTICLE_BASE + match[1] if match else None


def format_answer(interaction: Interaction) -> str:
    final_step = next((step for step in reversed(interaction.steps or []) if step.type == "model_output"), None)
    if final_step is None:
        return ABSTENTION

    sources: dict[str, None] = {}
    text_blocks: list[str] = []
    for block in final_step.content or []:
        if block.type != "text":
            continue
        text_blocks.append(block.text)
        for annotation in block.annotations or []:
            if annotation.type == "file_citation":
                url = _article_url(annotation)
                if url:
                    sources[url] = None

    try:
        payload = json.loads("\n".join(text_blocks))
    except json.JSONDecodeError:
        return ABSTENTION
    text = payload.get("answer") if isinstance(payload, dict) else None
    if not isinstance(text, str):
        return ABSTENTION

    # Gemini can put its written citations on the same line as the answer.
    answer = re.sub(r"(?i)[ \t]*(?:\*\*)?article url:.*", "", text).strip()
    if not answer or not sources:
        return ABSTENTION

    citation_lines = "\n".join(f"Article URL: {url}" for url in list(sources)[:3])
    return f"{answer}\n\n{citation_lines}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask the OptiBot demo a question using File Search.")
    parser.add_argument("question", nargs="?", default="How do I add a YouTube video?")
    args = parser.parse_args()
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY")
    store_name = os.getenv("GEMINI_FILE_SEARCH_STORE")
    if not api_key or api_key.startswith("sk-"):
        parser.error("set GEMINI_API_KEY to your Google AI Studio key in the environment or .env")
    if not store_name or not store_name.startswith("fileSearchStores/"):
        parser.error("set GEMINI_FILE_SEARCH_STORE to the resource name from main.py --create-store")

    instructions = Path(__file__).with_name("system-prompt.txt").read_text(encoding="utf-8")
    # Keep the SDK retry budget below the evaluator's 90-second process timeout.
    http_options = types.HttpOptions(
        api_version="v1beta",
        timeout=30_000,
        retry_options=types.HttpRetryOptions(attempts=2, initial_delay=1.0, max_delay=2.0),
    )
    try:
        with genai.Client(
            api_key=api_key,
            vertexai=False,
            http_options=http_options,
        ) as client:
            interaction = client.interactions.create(
                model=os.getenv("GEMINI_MODEL", DEFAULT_MODEL),
                system_instruction=instructions,
                input=args.question,
                tools=[{"type": "file_search", "file_search_store_names": [store_name]}],
                response_format=ANSWER_FORMAT,
                store=False,
                extra_headers={"Api-Revision": "2026-05-20"},
            )
    except APIError as exc:
        status = getattr(exc, "status_code", None)
        parser.exit(1, f"Gemini request failed ({type(exc).__name__}, status={status})\n")
    print(format_answer(interaction))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
