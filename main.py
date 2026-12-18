import argparse
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from openai import APIError, OpenAI
from requests import RequestException

from vector_store import sync_articles
from zendesk_source import fetch_articles

HELP_CENTER = "https://support.optisigns.com"
LOCALE = "en-us"
YOUTUBE_ARTICLE_ID = "360051014713"
MINIMUM_ARTICLES = 30
LOGGER = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description="Mirror the OptiSigns Help Center into OpenAI File Search.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--scrape-only", action="store_true", help="Write Markdown without using OpenAI.")
    mode.add_argument("--create-store", action="store_true", help="Create a dedicated vector store and print its ID.")
    parser.add_argument("--limit", type=int, help="Sample this many articles, including the YouTube guide.")
    parser.add_argument("--output-dir", type=Path, default=Path("articles"), help="Directory for Markdown files.")
    args = parser.parse_args()
    if args.limit is not None and args.limit < MINIMUM_ARTICLES:
        parser.error(f"--limit must be at least {MINIMUM_ARTICLES}")

    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    api_key = os.getenv("API_KEY")
    store_id = os.getenv("OPENAI_VECTOR_STORE_ID")
    if not args.scrape_only and not api_key:
        parser.error("set API_KEY in the environment or .env")
    if not (args.scrape_only or args.create_store or store_id):
        parser.error("set OPENAI_VECTOR_STORE_ID or run --create-store first")

    try:
        if args.create_store:
            with OpenAI(api_key=api_key) as client:
                print(client.vector_stores.create(name="Fieldnotes Help Center").id)
            return 0

        articles = fetch_articles(HELP_CENTER, LOCALE, args.limit, include_article_ids=(YOUTUBE_ARTICLE_ID,))
        if len(articles) < MINIMUM_ARTICLES:
            raise RuntimeError(f"Zendesk returned {len(articles)} usable articles, expected at least {MINIMUM_ARTICLES}")
        args.output_dir.mkdir(parents=True, exist_ok=True)
        for article in articles:
            path = args.output_dir / f"{article.id}.md"
            path.write_text(article.markdown, encoding="utf-8", newline="\n")
        LOGGER.info("scraped=%d output_dir=%s", len(articles), args.output_dir)

        if not args.scrape_only:
            with OpenAI(api_key=api_key) as client:
                result = sync_articles(client, store_id, articles)
            LOGGER.info(
                "added=%d updated=%d skipped=%d embedded_files=%d estimated_embedded_chunks=%d",
                result.added, result.updated, result.skipped, result.embedded_files, result.estimated_embedded_chunks,
            )
    except APIError as exc:
        LOGGER.error("OpenAI request failed (%s, status=%s)", type(exc).__name__, getattr(exc, "status_code", None))
        return 1
    except (RequestException, OSError, RuntimeError, ValueError) as exc:
        LOGGER.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
