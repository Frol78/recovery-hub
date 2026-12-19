import os
import json
import math
from datetime import datetime, timedelta
from functools import wraps

from flask import Flask, render_template, request, jsonify, Response
from flask_sqlalchemy import SQLAlchemy
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

basedir = os.path.abspath(os.path.dirname(__file__))

if os.environ.get("DATA_DIR"):
    DATA_DIR = os.environ["DATA_DIR"]
elif os.path.isdir("/data"):
    DATA_DIR = "/data"
else:
    DATA_DIR = basedir

os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "recovery.db")

app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + DB_PATH
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-key-change-in-production")

# Настройка логина и пароля
AUTH_USER = os.environ.get("AUTH_USER", "Evgeniy")
AUTH_PASS = os.environ.get("AUTH_PASS", "04_07_1993$")

try:
    app.json.ensure_ascii = False
except AttributeError:
    app.config["JSON_AS_ASCII"] = False

db = SQLAlchemy(app)

# ==========================================
# ВЕСА ФАКТОРОВ ВЫЗДОРОВЛЕНИЯ (УМНЫЙ СКОРИНГ)
# ==========================================
BOOSTER_WEIGHTS = {
    "physics_action": 35,
    "cbt_written": 25,
    "clean_victory": 30,
    "coding_flow": 15,
    "body_care": 15,
    "Здоровый сон (режим в норме)": 15,
    "Продуктивный кодинг": 15,
    "Спорт / Тело / Йога": 15,
    "Чистый день без кофе": 10,
}

TRAP_WEIGHTS = {
    "micro_slip": -30,
    "loneliness_pity": -20,
    "news_overload": -15,
    "coding_frustration": -10,
    "sleep_disrupt": -10,
    "Кофеин-триггер (тревога)": -10,
    "Сбой сна (долгий/поздний)": -10,
    "Боль в спине / Остеохондроз": -15,
    "Жалость к себе": -20,
    "Тупняк за ноутом / Прокрастинация": -10,
}

# ==========================================
# ТЕКСТЫ СИМУЛЯТОРА РАЗВИЛКИ
# ==========================================
FORECAST_META = {
    "horizon_default": 30,
    "horizon_max": 180,
    "series": {
        "strength": {"label": "Путь силы", "desc": "Реальность, если выстоишь и не заплатишь зависимости"},
        "slip":     {"label": "Путь срыва", "desc": "Реальность, если сдашься прямо сейчас"},
        "mirage":   {"label": "Мираж зависимости", "desc": "То, что она обещает в момент тяги"},
    },
    "slip_consequences": [
        {"icon": "📉", "title": "Дофаминовая яма", "text": "10 минут фантомного кайфа — и 3–5 дней серости."},
        {"icon": "⚡", "title": "Сосуды и потенция", "text": "Хронический перегруз дофамином бьет по сосудам."},
        {"icon": "🧠", "title": "Укрепление старой связи", "text": "Каждый срыв протаптывает дорожку глубже."},
        {"icon": "⏳", "title": "Обнуление серии", "text": "Счётчик чистого времени уходит в ноль."},
        {"icon": "🪞", "title": "Удар по самооценке", "text": "Стыд, торг, обесценивание себя."},
        {"icon": "🎯", "title": "Крадёт дни у цели", "text": "День, отданный зависимости, не вложен в себя."},
    ],
    "strength_gains": [
        {"icon": "🛡️", "title": "Связь слабеет", "text": "Дорожка сужается — в следующий раз тянуть будет тише."},
        {"icon": "🔥", "title": "Энергия остаётся в тебе", "text": "Ясность в голове и силы для дела."},
        {"icon": "🎯", "title": "+1 день к цели", "text": "Ты ближе к цели ровно на сутки."},
        {"icon": "🧱", "title": "Тренировка характера", "text": "Каждый пройденный шторм — это подход к штанге для воли."},
        {"icon": "🌈", "title": "Возврат красок", "text": "Реальность отдаёт вкус жизни обратно."},
        {"icon": "🪞", "title": "Самоуважение", "text": "Утром ты смотришь в зеркало без омерзения."},
    ],
}


def require_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = request.authorization
        if not auth or auth.username != AUTH_USER or auth.password != AUTH_PASS:
            return Response(
                "Доступ ограничен. Требуется авторизация.",
                401,
                {"WWW-Authenticate": 'Basic realm="Recovery Hub Login Required"'}
            )
        return f(*args, **kwargs)
    return decorated


class Profile(db.Model):
    __tablename__ = "profile"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    days = db.Column(db.Integer, default=0)
    slips_avoided = db.Column(db.Integer, default=0)
    start_time = db.Column(db.String(100), nullable=True)


class CbtRecord(db.Model):
    __tablename__ = "cbt_record"
    id = db.Column(db.Integer, primary_key=True)
    category = db.Column(db.String(100), nullable=False)
    automatic_thought = db.Column(db.Text, nullable=False)
    rational_response = db.Column(db.Text, nullable=False)
    date = db.Column(db.String(50), nullable=False)
    bad_sleep = db.Column(db.Boolean, default=False)
    back_pain = db.Column(db.Boolean, default=False)
    isolation = db.Column(db.Boolean, default=False)


class Letter(db.Model):
    __tablename__ = "letter"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    content = db.Column(db.Text, nullable=False)
    date = db.Column(db.String(50), nullable=False)


class WorkoutRecord(db.Model):
    __tablename__ = "workout_record"
    id = db.Column(db.Integer, primary_key=True)
    workout_type = db.Column(db.String(100), nullable=False)
    exercise_name = db.Column(db.String(150), nullable=False)
    reps_data = db.Column(db.String(100), nullable=False)
    date = db.Column(db.String(50), nullable=False)


