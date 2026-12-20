"""Index Zendesk articles and reconcile their versions in Gemini File Search."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
import hashlib
from io import BytesIO
import logging
from math import ceil
from time import monotonic, sleep

from google import genai
from google.genai import errors, types

from zendesk_source import Article


LOGGER = logging.getLogger(__name__)
MANAGED_BY = "fieldnotes-sync"
CHUNK_SIZE = 200
CHUNK_OVERLAP = 20
INDEX_TIMEOUT_SECONDS = 120
ACTIVE = types.DocumentState.STATE_ACTIVE
PENDING = types.DocumentState.STATE_PENDING
FAILED = types.DocumentState.STATE_FAILED


@dataclass(frozen=True)
class SyncResult:
    added: int
    updated: int
    skipped: int
    embedded_files: int
    estimated_embedded_chunks: int


def sync_articles(client: genai.Client, store_name: str, articles: Sequence[Article]) -> SyncResult:
    documents = client.file_search_stores.documents
    stored_by_article: dict[str, list[types.Document]] = defaultdict(list)
    for stored in documents.list(parent=store_name):
        metadata = _document_metadata(stored)
        article_id = metadata.get("article_id")
        if stored.name and article_id and metadata.get("managed_by") == MANAGED_BY:
            stored_by_article[article_id].append(stored)

    added = updated = skipped = estimated_chunks = 0
    for article in articles:
        markdown = article.markdown.encode("utf-8")
        digest = hashlib.sha256(markdown).hexdigest()
        previous = stored_by_article[article.id]
        matching = [
            stored for stored in previous
            if _document_metadata(stored).get("content_sha256") == digest
        ]
        ready = next((stored for stored in matching if stored.state == ACTIVE), None)

        if ready is None:
            chunks = _estimate_chunks(article.markdown)
            pending = next((stored for stored in matching if stored.state == PENDING), None)
            if pending is not None and pending.name is not None:
                ready = _wait_for_document(client, pending.name)
            if ready is None or ready.state != ACTIVE:
                ready = _index_article(client, store_name, article, markdown, digest)
            if any(stored.state == ACTIVE for stored in previous):
                updated += 1
            else:
                added += 1
            estimated_chunks += chunks
            LOGGER.info("Indexed article_id=%s estimated_chunks=%d", article.id, chunks)
        else:
            skipped += 1

        # Keep the current version available until its replacement is searchable.
        for stored in previous:
            if not stored.name or stored.name == ready.name or stored.state not in (ACTIVE, FAILED):
                continue
            try:
                documents.delete(name=stored.name, config={"force": True})
            except errors.ClientError as exc:
                if exc.code != 404:
                    raise

    return SyncResult(added, updated, skipped, added + updated, estimated_chunks)


def _document_metadata(document: types.Document) -> dict[str, str]:
    return {
        item.key: item.string_value
        for item in document.custom_metadata or []
        if item.key is not None and item.string_value is not None
    }


def _index_article(
    client: genai.Client, store_name: str, article: Article, markdown: bytes, digest: str
) -> types.Document:
    metadata = {
        "managed_by": MANAGED_BY,
        "article_id": article.id,
        "content_sha256": digest,
        "article_url": article.url,
    }
    with BytesIO(markdown) as contents:
        operation = client.file_search_stores.upload_to_file_search_store(
            file_search_store_name=store_name,
            file=contents,
            config={
                "display_name": f"{article.slug}.md",
                "mime_type": "text/plain",
                "custom_metadata": [
                    {"key": key, "string_value": value} for key, value in metadata.items()
                ],
                "chunking_config": {
                    "white_space_config": {
                        "max_tokens_per_chunk": CHUNK_SIZE,
                        "max_overlap_tokens": CHUNK_OVERLAP,
                    },
                },
            },
        )

    deadline = monotonic() + INDEX_TIMEOUT_SECONDS
    while not operation.done and not operation.error:
        if operation.response and operation.response.document_name:
            # The upload may identify the document before setting done.
            break
        if not operation.name:
            raise RuntimeError(f"Gemini did not return an operation name for article {article.id}")
        _wait_for_index(deadline, operation.name)
        operation = client.operations.get(operation)
    if operation.error:
        message = operation.error.get("message", operation.error)
        raise RuntimeError(f"Indexing article {article.id} failed: {message}")

    document_name = operation.response.document_name if operation.response else None
    if not document_name:
        raise RuntimeError(f"Gemini did not return a document name for article {article.id}")
    prefix = f"{store_name}/documents/"
    if "/" not in document_name:
        document_name = f"{prefix}{document_name}"
    if not document_name.startswith(prefix):
        raise RuntimeError(f"Gemini returned a document outside the configured store: {document_name}")

    indexed = _wait_for_document(client, document_name)
    if indexed.state != ACTIVE:
        raise RuntimeError(f"Indexing article {article.id} failed: {indexed.state}")
    return indexed


def _wait_for_document(client: genai.Client, name: str) -> types.Document:
    deadline = monotonic() + INDEX_TIMEOUT_SECONDS
    while True:
        try:
            document = client.file_search_stores.documents.get(name=name)
            if document.state in (ACTIVE, FAILED):
                return document
        except errors.ClientError as exc:
            if exc.code != 404:
                raise
        _wait_for_index(deadline, name)


def _wait_for_index(deadline: float, resource_name: str) -> None:
    if monotonic() >= deadline:
        raise TimeoutError(
            f"Gemini indexing did not complete for {resource_name} within {INDEX_TIMEOUT_SECONDS}s"
        )
    sleep(2)


def _estimate_chunks(markdown: str) -> int:
    # File Search exposes document state only. Estimate from whitespace-delimited text.
    tokens = len(markdown.split())
    stride = CHUNK_SIZE - CHUNK_OVERLAP
    return 1 + ceil(max(0, tokens - CHUNK_SIZE) / stride)
