from collections.abc import Mapping


def analyze_project(
    project_text: str,
    teacher_requirements: str,
    criteria: Mapping[str, str],
) -> dict:
    """Контракт майбутнього аналізу. Критерії містять лише назви за ідентифікаторами."""
    # Тут можна додати серверний виклик Gemini. Самооцінки не входять у параметри.
    return {
        "status": "not_configured",
        "criteria": {
            key: {"label": label, "score": None, "feedback": None}
            for key, label in criteria.items()
        },
    }