class StrategyBoard(db.Model):
    __tablename__ = "strategy_board"
    id = db.Column(db.Integer, primary_key=True)
    content = db.Column(db.Text, default="")


class DayMark(db.Model):
    __tablename__ = "day_mark"
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.String(10), unique=True, index=True, nullable=False)
    status = db.Column(db.String(10), nullable=True)
    note = db.Column(db.Text, default="")


class BalanceLog(db.Model):
    __tablename__ = "balance_log"
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.String(10), unique=True, index=True, nullable=False)
    index = db.Column(db.Integer, default=0)
    boosters = db.Column(db.Integer, default=0)
    traps = db.Column(db.Integer, default=0)
    boosters_detail = db.Column(db.String(255), default="")
    traps_detail = db.Column(db.String(255), default="")


class DailyGoal(db.Model):
    __tablename__ = "daily_goal"
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.String(10), nullable=False, index=True)
    text = db.Column(db.String(255), nullable=False)
    completed = db.Column(db.Boolean, default=False)


class LifeGoal(db.Model):
    __tablename__ = "life_goal"
    id = db.Column(db.Integer, primary_key=True)
    age = db.Column(db.Integer, default=33)
    past_dependencies = db.Column(db.Text, default="[]")
    current_dependency = db.Column(db.String(150), default="")
    dependency_gives = db.Column(db.Text, default="")
    goal_title = db.Column(db.String(200), default="")
    goal_description = db.Column(db.Text, default="")
    goal_days_target = db.Column(db.Integer, default=365)
    started_at = db.Column(db.String(100), nullable=True)
    updated_at = db.Column(db.String(100), nullable=True)


class GoalStep(db.Model):
    __tablename__ = "goal_step"
    id = db.Column(db.Integer, primary_key=True)
    text = db.Column(db.String(255), nullable=False)
    weight = db.Column(db.Integer, default=1)
    done = db.Column(db.Boolean, default=False)
    date = db.Column(db.String(50), nullable=False)


class UrgeLog(db.Model):
    __tablename__ = "urge_log"
    id = db.Column(db.Integer, primary_key=True)
    ts = db.Column(db.String(50), nullable=False)
    day = db.Column(db.String(10), nullable=False, index=True)
    intensity = db.Column(db.Integer, default=5)
    trigger = db.Column(db.String(255), default="")
    note = db.Column(db.Text, default="")
    choice = db.Column(db.String(15), default="pending")
    resolved_at = db.Column(db.String(50), default="")
    days_at_stake = db.Column(db.Integer, default=0)

# Новая модель для Аксиом
class DailyAxiom(db.Model):
    __tablename__ = "daily_axiom"
    id = db.Column(db.Integer, primary_key=True)
    text = db.Column(db.String(255), nullable=False)
    category = db.Column(db.String(50), default="Мышление")


def _ensure_column(table, column, ddl_type):
    try:
        with db.engine.connect() as conn:
            conn.execute(db.text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}"))
            conn.commit()
    except Exception:
        pass


def _sqlite_type_for(column):
    try:
        py = column.type.python_type
    except Exception:
        return "TEXT"
    if py is bool: return "BOOLEAN"
    if py is int: return "INTEGER"
    if py is float: return "REAL"
    return "TEXT"


def _default_clause(column):
    t = _sqlite_type_for(column)
    return " DEFAULT 0" if t in ("INTEGER", "REAL", "BOOLEAN") else " DEFAULT ''"


def sync_schema():
    added = []
    try:
        inspector = db.inspect(db.engine)
        for model in db.Model.__subclasses__():
            table = getattr(model, "__tablename__", None)
            if not table: continue
            try:
                if not inspector.has_table(table): continue
                existing = {c["name"] for c in inspector.get_columns(table)}
            except Exception: continue
            for column in model.__table__.columns:
                if column.name in existing: continue
                ddl = _sqlite_type_for(column) + _default_clause(column)
                try:
                    with db.engine.connect() as conn:
                        conn.execute(db.text(f'ALTER TABLE "{table}" ADD COLUMN "{column.name}" {ddl}'))
                        conn.commit()
                    added.append(table + "." + column.name)
                except Exception as e:
                    print(f"⚠️ Не удалось добавить {table}.{column.name}: {e}")
    except Exception as e:
        print(f"⚠️ Сверка схемы пропущена: {e}")
    return added


with app.app_context():
    db.create_all()
    sync_schema()
    _ensure_column("cbt_record", "bad_sleep", "BOOLEAN DEFAULT 0")
    _ensure_column("cbt_record", "back_pain", "BOOLEAN DEFAULT 0")
    _ensure_column("cbt_record", "isolation", "BOOLEAN DEFAULT 0")

print("✅ База готова:", DB_PATH)

# ==========================================
# МАРШРУТЫ
# ==========================================

# ... [Остальные функции-хелперы остаются без изменений] ...

# Добавь это в секцию МАРШРУТОВ:

@app.route("/api/axioms", methods=["GET", "POST"])
@require_auth
def api_axioms():
    if request.method == "POST":
        data = request.get_json()
        new_axiom = DailyAxiom(
            text=data.get("text", "").strip(),
            category=data.get("category", "Мышление")
        )
        db.session.add(new_axiom)
        db.session.commit()
    axioms = DailyAxiom.query.all()
    return jsonify([{"id": a.id, "text": a.text, "category": a.category} for a in axioms])

@app.route("/api/axioms/delete", methods=["POST"])
@require_auth
def delete_axiom():
    data = request.get_json()
    a = db.session.get(DailyAxiom, data.get("id"))
    if a:
        db.session.delete(a)
        db.session.commit()
    return jsonify({"ok": True})

# ... [Остальные маршруты] ...

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=False)
