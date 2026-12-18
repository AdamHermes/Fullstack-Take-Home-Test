"""Read public Zendesk Help Center articles and normalize their HTML bodies."""

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup, Tag
from markdownify import MarkdownConverter
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


logger = logging.getLogger(__name__)
BOILERPLATE = (
    "script, style, noscript, nav, [role='navigation'], "
    ".ad, .ads, .advertisement, [aria-label='advertisement' i]"
)


@dataclass(frozen=True)
class Article:
    id: str
    slug: str
    url: str
    title: str
    markdown: str


def _code_language(pre: Tag) -> str | None:
    code = pre.find("code")
    for node in (code, pre):
        if node is None:
            continue
        for css_class in node.get("class", []):
            match = re.fullmatch(r"(?:language|lang)-([\w+#.-]+)", css_class)
            if match:
                return match[1]
    return None


def _convert_article(item: dict[str, Any], base_url: str) -> Article | None:
    article_id = str(item["id"])
    if not re.fullmatch(r"[0-9]+", article_id):
        raise ValueError("Zendesk returned an invalid article ID")
    title = " ".join((item.get("title") or "").split())
    body = item.get("body")
    source = item.get("html_url")
    if not (body and title and source):
        logger.warning("Skipping article %s with a missing title, URL, or body", article_id)
        return None

    soup = BeautifulSoup(body, "html.parser")
    for element in reversed(soup.select(BOILERPLATE)):
        element.decompose()
    markdown = MarkdownConverter(
        heading_style="ATX",
        bullets="-",
        autolinks=False,
        code_language_callback=_code_language,
        strip_pre=None,
    ).convert_soup(soup)
    if not markdown.strip():
        logger.warning("Skipping article %s with an empty Markdown body", article_id)
        return None

    url = urljoin(base_url + "/", source)
    url_tail = unquote(urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1])
    slug_text = url_tail.removeprefix(article_id).lstrip("-") or title
    slug = re.sub(r"[^a-z0-9]+", "-", slug_text.lower()).strip("-")
    slug = "-".join(filter(None, (article_id, slug[:100].rstrip("-"))))

    return Article(
        id=article_id,
        slug=slug,
        url=url,
        title=title,
        markdown=f"# {title}\n\nArticle URL: {url}\n\n{markdown.rstrip()}\n",
    )


def _fetch_json(
    session: requests.Session, url: str, params: dict[str, str | int] | None = None
) -> dict[str, Any]:
    response = session.get(url, params=params, timeout=(5, 30))
    response.raise_for_status()
    return response.json()


def fetch_articles(
    base_url: str,
    locale: str,
    limit: int | None = None,
    *,
    include_article_ids: Sequence[str] = (),
) -> list[Article]:
    """Fetch up to `limit` articles, including any pinned IDs within the limit."""
    pinned_ids = dict.fromkeys(include_article_ids)
    if limit is not None and (limit < 1 or limit < len(pinned_ids)):
        raise ValueError("Article limit must be positive and cover all pinned article IDs")

    base_url = base_url.rstrip("/")
    endpoint = f"{base_url}/api/v2/help_center/{quote(locale, safe='')}/articles"
    page_url = endpoint + ".json"
    params = {
        "page[size]": min(limit or 100, 100),
        "sort_by": "created_at",
        "sort_order": "desc",
    }
    retries = Retry(
        total=3,
        backoff_factor=0.5,
        allowed_methods={"GET"},
        status_forcelist=(429, 500, 502, 503, 504),
    )
    articles: dict[str, Article] = {}
    seen_pages: set[str] = set()

    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=retries))
        session.mount("http://", HTTPAdapter(max_retries=retries))
        session.headers.update({"Accept": "application/json", "User-Agent": "FieldnotesSync/1.0"})

        for article_id in pinned_ids:
            detail_url = f"{endpoint}/{quote(article_id, safe='')}.json"
            try:
                item = _fetch_json(session, detail_url)["article"]
            except requests.HTTPError as error:
                if error.response is None or error.response.status_code != 404:
                    raise
                logger.warning("Pinned article %s is no longer available", article_id)
                continue
            article = _convert_article(item, base_url)
            if article is not None:
                articles[article.id] = article

        while page_url and (limit is None or len(articles) < limit):
            if page_url in seen_pages:
                raise RuntimeError(f"Zendesk returned a repeated pagination link: {page_url}")
            seen_pages.add(page_url)
            payload = _fetch_json(session, page_url, params)
            params = None

            for item in payload["articles"]:
                if str(item["id"]) in articles or item.get("draft"):
                    continue
                article = _convert_article(item, base_url)
                if article is not None:
                    articles[article.id] = article
                    if len(articles) == limit:
                        break

            if "meta" in payload:
                next_page = payload.get("links", {}).get("next") if payload["meta"]["has_more"] else None
                if payload["meta"]["has_more"] and not next_page:
                    raise RuntimeError("Zendesk reported more articles without a pagination link")
            else:
                next_page = payload.get("next_page")
            page_url = urljoin(page_url, next_page) if next_page else None

    return list(articles.values())
