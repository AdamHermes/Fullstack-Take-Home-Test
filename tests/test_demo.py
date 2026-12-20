import unittest

from google.genai.interactions import Interaction

from demo import ABSTENTION, ARTICLE_BASE, format_answer


def file_citation(**fields):
    return {"type": "file_citation", **fields}


def interaction_with_answer(text, annotations):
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


if __name__ == "__main__":
    unittest.main()
