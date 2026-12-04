import unittest
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api import app


class TestNotFoundResponses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_browser_navigation_gets_styled_html_with_404(self):
        response = self.client.get("/missing-ui-route", headers={"Accept": "text/html"})

        self.assertEqual(response.status_code, 404)
        self.assertTrue(response.headers["content-type"].startswith("text/html"))
        self.assertIn('aria-label="Навигация"', response.text)
        self.assertIn("Към началната страница", response.text)
        self.assertIn("site-footer", response.text)

    def test_api_miss_stays_json_when_browser_accepts_html(self):
        response = self.client.get(
            "/api/recognition/missing", headers={"Accept": "text/html"}
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(response.headers["content-type"].startswith("application/json"))
        self.assertEqual(response.json(), {"detail": "Not Found"})

    def test_api_namespace_root_stays_json(self):
        response = self.client.get("/api", headers={"Accept": "text/html"})

        self.assertEqual(response.status_code, 404)
        self.assertTrue(response.headers["content-type"].startswith("application/json"))

    def test_non_browser_ui_request_stays_json(self):
        response = self.client.get(
            "/missing-ui-route", headers={"Accept": "application/json"}
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(response.headers["content-type"].startswith("application/json"))


if __name__ == "__main__":
    unittest.main()
