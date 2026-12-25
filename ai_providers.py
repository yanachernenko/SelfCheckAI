"""Контракт провайдерів та локальні тестові дані."""

import json
from typing import Protocol


class AnalysisProvider(Protocol):
    def generate_json(self, *, instructions: str, prompt: str, schema: dict) -> str:
        """Повертає JSON-відповідь для перевірки в сервісі оцінювання."""
        ...


class TestProvider:
    def generate_json(self, *, instructions: str, prompt: str, schema: dict) -> str:
        # Назви критеріїв беруться із запиту. Текст роботи тут не оцінюється.
        criteria = json.loads(prompt)["criteria"]
        examples = (
            (8, "Приклад пояснення точності.", "Зразок: у таблиці наведено одиниці вимірювання.", "Звір одиниці вимірювання."),
            (9, "Приклад пояснення повноти.", "Зразок: робота має вступ і висновок.", "Перевір, чи виконано всі частини завдання."),
            (10, "Приклад пояснення дотримання вимог.", "Зразок: наведено список джерел.", "Зістав кожну вимогу з відповідним фрагментом роботи."),
            (7, "Приклад пояснення глибини.", "Зразок: наведено один приклад.", "Додай порівняння або другий приклад."),
            (11, "Приклад пояснення чіткості.", "Зразок: висновок викладено окремим абзацом.", "Поясни незнайомі читачеві терміни."),
        )
        return json.dumps(
            {
                "criteria": [
                    {
                        "criterion": name,
                        "score": score,
                        "explanation": explanation,
                        "evidence": [evidence],
                        "recommendation": recommendation,
                    }
                    for name, (score, explanation, evidence, recommendation)
                    in zip(criteria, examples, strict=True)
                ],
                "overall_comment": "Тестова відповідь із заздалегідь підготовленими балами.",
                "limitations": ["Бали й докази демонстраційні. Роботу учня не оцінювали."],
            },
            ensure_ascii=False,
        )


PROVIDERS: dict[str, AnalysisProvider] = {"test": TestProvider()}
