import re
import unittest
from os import environ
from secrets import token_urlsafe
from unittest.mock import patch

# Тести створюють окремий ключ для підпису сесій без локального .env.
with patch.dict(environ, {"FLASK_SECRET_KEY": token_urlsafe(32)}):
    from app import ASSESSMENT_TTL, CRITERIA, app, assessments
    from ai_service import ProjectAnalysis


class AssessmentSessionTests(unittest.TestCase):
    def setUp(self):
        assessments.clear()
        self.addCleanup(assessments.clear)
        self.config = patch.dict(app.config, {"TESTING": True, "SESSION_COOKIE_SECURE": False})
        self.config.start()
        self.addCleanup(self.config.stop)
        self.client_a = app.test_client()
        self.client_b = app.test_client()
        self.token_a = self.create_assessment(self.client_a, "Проєкт учня А")
        self.token_b = self.create_assessment(self.client_b, "Проєкт учня Б")
        analysis = ProjectAnalysis(
            criteria=[
                {
                    "criterion": label,
                    "score": 10,
                    "explanation": "Тестове пояснення",
                    "evidence": [],
                    "recommendation": "Тестова рекомендація",
                }
                for label in CRITERIA.values()
            ],
            overall_comment="Тестовий аналіз",
            limitations=[],
        )
        provider = patch("app.analyze_project", return_value=analysis)
        self.analyze_project = provider.start()
        self.addCleanup(provider.stop)

    def submit_assessment(self, client, title):
        data = {
            "project_title": title,
            "teacher_requirements": "Навести приклад",
            "project_text": "Тестова робота",
            "satisfaction": "high",
            "confidence": "medium",
            "effort": "low",
            **{f"score_{key}": "3" for key in CRITERIA},
            **{f"reason_{key}": "Пояснення учня" for key in CRITERIA},
        }
        return client.post("/evaluate", data=data)

    def create_assessment(self, client, title):
        response = self.submit_assessment(client, title)
        self.assertEqual(response.status_code, 200)
        self.assertIn(title, response.text)
        match = re.search(r'name="assessment_token" value="([^"]+)"', response.text)
        self.assertIsNotNone(match)
        return match[1]

    def analyze(self, client, token, **form):
        return client.post(
            "/analyze",
            data={"assessment_token": token, "privacy_confirmed": "yes", **form},
        )

    def assert_denied(self, response):
        self.assertEqual(response.status_code, 403)
        for private_data in ("Проєкт учня А", "Проєкт учня Б", "Пояснення учня", "Тестовий аналіз"):
            self.assertNotIn(private_data, response.text)

    def test_each_client_sees_only_their_own_record(self):
        self.assertNotEqual(self.token_a, self.token_b)
        for client, token, own_title, other_title in (
            (self.client_a, self.token_a, "Проєкт учня А", "Проєкт учня Б"),
            (self.client_b, self.token_b, "Проєкт учня Б", "Проєкт учня А"),
        ):
            with self.subTest(title=own_title):
                response = self.analyze(client, token)
                self.assertEqual(response.status_code, 200)
                self.assertIn(own_title, response.text)
                self.assertNotIn(other_title, response.text)

    def test_foreign_token_is_denied_before_validation_or_analysis(self):
        self.assert_denied(self.analyze(self.client_a, self.token_b))
        self.assert_denied(self.analyze(self.client_b, self.token_a, privacy_confirmed=""))
        self.assert_denied(self.analyze(app.test_client(), self.token_b))
        self.analyze_project.assert_not_called()

    def test_owner_can_repeat_result_but_other_client_cannot_open_cached_result(self):
        for _ in range(2):
            response = self.analyze(self.client_a, self.token_a)
            self.assertEqual(response.status_code, 200)
            self.assertIn("Тестовий аналіз", response.text)
            self.assertEqual(response.text.count("<td>7</td>"), 5)

        self.assert_denied(self.analyze(self.client_b, self.token_a))
        self.analyze_project.assert_called_once()
        self.assertEqual(
            set(self.analyze_project.call_args.kwargs),
            {"project_title", "teacher_requirements", "project_text", "criteria"},
        )

    def test_expired_record_is_gone_even_for_owner(self):
        created = assessments[self.token_a]["created"]
        with patch("app.monotonic", return_value=created + ASSESSMENT_TTL):
            response = self.analyze(self.client_a, self.token_a)
        self.assertEqual(response.status_code, 410)
        self.assertNotIn(self.token_a, assessments)
        self.assertNotIn("Проєкт учня А", response.text)
        self.analyze_project.assert_not_called()


    def test_full_storage_preserves_active_records_from_both_sessions(self):
        with patch("app.MAX_ASSESSMENTS", 2):
            response = self.submit_assessment(self.client_b, "Нова самооцінка")
        self.assertEqual(response.status_code, 503)
        self.assertIn("Сховище самооцінок тимчасово заповнене", response.text)
        self.assertIn('value="Нова самооцінка"', response.text)
        self.assertEqual(set(assessments), {self.token_a, self.token_b})

        original = self.analyze(self.client_a, self.token_a)
        self.assertEqual(original.status_code, 200)
        self.assertIn("Проєкт учня А", original.text)

    def test_expiration_frees_capacity_for_new_records(self):
        created = assessments[self.token_b]["created"]
        with patch("app.monotonic", return_value=created + ASSESSMENT_TTL):
            with patch("app.MAX_ASSESSMENTS", 2):
                new_token = self.create_assessment(self.client_b, "Нова самооцінка")
        self.assertEqual(set(assessments), {new_token})
