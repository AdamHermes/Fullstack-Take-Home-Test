from collections import deque
from hashlib import sha256
import json
import unittest
from unittest.mock import Mock, patch

import httpx
from openai import OpenAI

from vector_store import MANAGED_BY, SyncResult, sync_articles
from zendesk_source import Article


STORE_PATH = "/v1/vector_stores/vs_test/files"


def make_article(article_id, markdown="Sample article"):
    return Article(
        id=article_id,
        slug=f"sample-{article_id}",
        url=f"https://support.example.com/hc/en-us/articles/{article_id}",
        title="Sample",
        markdown=markdown,
    )


def stored_article(article, file_id, status="completed", managed_by=MANAGED_BY):
    return {
        "id": file_id,
        "object": "vector_store.file",
        "vector_store_id": "vs_test",
        "created_at": 1,
        "usage_bytes": 100,
        "status": status,
        "last_error": (
            {"code": "invalid_file", "message": "Invalid file"} if status == "failed" else None
        ),
        "attributes": {
            "managed_by": managed_by,
            "article_id": article.id,
            "content_sha256": sha256(article.markdown.encode()).hexdigest(),
        },
    }


def stored_page(*articles):
    return {"object": "list", "data": list(articles), "has_more": False}


def uploaded_file(file_id):
    return {
        "id": file_id,
        "object": "file",
        "created_at": 1,
        "bytes": 100,
        "filename": "sample.md",
        "purpose": "user_data",
        "status": "processed",
    }


class VectorStoreTests(unittest.TestCase):
    def connect(self, *replies):
        """Use the actual SDK and serve its HTTP requests from ordered fixtures."""
        remaining = deque(replies)
        requests = []

        def dispatch(request):
            request.read()
            requests.append(request)
            self.assertTrue(remaining, f"Unexpected {request.method} {request.url.path}")
            method, path, payload = remaining.popleft()
            self.assertEqual((request.method, request.url.path), (method, path))
            return httpx.Response(200, json=payload)

        encoder = Mock()
        encoder.encode_ordinary.side_effect = str.split
        self.enterContext(patch("vector_store.tiktoken.get_encoding", return_value=encoder))
        self.enterContext(patch("vector_store.sleep"))
        client = self.enterContext(
            OpenAI(
                api_key="test-key",
                base_url="https://openai.test/v1",
                http_client=httpx.Client(transport=httpx.MockTransport(dispatch)),
            )
        )
        self.addCleanup(self.assertFalse, remaining)
        return client, requests

    def test_adds_updates_and_skips(self):
        same, old, new = (make_article(number) for number in ("1", "2", "3"))
        edited = make_article("2", markdown="word " * 801)
        deleted = {"id": "old", "object": "vector_store.file.deleted", "deleted": True}
        client, requests = self.connect(
            (
                "GET",
                STORE_PATH,
                stored_page(
                    stored_article(same, "same"),
                    stored_article(old, "old"),
                    stored_article(old, "external", managed_by="someone-else"),
                ),
            ),
            ("POST", "/v1/files", uploaded_file("replacement")),
            ("POST", STORE_PATH, stored_article(edited, "replacement", "in_progress")),
            ("GET", f"{STORE_PATH}/replacement", stored_article(edited, "replacement")),
            ("DELETE", f"{STORE_PATH}/old", deleted),
            ("POST", "/v1/files", uploaded_file("new")),
            ("POST", STORE_PATH, stored_article(new, "new")),
        )

        result = sync_articles(client, "vs_test", [same, edited, new])

        self.assertEqual(result, SyncResult(1, 1, 1, 2, 3))
        attach = json.loads(requests[2].content)
        self.assertEqual(attach["attributes"]["article_url"], edited.url)
        self.assertEqual(attach["attributes"]["content_sha256"], sha256(edited.markdown.encode()).hexdigest())
        self.assertEqual(attach["chunking_strategy"]["static"], {
            "max_chunk_size_tokens": 800,
            "chunk_overlap_tokens": 400,
        })

    def test_keeps_old_version_on_index_failure(self):
        old = make_article("1")
        edited = make_article("1", "Changed article")
        client, _ = self.connect(
            ("GET", STORE_PATH, stored_page(stored_article(old, "old"))),
            ("POST", "/v1/files", uploaded_file("replacement")),
            ("POST", STORE_PATH, stored_article(edited, "replacement", "failed")),
        )

        with self.assertRaisesRegex(RuntimeError, "Indexing article 1 failed: Invalid file"):
            sync_articles(client, "vs_test", [edited])

    def test_resumes_matching_pending_file_without_uploading_again(self):
        old = make_article("1")
        edited = make_article("1", "Changed article")
        client, _ = self.connect(
            (
                "GET",
                STORE_PATH,
                stored_page(stored_article(old, "old"), stored_article(edited, "pending", "in_progress")),
            ),
            ("GET", f"{STORE_PATH}/pending", stored_article(edited, "pending")),
            ("DELETE", f"{STORE_PATH}/old", {"id": "old", "object": "vector_store.file.deleted", "deleted": True}),
        )

        self.assertEqual(sync_articles(client, "vs_test", [edited]), SyncResult(0, 1, 0, 1, 1))
