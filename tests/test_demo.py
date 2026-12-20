from contextlib import redirect_stderr
from io import StringIO
import json
import os
import unittest
from unittest.mock import patch

from google import genai
from google.genai.interactions import Interaction
from httpx2 import Client, MockTransport, Response

from demo import ABSTENTION, ARTICLE_BASE, format_answer, main


def file_citation(**fields):
    return {"type": "file_citation", **fields}


def interaction_with_output(text, annotations):
    return Interaction.model_validate({
        "id": "test-interaction",
        "status": "completed",
        "created": "2026-09-11T10:00:00Z",
        "updated": "2026-09-11T10:00:00Z",
        "steps": [{
            "type": "model_output",
            "content": [{"type": "text", "text": text, "annotations": annotations}],
        }],
    })


def interaction_with_answer(answer, annotations):
    return interaction_with_output(json.dumps({"answer": answer}), annotations)


class DemoTests(unittest.TestCase):
    def test_only_three_unique_file_citations_are_rendered(self):
        primary = file_citation(custom_metadata={"article_url": ARTICLE_BASE + "123-YouTube-Guide"})
        answer = interaction_with_answer(
            "Open the YouTube app in the portal.\n\nArticle URL: https://example.com/invented",
            [
                primary,
                primary,
                file_citation(custom_metadata={"article_id": "456"}),
                file_citation(file_name="789-setup-guide.md"),
                file_citation(custom_metadata={"article_id": "900"}),
            ],
        )

        self.assertEqual(format_answer(answer).splitlines(), [
            "Open the YouTube app in the portal.",
            "",
            f"Article URL: {ARTICLE_BASE}123-YouTube-Guide",
            f"Article URL: {ARTICLE_BASE}456",
            f"Article URL: {ARTICLE_BASE}789",
        ])

    def test_uncited_or_invalid_sources_do_not_verify_an_answer(self):
        answer = interaction_with_answer(
            f"Open the YouTube app in the portal.\nArticle URL: {ARTICLE_BASE}123-YouTube-Guide",
            [
                {"type": "url_citation", "url": ARTICLE_BASE + "123-YouTube-Guide"},
                file_citation(custom_metadata={"article_url": "https://example.com/123-YouTube-Guide"}),
            ],
        )

        self.assertEqual(format_answer(answer), ABSTENTION)

    def test_abstention_discards_citations_from_related_articles(self):
        answer = interaction_with_answer(None, [
            file_citation(custom_metadata={"article_url": ARTICLE_BASE + "123-Exporting-designs"}),
        ])

        self.assertEqual(format_answer(answer), ABSTENTION)

    def test_inline_written_citation_does_not_remove_answer(self):
        answer = interaction_with_answer(
            "Open the YouTube app in the portal. **Article URL:** https://example.com/invented",
            [file_citation(custom_metadata={"article_id": "123"})],
        )

        self.assertEqual(format_answer(answer), f"Open the YouTube app in the portal.\n\nArticle URL: {ARTICLE_BASE}123")

    def test_unstructured_reply_with_related_sources_is_not_rendered(self):
        answer = interaction_with_output(
            "The articles do not mention this feature. You can export device reports as CSV.",
            [file_citation(custom_metadata={"article_url": ARTICLE_BASE + "123-Exporting-reports"})],
        )

        self.assertEqual(format_answer(answer), ABSTENTION)

    def test_unavailable_provider_retries_once_and_reports_http_status(self):
        requests = []
        sdk_client = genai.Client

        def unavailable(request):
            requests.append(request.method)
            return Response(503, json={"error": {"code": 503, "status": "UNAVAILABLE", "message": "Busy"}})

        stderr = StringIO()
        with Client(transport=MockTransport(unavailable)) as http_client:
            def client_factory(**options):
                options["http_options"].httpx_client = http_client
                return sdk_client(**options)

            self.enterContext(patch("sys.argv", ["demo.py"]))
            self.enterContext(patch("demo.load_dotenv"))
            self.enterContext(patch.dict(os.environ, {
                "GEMINI_API_KEY": "placeholder",
                "GEMINI_FILE_SEARCH_STORE": "fileSearchStores/test-store",
            }))
            self.enterContext(patch("demo.genai.Client", side_effect=client_factory))

            with redirect_stderr(stderr), self.assertRaises(SystemExit) as failed:
                main()

        self.assertEqual(failed.exception.code, 1)
        self.assertEqual(requests, ["POST", "POST"])
        self.assertIn("status=503", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
