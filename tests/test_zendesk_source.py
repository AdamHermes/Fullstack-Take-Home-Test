import unittest
from unittest.mock import Mock, patch

from zendesk_source import _convert_article, fetch_articles


BASE_URL = "https://support.example.com"
ENDPOINT = f"{BASE_URL}/api/v2/help_center/en-us/articles"


def article_payload(article_id, *, body="<p>Article body</p>", draft=False):
    return {
        "id": article_id,
        "title": f"Sample article {article_id}",
        "html_url": f"/hc/en-us/articles/{article_id}-Sample-Article",
        "body": body,
        "draft": draft,
    }


class ZendeskSourceTests(unittest.TestCase):
    def test_markdown_preserves_article_content_and_removes_boilerplate(self):
        body = """
            <nav><a href="/menu">Navigation text</a></nav>
            <aside aria-label="Advertisement">Ad text</aside>
            <h2>Setup</h2>
            <p>See <a href="../other-article#steps">the steps</a>.</p>
            <pre><code class="language-python">if count &lt; 3:
    print(count)</code></pre>
        """
        article = _convert_article(article_payload(42, body=body), BASE_URL)

        self.assertIsNotNone(article)
        self.assertEqual(article.slug, "42-sample-article")
        self.assertIn("# Sample article 42\n", article.markdown)
        self.assertIn(f"Article URL: {BASE_URL}/hc/en-us/articles/42-Sample-Article", article.markdown)
        self.assertIn("## Setup", article.markdown)
        self.assertIn("[the steps](../other-article#steps)", article.markdown)
        self.assertIn("```python\nif count < 3:\n    print(count)\n```", article.markdown)
        self.assertNotIn("Navigation text", article.markdown)
        self.assertNotIn("Ad text", article.markdown)

    @patch("zendesk_source.requests.Session")
    def test_pinned_article_counts_toward_limit_and_is_not_duplicated(self, session_factory):
        session = session_factory.return_value.__enter__.return_value
        next_url = ENDPOINT + "?page%5Bafter%5D=cursor&page%5Bsize%5D=3"
        payloads = [
            {"article": article_payload(42)},
            {
                "articles": [article_payload(99), article_payload(42), article_payload(98, draft=True)],
                "meta": {"has_more": True},
                "links": {"next": next_url},
            },
            {
                "articles": [article_payload(97), article_payload(96)],
                "meta": {"has_more": False},
                "links": {"next": None},
            },
        ]
        session.get.side_effect = [Mock(json=Mock(return_value=payload)) for payload in payloads]

        articles = fetch_articles(BASE_URL, "en-us", 3, include_article_ids=("42",))

        self.assertEqual([article.id for article in articles], ["42", "99", "97"])
        self.assertEqual(
            [request.args[0] for request in session.get.call_args_list],
            [f"{ENDPOINT}/42.json", f"{ENDPOINT}.json", next_url],
        )


if __name__ == "__main__":
    unittest.main()
