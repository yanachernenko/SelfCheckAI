from flask import Flask, render_template, request

app = Flask(__name__)

CRITERIA = {
    "accuracy": "Правильність та точність",
    "completeness": "Обсяг та повнота",
    "requirements": "Дотримання вимог",
    "depth": "Глибина розкриття теми",
    "clarity": "Зрозумілість та чіткість",
}

REFLECTION_QUESTIONS = {
    "satisfaction": (
        "Задоволення результатом",
        {"low": "Не дуже", "medium": "Частково", "high": "Дуже"},
    ),
    "confidence": (
        "Упевненість у володінні матеріалом",
        {"low": "Невпевнено", "medium": "Достатньо", "high": "Впевнено"},
    ),
    "effort": (
        "Докладені зусилля",
        {"low": "Небагато", "medium": "Помірно", "high": "Багато"},
    ),
}

REQUIRED_TEXT_FIELDS = {
    "project_title": "Назва проєкту",
    "teacher_requirements": "Завдання та вимоги вчителя",
    "project_text": "Текст виконаної роботи",
}


@app.get("/")
def index():
    return render_template("index.html", values={})


@app.post("/evaluate")
def evaluate():
    values = request.form
    errors = []
    project = {}

    # Перевіряємо дані на сервері навіть тоді, коли форму перевірив браузер.
    for field, label in REQUIRED_TEXT_FIELDS.items():
        project[field] = values.get(field, "").strip()
        if not project[field]:
            errors.append(f"Заповни поле «{label}».")

    if len(project["project_title"]) > 150:
        errors.append("Назва проєкту має містити щонайбільше 150 символів.")

    scores = []
    for key, label in CRITERIA.items():
        raw_score = values.get(f"score_{key}", "")
        if raw_score not in {str(score) for score in range(13)}:
            errors.append(f"Обери цілий бал від 0 до 12 для критерію «{label}».")
            continue
        scores.append({
            "label": label,
            "score": int(raw_score),
            "reason": values.get(f"reason_{key}", "").strip(),
        })

    reflection = []
    for field, (label, choices) in REFLECTION_QUESTIONS.items():
        answer = values.get(field)
        if answer not in choices:
            errors.append(f"Обери відповідь у блоці «{label}».")
            continue
        reflection.append({"label": label, "answer": choices[answer]})

    if errors:
        return render_template("index.html", values=values, errors=errors), 400

    # Майбутній аналіз ШІ отримає лише текст, вимоги та перелік критеріїв.
    assessment = {"project": project, "scores": scores, "reflection": reflection}
    return render_template("result.html", assessment=assessment)


@app.after_request
def prevent_assessment_caching(response):
    if request.endpoint == "evaluate":
        response.headers["Cache-Control"] = "no-store"
    return response
