from collections import deque
from hashlib import sha256
import json
import unittest
from unittest.mock import patch

import httpx2 as httpx
from google import genai
from google.genai import types

from vector_store import MANAGED_BY, SyncResult, sync_articles
from zendesk_source import Article


STORE_NAME = "fileSearchStores/test-store"
DOCUMENTS = f"/v1beta/{STORE_NAME}/documents"
START_UPLOAD = f"/upload/v1beta/{STORE_NAME}:uploadToFileSearchStore"
RESUME_UPLOAD = "/upload-session"
OPERATION = f"{STORE_NAME}/upload/operations/index-test"


def make_article(article_id, markdown="Sample article"):
    return Article(
        id=article_id,
        slug=f"{article_id}-sample",
        url=f"https://support.example.com/hc/en-us/articles/{article_id}",
        title="Sample",
        markdown=markdown,
    )


def stored_article(article, document_id, state="STATE_ACTIVE", managed_by=MANAGED_BY):
    metadata = {
        "managed_by": managed_by,
        "article_id": article.id,
        "content_sha256": sha256(article.markdown.encode()).hexdigest(),
    }
    return {
        "name": f"{STORE_NAME}/documents/{document_id}",
        "state": state,
        "customMetadata": [{"key": key, "stringValue": value} for key, value in metadata.items()],
    }


def upload_replies(operation_result):
    return (
        (
            "POST", START_UPLOAD, {},
            {"x-goog-upload-url": f"https://upload.example.com{RESUME_UPLOAD}"},
        ),
        ("POST", RESUME_UPLOAD, operation_result, {"x-goog-upload-status": "final"}),
    )


class VectorStoreTests(unittest.TestCase):
    def connect(self, *replies):
        """Use the real SDK without incurring any network calls."""
        remaining = deque(replies)
        requests = []

        def dispatch(request):
            request.read()
            requests.append(request)
            self.assertTrue(remaining, f"Unexpected {request.method} {request.url.path}")
            (method, path, payload, *headers) = remaining.popleft()
            self.assertEqual((request.method, request.url.path), (method, path))
            return httpx.Response(200, json=payload, headers=headers[0] if headers else {})

        self.enterContext(patch("vector_store.sleep"))
        client = self.enterContext(genai.Client(
            api_key="test-key",
            http_options=types.HttpOptions(
                api_version="v1beta",
                httpx_client=httpx.Client(transport=httpx.MockTransport(dispatch)),
            ),
        ))
        self.addCleanup(self.assertFalse, remaining)
        return client, requests

    def test_adds_updates_and_skips(self):
        same, old, new = (make_article(number) for number in ("1", "2", "3"))
        edited = make_article("2", markdown="word " * 201)
        client, requests = self.connect(
            (
                "GET", DOCUMENTS,
                {"documents": [stored_article(same, "same")], "nextPageToken": "page-2"},
            ),
            ("GET", DOCUMENTS, {"documents": [
                stored_article(same, "duplicate"),
                stored_article(old, "old"),
                stored_article(old, "external", managed_by="someone-else"),
            ]}),
            ("DELETE", f"{DOCUMENTS}/duplicate", {}),
            *upload_replies({"name": OPERATION}),
            ("GET", f"/v1beta/{OPERATION}", {
                "done": True,
                "response": {"documentName": f"{STORE_NAME}/documents/replacement"},
            }),
            ("GET", f"{DOCUMENTS}/replacement", stored_article(edited, "replacement", "STATE_PENDING")),
            ("GET", f"{DOCUMENTS}/replacement", stored_article(edited, "replacement")),
            ("DELETE", f"{DOCUMENTS}/old", {}),
            *upload_replies({"response": {"documentName": "new"}}),
            ("GET", f"{DOCUMENTS}/new", stored_article(new, "new")),
        )

        result = sync_articles(client, STORE_NAME, [same, edited, new])

        self.assertEqual(result, SyncResult(1, 1, 1, 2, 3))
        self.assertEqual(requests[1].url.params["pageToken"], "page-2")
        self.assertEqual(requests[8].url.params["force"].casefold(), "true")
        upload_config = json.loads(requests[3].content)
        metadata = {item["key"]: item["string_value"] for item in upload_config["customMetadata"]}
        self.assertEqual(metadata["article_url"], edited.url)
        self.assertEqual(metadata["article_id"], edited.id)
        self.assertEqual(metadata["content_sha256"], sha256(edited.markdown.encode()).hexdigest())
        self.assertEqual(upload_config["displayName"], "2-sample.md")
        self.assertEqual(upload_config["mimeType"], "text/plain")
        self.assertEqual(upload_config["chunkingConfig"]["white_space_config"], {
            "max_tokens_per_chunk": 200,
            "max_overlap_tokens": 20,
        })
        self.assertEqual(requests[4].content, edited.markdown.encode("utf-8"))

    def test_keeps_old_version_on_index_failure(self):
        old = make_article("1")
        edited = make_article("1", "Changed article")
        client, _ = self.connect(
            ("GET", DOCUMENTS, {"documents": [stored_article(old, "old")]}),
            *upload_replies({"response": {"documentName": "replacement"}}),
            ("GET", f"{DOCUMENTS}/replacement", stored_article(edited, "replacement", "STATE_FAILED")),
        )

        with self.assertRaisesRegex(RuntimeError, "Indexing article 1 failed"):
            sync_articles(client, STORE_NAME, [edited])

    def test_resumes_matching_pending_document_without_uploading_again(self):
        old = make_article("1")
        edited = make_article("1", "Changed article")
        client, _ = self.connect(
            ("GET", DOCUMENTS, {"documents": [
                stored_article(old, "old"),
                stored_article(edited, "pending", "STATE_PENDING"),
            ]}),
            ("GET", f"{DOCUMENTS}/pending", stored_article(edited, "pending")),
            ("DELETE", f"{DOCUMENTS}/old", {}),
        )

        self.assertEqual(sync_articles(client, STORE_NAME, [edited]), SyncResult(0, 1, 0, 1, 1))
