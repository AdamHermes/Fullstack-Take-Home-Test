import argparse
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from httpx2 import TransportError as Httpx2TransportError
from requests import RequestException

from vector_store import sync_articles
from zendesk_source import fetch_articles

HELP_CENTER = "https://support.optisigns.com"
LOCALE = "en-us"
YOUTUBE_ARTICLE_ID = "360051014713"
MINIMUM_ARTICLES = 30
LOGGER = logging.getLogger(__name__)

try:
    from httpx import TransportError as HttpxTransportError
except ImportError:
    GEMINI_TRANSPORT_ERRORS = (Httpx2TransportError,)
else:
    GEMINI_TRANSPORT_ERRORS = (Httpx2TransportError, HttpxTransportError)


def main() -> int:
    parser = argparse.ArgumentParser(description="Mirror the OptiSigns Help Center into Gemini File Search.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--scrape-only", action="store_true", help="Write Markdown without using Gemini.")
    mode.add_argument("--create-store", action="store_true", help="Create a File Search store and print its resource name.")
    parser.add_argument("--limit", type=int, help="Sample this many articles, including the YouTube guide.")
    parser.add_argument("--output-dir", type=Path, default=Path("articles"), help="Directory for Markdown files.")
    args = parser.parse_args()
    if args.limit is not None and args.limit < MINIMUM_ARTICLES:
        parser.error(f"--limit must be at least {MINIMUM_ARTICLES}")

    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("API_KEY")
    store_name = os.getenv("GEMINI_FILE_SEARCH_STORE")
    if not args.scrape_only and (not api_key or api_key.startswith("sk-")):
        parser.error("set GEMINI_API_KEY to your Google AI Studio key in the environment or .env")
    if not (args.scrape_only or args.create_store):
        if not store_name or not store_name.startswith("fileSearchStores/"):
            parser.error("set GEMINI_FILE_SEARCH_STORE to the resource name from --create-store")

    http_options = types.HttpOptions(api_version="v1beta", timeout=30_000)
    try:
        if args.create_store:
            with genai.Client(api_key=api_key, vertexai=False, http_options=http_options) as client:
                store = client.file_search_stores.create(config={"display_name": "Fieldnotes Help Center"})
            if not store.name:
                raise RuntimeError("Gemini did not return a File Search store name")
            print(store.name)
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
            with genai.Client(api_key=api_key, vertexai=False, http_options=http_options) as client:
                result = sync_articles(client, store_name, articles)
            LOGGER.info(
                "added=%d updated=%d skipped=%d embedded_files=%d estimated_embedded_chunks=%d",
                result.added, result.updated, result.skipped, result.embedded_files, result.estimated_embedded_chunks,
            )
    except errors.APIError as exc:
        LOGGER.error("Gemini request failed (%s, status=%s)", type(exc).__name__, exc.code)
        return 1
    except GEMINI_TRANSPORT_ERRORS as exc:
        LOGGER.error(
            "Gemini network request failed (%s). Check DNS and HTTPS access to "
            "generativelanguage.googleapis.com and verify HTTPS_PROXY if you use a proxy.",
            type(exc).__name__,
        )
        return 1
    except (RequestException, OSError, RuntimeError, ValueError) as exc:
        LOGGER.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
