import json
import os
import re
import unittest
from secrets import token_urlsafe
from unittest.mock import patch

from ai_providers import PROVIDERS
from ai_service import AnalysisError, ProjectAnalysis, analyze_project, build_prompt

with patch.dict(os.environ, {"FLASK_SECRET_KEY": token_urlsafe(32)}):
    from app import CRITERIA, app, assessments


class TestProviderTests(unittest.TestCase):
    def setUp(self):
        settings = patch.dict(os.environ, {"AI_PROVIDER": "test", "GEMINI_API_KEY": ""})
        settings.start()
        self.addCleanup(settings.stop)

        config = patch.dict(app.config, {"TESTING": True, "SESSION_COOKIE_SECURE": False})
        config.start()
        self.addCleanup(config.stop)
        assessments.clear()
        self.addCleanup(assessments.clear)

        network = patch("socket.socket", side_effect=AssertionError("Unexpected network socket"))
        self.network = network.start()
        self.addCleanup(network.stop)

        self.client = app.test_client()
        self.project = {
            "project_title": "Тестовий проєкт",
            "teacher_requirements": "Навести приклад",
            "project_text": "Текст для перевірки форми.",
        }
        self.criteria = dict.fromkeys(CRITERIA.values(), "Опис критерію")

    def test_full_flow_without_api_key_or_network(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        response = self.client.post(
            "/evaluate",
            data={
                **self.project,
                "satisfaction": "high",
                "confidence": "medium",
                "effort": "low",
                **{f"score_{key}": "12" for key in CRITERIA},
            },
        )
        self.assertEqual(response.status_code, 200)
        token_match = re.search(r'name="assessment_token" value="([^"]+)"', response.text)
        self.assertIsNotNone(token_match)
        data = {"assessment_token": token_match[1], "privacy_confirmed": "yes"}

        denied = app.test_client().post("/analyze", data=data)
        self.assertEqual(denied.status_code, 403)
        self.assertNotIn(self.project["project_title"], denied.text)

        result = self.client.post("/analyze", data=data)
        self.assertEqual(result.status_code, 200)
        self.assertIn("Це тестовий аналіз", result.text)
        self.assertIn("Порівняння з тестовими балами", result.text)
        for score, difference in ((8, 4), (9, 3), (10, 2), (7, 5), (11, 1)):
            self.assertRegex(result.text, rf"<td>12</td>\s*<td>{score}</td>\s*<td>{difference}</td>")
        self.network.assert_not_called()

    def test_response_has_all_required_fields(self):
        result = analyze_project(**self.project, criteria=self.criteria)
        self.assertIsInstance(result, ProjectAnalysis)
        self.assertEqual([item.criterion for item in result.criteria], list(self.criteria))
        self.assertTrue(result.overall_comment)
        self.assertTrue(result.limitations)
        for item in result.criteria:
            self.assertTrue(item.explanation and item.evidence and item.recommendation)

    def test_common_validation_rejects_invalid_scores_and_missing_criteria(self):
        provider = PROVIDERS["test"]
        payload = provider.generate_json(
            instructions="",
            prompt=build_prompt(**self.project, criteria=self.criteria),
            schema=ProjectAnalysis.model_json_schema(),
        )
        for invalid_score in (-1, 13, True, "8"):
            with self.subTest(score=invalid_score):
                data = json.loads(payload)
                data["criteria"][0]["score"] = invalid_score
                self.assert_invalid_response(provider, data)

        data = json.loads(payload)
        data["criteria"].pop()
        self.assert_invalid_response(provider, data)

        data = json.loads(payload)
        data["criteria"][0]["criterion"] = data["criteria"][1]["criterion"]
        self.assert_invalid_response(provider, data)

    def assert_invalid_response(self, provider, data):
        with patch.object(provider, "generate_json", return_value=json.dumps(data)):
            with self.assertRaisesRegex(AnalysisError, "некоректний аналіз"):
                analyze_project(**self.project, criteria=self.criteria)

    def test_unconfigured_provider_does_not_block_home_page(self):
        with patch.dict(os.environ, {"AI_PROVIDER": ""}):
            self.assertEqual(self.client.get("/").status_code, 200)
            with self.assertRaisesRegex(AnalysisError, "налаштувати провайдера"):
                analyze_project(**self.project, criteria=self.criteria)
