import os
from collections import OrderedDict
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from dotenv import load_dotenv
from flask import Flask, render_template, request, session

from ai_service import (
    MAX_PROJECT_LENGTH,
    MAX_REQUIREMENTS_LENGTH,
    AnalysisError,
    analyze_project,
)

load_dotenv()

app = Flask(__name__)
session_secret = os.getenv("FLASK_SECRET_KEY", "").strip()
if len(session_secret) < 32:
    raise RuntimeError(
        "Задай FLASK_SECRET_KEY у .env або в середовищі. "
        "Потрібен випадковий ключ завдовжки щонайменше 32 символи."
    )

app.config.update(
    SECRET_KEY=session_secret,
    MAX_CONTENT_LENGTH=1_000_000,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("FLASK_SESSION_COOKIE_SECURE") == "1",
)

# Записи тимчасово зберігаються за токеном і належать браузерній сесії.
ASSESSMENT_TTL = 30 * 60
MAX_ASSESSMENTS = 50
assessments = OrderedDict()
assessments_lock = Lock()

CRITERIA = {
    "accuracy": "Правильність та точність",
    "completeness": "Обсяг та повнота",
    "requirements": "Дотримання вимог",
    "depth": "Глибина розкриття теми",
    "clarity": "Зрозумілість та чіткість",
}

CRITERION_DESCRIPTIONS = {
    "accuracy": "Вірність розв’язків і фактів, відсутність помилок.",
    "completeness": "Повнота виконання всіх частин завдання.",
    "requirements": "Відповідність інструкціям учителя.",
    "depth": "Змістовність і використання додаткової інформації.",
    "clarity": "Логічність викладу й доступність пояснення.",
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


@app.before_request
def discard_expired_assessments():
    with assessments_lock:
        now = monotonic()
        while assessments:
            oldest = next(iter(assessments.values()))
            if oldest["created"] + ASSESSMENT_TTL > now:
                break
            assessments.popitem(last=False)


@app.errorhandler(413)
def request_too_large(_error):
    return render_template(
        "index.html", values={}, errors=["Запит завеликий. Скороти текст і спробуй ще раз."]
    ), 413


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

    for field, limit in (
        ("project_text", MAX_PROJECT_LENGTH),
        ("teacher_requirements", MAX_REQUIREMENTS_LENGTH),
    ):
        if len(project[field]) > limit:
            errors.append(f"Поле «{REQUIRED_TEXT_FIELDS[field]}» має містити до {limit} символів.")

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

    assessment = {"project": project, "scores": scores, "reflection": reflection}
    session_id = session.get("assessment_session_id")
    if session_id is None:
        session_id = token_urlsafe(32)
        session["assessment_session_id"] = session_id

    token = token_urlsafe(32)
    with assessments_lock:
        storage_full = len(assessments) >= MAX_ASSESSMENTS
        if not storage_full:
            assessments[token] = {
                "created": monotonic(),
                "session_id": session_id,
                "assessment": assessment,
                "analysis": None,
                "analysis_lock": Lock(),
            }

    if storage_full:
        return render_template(
            "index.html",
            values=values,
            errors=["Сховище самооцінок тимчасово заповнене. Спробуй надіслати форму пізніше."],
        ), 503

    return render_template("result.html", assessment=assessment, token=token)


@app.post("/analyze")
def analyze():
    token = request.form.get("assessment_token", "")
    with assessments_lock:
        record = assessments.get(token)
    if record is None:
        return render_template(
            "index.html",
            values={},
            errors=["Час зберігання самооцінки минув. Заповни форму ще раз."],
        ), 410

    # Перевіряємо належність до читання даних, показу результату або виклику ШІ.
    if session.get("assessment_session_id") != record["session_id"]:
        return render_template(
            "index.html",
            values={},
            errors=["Ця самооцінка недоступна в поточній сесії."],
        ), 403

    assessment = record["assessment"]
    if request.form.get("privacy_confirmed") != "yes":
        return render_template(
            "result.html", assessment=assessment, token=token,
            analysis_error="Підтвердь, що робота знеособлена або тестова.",
        ), 400
    project = assessment["project"]
    criteria = {label: CRITERION_DESCRIPTIONS[key] for key, label in CRITERIA.items()}
    try:
        with record["analysis_lock"]:
            if record["analysis"] is None:
                # Передаємо тільки ці чотири значення. Самооцінки лишаються у Flask.
                record["analysis"] = analyze_project(
                    project_title=project["project_title"],
                    teacher_requirements=project["teacher_requirements"],
                    project_text=project["project_text"],
                    criteria=criteria,
                )
            analysis = record["analysis"]
    except AnalysisError as error:
        return render_template(
            "result.html", assessment=assessment, token=token, analysis_error=str(error)
        ), 503

    ai_scores = {item.criterion: item.score for item in analysis.criteria}
    comparison = [
        {
            "criterion": item["label"],
            "student_score": item["score"],
            "ai_score": ai_scores[item["label"]],
            "difference": abs(item["score"] - ai_scores[item["label"]]),
        }
        for item in assessment["scores"]
    ]
    return render_template(
        "result.html", assessment=assessment, analysis=analysis, comparison=comparison
    )


@app.after_request
def prevent_assessment_caching(response):
    if request.endpoint in {"evaluate", "analyze"}:
        response.headers["Cache-Control"] = "no-store"
    return response
