import unittest
from unittest.mock import patch

from httpx2 import ConnectError

from main import main


class MainTests(unittest.TestCase):
    def test_create_store_reports_dns_failure_without_raw_exception(self):
        self.enterContext(patch("sys.argv", ["main.py", "--create-store"]))
        self.enterContext(patch("main.load_dotenv"))
        self.enterContext(patch("main.os.getenv", side_effect={"GEMINI_API_KEY": "placeholder"}.get))
        client = self.enterContext(patch("main.genai.Client"))
        store = client.return_value.__enter__.return_value.file_search_stores
        store.create.side_effect = ConnectError("[Errno 11001] getaddrinfo failed: private detail")

        with self.assertLogs("main", level="ERROR") as logs:
            self.assertEqual(main(), 1)

        self.assertIn("generativelanguage.googleapis.com", logs.output[0])
        self.assertIn("HTTPS_PROXY", logs.output[0])
        self.assertNotIn("private detail", logs.output[0])
