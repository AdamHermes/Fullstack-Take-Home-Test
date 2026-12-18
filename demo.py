import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from openai import APIError, OpenAI


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask the OptiBot demo a question using File Search.")
    parser.add_argument("question", nargs="?", default="How do I add a YouTube video?")
    args = parser.parse_args()
    load_dotenv()
    api_key = os.getenv("API_KEY")
    store_id = os.getenv("OPENAI_VECTOR_STORE_ID")
    if not api_key or not store_id:
        parser.error("set API_KEY and OPENAI_VECTOR_STORE_ID in the environment or .env")

    instructions = Path(__file__).with_name("system-prompt.txt").read_text(encoding="utf-8").strip()
    try:
        with OpenAI(api_key=api_key) as client:
            answer = client.responses.create(
                model=os.getenv("OPENAI_MODEL", "gpt-5.4-mini"),
                instructions=instructions,
                input=args.question,
                tools=[{"type": "file_search", "vector_store_ids": [store_id]}],
                tool_choice={"type": "file_search"},
                store=False,
            )
    except APIError as exc:
        parser.exit(1, f"OpenAI request failed ({type(exc).__name__}, status={getattr(exc, 'status_code', None)})\n")
    if not answer.output_text:
        parser.exit(1, "No answer was returned. Check that the vector store contains indexed articles.\n")
    print(answer.output_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
