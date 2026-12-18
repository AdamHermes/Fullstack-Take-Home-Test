"""Index Zendesk articles and reconcile their versions in an OpenAI vector store."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
import hashlib
import logging
from math import ceil
from time import monotonic, sleep

from openai import NotFoundError, OpenAI
from openai.types.vector_stores import VectorStoreFile
import tiktoken

from zendesk_source import Article


LOGGER = logging.getLogger(__name__)
MANAGED_BY = "fieldnotes-sync"
CHUNK_SIZE = 800
CHUNK_OVERLAP = 400
INDEX_TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class SyncResult:
    added: int
    updated: int
    skipped: int
    embedded_files: int
    estimated_embedded_chunks: int


def sync_articles(client: OpenAI, vector_store_id: str, articles: Sequence[Article]) -> SyncResult:
    store_files = client.vector_stores.files
    stored_by_article: dict[str, list[VectorStoreFile]] = defaultdict(list)
    for stored in store_files.list(vector_store_id, limit=100):
        attributes = stored.attributes or {}
        article_id = attributes.get("article_id")
        if attributes.get("managed_by") == MANAGED_BY and isinstance(article_id, str):
            stored_by_article[article_id].append(stored)

    added = updated = skipped = estimated_chunks = 0
    for article in articles:
        markdown = article.markdown.encode("utf-8")
        digest = hashlib.sha256(markdown).hexdigest()
        previous = stored_by_article[article.id]
        matching = [
            stored for stored in previous
            if (stored.attributes or {}).get("content_sha256") == digest
        ]
        ready = next((stored for stored in matching if stored.status == "completed"), None)

        if ready is None:
            chunks = _estimate_chunks(article.markdown)
            pending = next((stored for stored in matching if stored.status == "in_progress"), None)
            if pending is not None:
                ready = _wait_for_index(client, vector_store_id, pending)
            if ready is None or ready.status != "completed":
                ready = _index_article(client, vector_store_id, article, markdown, digest)
            if any(stored.status == "completed" for stored in previous):
                updated += 1
            else:
                added += 1
            estimated_chunks += chunks
            LOGGER.info("Indexed article_id=%s estimated_chunks=%d", article.id, chunks)
        else:
            skipped += 1

        # Remove old associations only after the current version is searchable.
        for stored in previous:
            if stored.id == ready.id or stored.status == "in_progress":
                continue
            try:
                store_files.delete(stored.id, vector_store_id=vector_store_id)
            except NotFoundError:
                pass  # Another run already removed this association.

    return SyncResult(added, updated, skipped, added + updated, estimated_chunks)


def _index_article(
    client: OpenAI, vector_store_id: str, article: Article, markdown: bytes, digest: str
) -> VectorStoreFile:
    uploaded = client.files.create(
        purpose="user_data",
        file=(f"{article.slug}.md", markdown, "text/markdown"),
    )
    attributes = {
        "managed_by": MANAGED_BY,
        "article_id": article.id,
        "content_sha256": digest,
    }
    if len(article.url) <= 512:
        attributes["article_url"] = article.url

    attached = client.vector_stores.files.create(
        vector_store_id,
        file_id=uploaded.id,
        attributes=attributes,
        chunking_strategy={
            "type": "static",
            "static": {
                "max_chunk_size_tokens": CHUNK_SIZE,
                "chunk_overlap_tokens": CHUNK_OVERLAP,
            },
        },
    )
    indexed = _wait_for_index(client, vector_store_id, attached)
    if indexed.status != "completed":
        reason = indexed.last_error.message if indexed.last_error else indexed.status
        raise RuntimeError(f"Indexing article {article.id} failed: {reason}")
    return indexed


def _wait_for_index(
    client: OpenAI, vector_store_id: str, stored: VectorStoreFile
) -> VectorStoreFile:
    deadline = monotonic() + INDEX_TIMEOUT_SECONDS
    while stored.status == "in_progress":
        if monotonic() >= deadline:
            raise TimeoutError(f"OpenAI is still indexing {stored.id} after {INDEX_TIMEOUT_SECONDS}s")
        sleep(1)
        stored = client.vector_stores.files.retrieve(stored.id, vector_store_id=vector_store_id)
    return stored


def _estimate_chunks(markdown: str) -> int:
    # The API exposes the indexing status, but no exact embedding count per file.
    tokens = len(tiktoken.get_encoding("cl100k_base").encode_ordinary(markdown))
    stride = CHUNK_SIZE - CHUNK_OVERLAP
    return 1 + ceil(max(0, tokens - CHUNK_SIZE) / stride)
