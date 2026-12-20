import os
import json
import math
import random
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
        {"icon": "📉", "title": "Дофаминовая яма",
         "text": "10 минут фантомного кайфа — и 3–5 дней серости. Ничего не радует: ни музыка, ни код, ни люди."},
        {"icon": "⚡", "title": "Сосуды и потенция",
         "text": "Хронический перегруз дофамином и сосудистый спазм бьют по эрекции. Это физиология, а не миф, и лечится она только воздержанием."},
        {"icon": "🧠", "title": "Укрепление старой связи",
         "text": "Каждый срыв протаптывает нейронную дорожку глубже. В следующий раз тянуть будет сильнее и быстрее."},
        {"icon": "⏳", "title": "Обнуление серии",
         "text": "Счётчик чистого времени уходит в ноль. Всё, что наработал днями, стирается за одну секунду."},
        {"icon": "🪞", "title": "Удар по самооценке",
         "text": "Стыд, торг, обесценивание себя. Ты снова тот, кто не держит слово даже перед самим собой."},
        {"icon": "🎯", "title": "Крадёт дни у цели",
         "text": "Счётчик пути не обнулится — цель остаётся твоей опорой. Но время срыва не вернуть: день, отданный зависимости, не вложен в себя. Счётчик идёт, а ты топчешься."},
    ],
    "strength_gains": [
        {"icon": "🛡️", "title": "Связь слабеет",
         "text": "Ты не заплатил зависимости. Дорожка сужается, а не расширяется — в следующий раз тянуть будет тише."},
        {"icon": "🔥", "title": "Энергия остаётся в тебе",
         "text": "Тестостерон, чувствительность рецепторов, ясность в голове — всё это остаётся в теле, а не сливается в унитаз."},
        {"icon": "🎯", "title": "+1 день к цели",
         "text": "Ты ближе к цели ровно на сутки. Сухие цифры, которые без пафоса складываются в новую жизнь."},
        {"icon": "🧱", "title": "Тренировка характера",
         "text": "Каждый пройденный шторм — это подход к штанге для воли. Ты становишься тем, кто держит слово."},
        {"icon": "🌈", "title": "Возврат красок",
         "text": "Реальность отдаёт обратно вкус: еда, музыка, работа, люди снова цепляют по-настоящему."},
        {"icon": "🪞", "title": "Самоуважение",
         "text": "Утром ты смотришь в зеркало без омерзения. Это дороже любого фантомного кайфа."},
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


# ---------- НОВОЕ: фундамент судьбы ----------
class LifeGoal(db.Model):
    """Глобальная карта: кто я, откуда иду, куда иду."""
    __tablename__ = "life_goal"
    id = db.Column(db.Integer, primary_key=True)
    age = db.Column(db.Integer, default=33)
    past_dependencies = db.Column(db.Text, default="[]")   # JSON-список пройденного
    current_dependency = db.Column(db.String(150), default="")
    dependency_gives = db.Column(db.Text, default="")      # что она даёт / от чего ухожу
    goal_title = db.Column(db.String(200), default="")
    goal_description = db.Column(db.Text, default="")
    goal_days_target = db.Column(db.Integer, default=365)
    started_at = db.Column(db.String(100), nullable=True)
    updated_at = db.Column(db.String(100), nullable=True)


class GoalStep(db.Model):
    """Конкретные шаги, которые ты реально сделал в сторону цели."""
    __tablename__ = "goal_step"
    id = db.Column(db.Integer, primary_key=True)
    text = db.Column(db.String(255), nullable=False)
    weight = db.Column(db.Integer, default=1)
    done = db.Column(db.Boolean, default=False)
    date = db.Column(db.String(50), nullable=False)


class UrgeLog(db.Model):
    """Точка выбора: накрыла тяга — что выбрал."""
    __tablename__ = "urge_log"
    id = db.Column(db.Integer, primary_key=True)
    ts = db.Column(db.String(50), nullable=False)          # ISO timestamp
    day = db.Column(db.String(10), nullable=False, index=True)
    intensity = db.Column(db.Integer, default=5)           # 1..10
    trigger = db.Column(db.String(255), default="")
    note = db.Column(db.Text, default="")
    choice = db.Column(db.String(15), default="pending")   # pending / strength / slip
    resolved_at = db.Column(db.String(50), default="")
    days_at_stake = db.Column(db.Integer, default=0)


# ---------- НОВОЕ: аксиомы (правила, о которых нельзя забывать) ----------
class DailyAxiom(db.Model):
    __tablename__ = "daily_axiom"
    id = db.Column(db.Integer, primary_key=True)
    text = db.Column(db.String(255), nullable=False)
    category = db.Column(db.String(50), default="Мышление")


# ---------- НОВОЕ (3.2): СПОРТ — БАЗА УПРАЖНЕНИЙ, ТРЕНИРОВКИ, УПРАЖНЕНИЕ ДНЯ ----------
class Exercise(db.Model):
    """Каталог упражнений для конструктора тренировок."""
    __tablename__ = "exercise"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    group = db.Column(db.String(20), default="arms")              # arms / legs / yoga
    workout_type = db.Column(db.String(20), default="strength")   # strength / yoga
    created_at = db.Column(db.String(50), default="")


class DayExercise(db.Model):
    """Отдельный список «упражнение по дню». С базой тренировок не связан."""
    __tablename__ = "day_exercise"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    created_at = db.Column(db.String(50), default="")


class DayExerciseLog(db.Model):
    """Какое упражнение дня выпало в конкретную дату и сделано ли оно."""
    __tablename__ = "day_exercise_log"
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.String(10), index=True, nullable=False)
    name = db.Column(db.String(200), default="")
    done = db.Column(db.Boolean, default=False)
    reps = db.Column(db.String(100), default="")
    updated_at = db.Column(db.String(50), default="")


class WorkoutSession(db.Model):
    """Зафиксированная тренировка: силовая или йога."""
    __tablename__ = "workout_session"
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.String(10), index=True, nullable=False)
    wtype = db.Column(db.String(20), default="strength")   # strength / yoga
    created_at = db.Column(db.String(50), default="")


class SessionItem(db.Model):
    """Упражнение внутри тренировки."""
    __tablename__ = "session_item"
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, index=True, nullable=False)
    name = db.Column(db.String(150), nullable=False)
    group = db.Column(db.String(20), default="arms")
    reps = db.Column(db.String(100), default="")
    done = db.Column(db.Boolean, default=True)


def _ensure_column(table, column, ddl_type):
    """Безопасно добавляет колонку в существующую таблицу. Ничего не удаляет."""
    try:
        with db.engine.connect() as conn:
            conn.execute(db.text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}"))
            conn.commit()
    except Exception:
        pass


def _sqlite_type_for(column):
    """Простой SQLite-тип под колонку модели (для ALTER TABLE)."""
    try:
        py = column.type.python_type
    except Exception:
        return "TEXT"
    if py is bool:
        return "BOOLEAN"
    if py is int:
        return "INTEGER"
    if py is float:
        return "REAL"
    return "TEXT"


def _default_clause(column):
    """Значение по умолчанию, чтобы старые строки не остались NULL."""
    t = _sqlite_type_for(column)
    return " DEFAULT 0" if t in ("INTEGER", "REAL", "BOOLEAN") else " DEFAULT ''"


def sync_schema():
    """Приводит существующую базу к текущим моделям (добавляет только недостающие колонки)."""
    added = []
    try:
        inspector = db.inspect(db.engine)
        for model in db.Model.__subclasses__():
            table = getattr(model, "__tablename__", None)
            if not table:
                continue
            try:
                if not inspector.has_table(table):
                    continue
                existing = {c["name"] for c in inspector.get_columns(table)}
            except Exception:
                continue
            for column in model.__table__.columns:
                if column.name in existing:
                    continue
                ddl = _sqlite_type_for(column) + _default_clause(column)
                try:
                    with db.engine.connect() as conn:
                        conn.execute(db.text(
                            'ALTER TABLE "' + table + '" ADD COLUMN "' + column.name + '" ' + ddl
                        ))
                        conn.commit()
                    added.append(table + "." + column.name)
                except Exception as e:
                    print("⚠️ Не удалось добавить " + table + "." + column.name + ":", e)
    except Exception as e:
        print("⚠️ Сверка схемы пропущена:", e)
    if added:
        print("🔧 Дописаны недостающие колонки:", ", ".join(added))
    return added


with app.app_context():
    db.create_all()
    sync_schema()
    _ensure_column("cbt_record", "bad_sleep", "BOOLEAN DEFAULT 0")
    _ensure_column("cbt_record", "back_pain", "BOOLEAN DEFAULT 0")
    _ensure_column("cbt_record", "isolation", "BOOLEAN DEFAULT 0")

print("✅ База данных готова:", DB_PATH)


# ==========================================
# ХЕЛПЕРЫ
# ==========================================
def today_str():
    return datetime.now().strftime("%Y-%m-%d")


def get_profile():
    return Profile.query.first()


def get_life_goal():
    return LifeGoal.query.first()


def get_board():
    board = StrategyBoard.query.first()
    if not board:
        board = StrategyBoard(content="1. Беречь спину, избегать осевых нагрузок\n2. Фокус на глубокие мышцы кора\n3. Регулярная растяжка и разминка")
        db.session.add(board)
        db.session.commit()
    return board


def parse_slip_note(note_str):
    if not note_str:
        return None
    try:
        data = json.loads(note_str)
        if isinstance(data, dict) and "trigger" in data:
            return data
    except (json.JSONDecodeError, TypeError):
        pass
    return None


def target_days():
    goal = get_life_goal()
    if goal and goal.goal_days_target:
        return max(1, int(goal.goal_days_target))
    return 365


def goal_days_in():
    """Сколько дней идёт текущая глобальная цель."""
    goal = get_life_goal()
    started = None
    if goal and goal.started_at:
        try:
            started = datetime.fromisoformat(goal.started_at)
        except (ValueError, TypeError):
            started = None
    if started is None:
        profile = get_profile()
        if profile and profile.start_time:
            try:
                started = datetime.fromisoformat(profile.start_time)
            except (ValueError, TypeError):
                started = None
    if started is None:
        return 0
    return max(0, (datetime.now() - started).days)


def apply_slip(note_text):
    """Один общий путь срыва: помечаем день и обнуляем таймер."""
    day = today_str()
    mark = DayMark.query.filter_by(day=day).first()
    if mark is None:
        mark = DayMark(day=day, note="")
        db.session.add(mark)
    mark.status = "slip"
    mark.note = note_text

    profile = get_profile()
    if profile:
        profile.start_time = datetime.now().isoformat()
        profile.days = 0
    return mark


def life_goal_payload():
    goal = get_life_goal()
    if goal is None:
        return None
    try:
        past = json.loads(goal.past_dependencies or "[]")
        if not isinstance(past, list):
            past = []
    except (json.JSONDecodeError, TypeError):
        past = []
    days_in = goal_days_in()
    tgt = target_days()
    return {
        "age": goal.age or 33,
        "past_dependencies": past,
        "current_dependency": goal.current_dependency or "",
        "dependency_gives": goal.dependency_gives or "",
        "goal_title": goal.goal_title or "",
        "goal_description": goal.goal_description or "",
        "goal_days_target": tgt,
        "started_at": goal.started_at,
        "updated_at": goal.updated_at,
        "days_in": days_in,
        "progress_pct": round(min(100.0, 100.0 * days_in / tgt), 1) if tgt else 0.0,
    }


# ==========================================
# ПРОГНОЗНЫЙ ДВИЖОК (ТРИ КРИВЫЕ)
# ==========================================
def _strength_value(t, target):
    if target <= 0:
        target = 365
    return 100.0 * (1.0 - math.exp(-2.4 * t / float(target)))


def _mirage_curve(start_val, horizon):
    floor = -45.0
    peak = min(100.0, start_val + 15.0)
    out = []
    for d in range(horizon + 1):
        if d == 0:
            out.append(round(start_val, 2))
        elif d == 1:
            out.append(round(peak, 2))
        elif d == 2:
            out.append(round(start_val - 5.0, 2))
        else:
            k = 2.4 * (d - 2) / max(1.0, horizon / 3.0)
            out.append(round(max(floor, start_val - 5.0 - (start_val + 5.0 - floor) * (1.0 - math.exp(-k))), 2))
    return out


def _slip_curve(start_val, horizon):
    floor = -20.0
    out = []
    for d in range(horizon + 1):
        if d == 0:
            out.append(round(start_val, 2))
        else:
            k = 2.2 * d / max(1.0, horizon / 2.5)
            out.append(round(max(floor, floor + (start_val - floor) * math.exp(-k)), 2))
    return out


def build_forecast(horizon=30, start_val=None, target=None):
    if start_val is None:
        start_val = min(100.0, round(100.0 * goal_days_in() / max(1, target_days()), 2))
    if target is None:
        target = target_days()
    horizon = max(1, min(int(horizon), FORECAST_META["horizon_max"]))

    strength, slip, mirage = [], [], []
    for d in range(horizon + 1):
        strength.append(round(_strength_value(goal_days_in() + d, target), 2))
    slip = _slip_curve(start_val, horizon)
    mirage = _mirage_curve(start_val, horizon)

    return {
        "ok": True,
        "horizon": horizon,
        "start_value": start_val,
        "target_days": target,
        "days_in": goal_days_in(),
        "labels": [f"+{d}д" for d in range(horizon + 1)],
        "series": {"strength": strength, "slip": slip, "mirage": mirage},
        "meta": FORECAST_META,
    }


def compute_risk():
    factors = []
    score = 0.0

    logs = BalanceLog.query.order_by(BalanceLog.day.desc()).limit(3).all()
    if logs:
        avg_index = sum((l.index or 0) for l in logs) / float(len(logs))
        delta = max(-40.0, min(40.0, -avg_index * 0.9))
        score += delta
        factors.append({
            "label": f"Средний индекс стабильности за 3 дня: {round(avg_index, 1)}",
            "impact": round(delta, 1),
        })
    else:
        score += 8
        factors.append({"label": "Нет телеметрии баланса за последние дни", "impact": 8.0})

    profile = get_profile()
    days_in = goal_days_in()
    if days_in <= 3:
        score += 18
        factors.append({"label": f"Серия всего {days_in} дн. — самый хрупкий период", "impact": 18.0})
    elif days_in >= 30:
        score -= 10
        factors.append({"label": f"Серия {days_in} дн. — привычка укрепляется", "impact": -10.0})

    recent_urges = UrgeLog.query.order_by(UrgeLog.id.desc()).limit(7).all()
    if recent_urges:
        losses = sum(1 for u in recent_urges if u.choice == "slip")
        pend = sum(1 for u in recent_urges if u.choice == "pending")
        d = losses * 12 + pend * 5
        score += d
        factors.append({
            "label": f"Из последних {len(recent_urges)} точек выбора: срывов {losses}, нерешённых {pend}",
            "impact": round(d, 1),
        })

    last_cbt = CbtRecord.query.order_by(CbtRecord.id.desc()).limit(5).all()
    if last_cbt:
        bad_sleep = sum(1 for c in last_cbt if getattr(c, "bad_sleep", False))
        back = sum(1 for c in last_cbt if getattr(c, "back_pain", False))
        iso = sum(1 for c in last_cbt if getattr(c, "isolation", False))
        d = bad_sleep * 6 + back * 4 + iso * 5
        score += d
        if d:
            factors.append({
                "label": f"Телесный контекст (сон {bad_sleep}, спина {back}, одиночество {iso} из {len(last_cbt)})",
                "impact": round(d, 1),
            })

    if profile and (profile.slips_avoided or 0) > 0:
        d = -min(15.0, (profile.slips_avoided or 0) * 3.0)
        score += d
        factors.append({"label": f"Отбито атак: {profile.slips_avoided}", "impact": round(d, 1)})

    risk = int(max(0, min(100, round(50 + score))))
    if risk < 25:
        band = "низкий"
    elif risk < 50:
        band = "умеренный"
    elif risk < 75:
        band = "повышенный"
    else:
        band = "критический"

    return {"ok": True, "risk": risk, "band": band, "factors": factors}


# ==========================================
# СПОРТ (3.2): ХЕЛПЕРЫ
# ==========================================
def _dt_day(day_str):
    try:
        return datetime.strptime(day_str, "%Y-%m-%d")
    except (ValueError, TypeError):
        return datetime.now()


def pick_day_exercise(day=None, exclude=None):
    """Ротация по дню года: одна и та же «упражнялка» весь день."""
    day = day or today_str()
    pool = DayExercise.query.order_by(DayExercise.id.asc()).all()
    if not pool:
        return None
    if exclude:
        rest = [p for p in pool if p.name != exclude]
        if rest:
            pool = rest
    idx = _dt_day(day).timetuple().tm_yday % len(pool)
    return pool[idx]


def get_day_exercise_log(day=None, create=True):
    day = day or today_str()
    log = DayExerciseLog.query.filter_by(day=day).first()
    if log is not None:
        return log
    pick = pick_day_exercise(day)
    if pick is None or not create:
        return None
    log = DayExerciseLog(day=day, name=pick.name, done=False, reps="",
                         updated_at=datetime.now().isoformat())
    db.session.add(log)
    db.session.commit()
    return log


def day_exercise_payload():
    log = get_day_exercise_log(today_str())
    if log is None:
        return None
    return {"id": log.id, "day": log.day, "name": log.name,
            "done": bool(log.done), "reps": log.reps or ""}


def _pick_random(items, n):
    items = list(items)
    if n <= 0 or not items:
        return []
    if n >= len(items):
        return items
    return random.sample(items, n)


def build_workout(wtype, count):
    """Подбор тренировки: руки/ноги ~50/50 по количеству, либо йога."""
    count = max(1, min(20, int(count or 6)))
    wtype = "yoga" if wtype == "yoga" else "strength"
    items = []
    warning = ""

    if wtype == "yoga":
        pool = Exercise.query.filter_by(workout_type="yoga").order_by(Exercise.id.asc()).all()
        if not pool:
            return {"ok": False, "error": "В базе пока нет упражнений по йоге. Добавь их в «Базу упражнений»."}
        picked = _pick_random(pool, count)
        items = [{"name": e.name, "group": "yoga", "reps": ""} for e in picked]
        if len(items) < count:
            warning = "В базе йоги только " + str(len(items)) + " упр. — взял сколько есть."
    else:
        arms_pool = Exercise.query.filter_by(workout_type="strength", group="arms").order_by(Exercise.id.asc()).all()
        legs_pool = Exercise.query.filter_by(workout_type="strength", group="legs").order_by(Exercise.id.asc()).all()
        if not arms_pool and not legs_pool:
            return {"ok": False, "error": "В базе пока нет силовых упражнений. Добавь их в «Базу упражнений»."}

        arms_n = (count + 1) // 2
        legs_n = count - arms_n

        arms_pick = _pick_random(arms_pool, arms_n)
        legs_pick = _pick_random(legs_pool, legs_n)

        missing = count - len(arms_pick) - len(legs_pick)
        if missing > 0:
            used_arms = {e.id for e in arms_pick}
            used_legs = {e.id for e in legs_pick}
            spare = ([e for e in arms_pool if e.id not in used_arms] +
                     [e for e in legs_pool if e.id not in used_legs])
            for e in _pick_random(spare, missing):
                if e.group == "arms":
                    arms_pick.append(e)
                else:
                    legs_pick.append(e)

        items = ([{"name": e.name, "group": "arms", "reps": ""} for e in arms_pick] +
                 [{"name": e.name, "group": "legs", "reps": ""} for e in legs_pick])
        if len(items) < count:
            warning = "В базе не хватает упражнений: подобрано " + str(len(items)) + " из " + str(count) + "."

    random.shuffle(items)
    return {
        "ok": True,
        "wtype": wtype,
        "count": len(items),
        "arms": sum(1 for i in items if i["group"] == "arms"),
        "legs": sum(1 for i in items if i["group"] == "legs"),
        "yoga": sum(1 for i in items if i["group"] == "yoga"),
        "items": items,
        "warning": warning,
    }


def _sessions_with_items():
    sessions = WorkoutSession.query.order_by(WorkoutSession.day.asc(), WorkoutSession.id.asc()).all()
    by_sid = {}
    for it in SessionItem.query.all():
        by_sid.setdefault(it.session_id, []).append(it)
    out = []
    for s in sessions:
        out.append({
            "id": s.id, "day": s.day, "wtype": s.wtype, "created_at": s.created_at or "",
            "items": [
                {"id": it.id, "name": it.name, "group": it.group,
                 "reps": it.reps or "", "done": bool(it.done)}
                for it in by_sid.get(s.id, [])
            ],
        })
    return out


def workout_stats_payload():
    sessions = _sessions_with_items()
    today = datetime.now().date()
    days7 = {(today - timedelta(days=i)).isoformat() for i in range(7)}
    days30 = {(today - timedelta(days=i)).isoformat() for i in range(30)}

    def _done(s):
        return [i for i in s["items"] if i["done"]]

    total_sessions = len(sessions)
    strength_sessions = sum(1 for s in sessions if s["wtype"] == "strength")

    per_day = []
    for i in range(13, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        ds = [s for s in sessions if s["day"] == d]
        per_day.append({
            "day": d,
            "count": sum(len(_done(s)) for s in ds),
            "wtype": ds[-1]["wtype"] if ds else "",
        })

    top = {}
    for s in sessions:
        for it in _done(s):
            top[it["name"]] = top.get(it["name"], 0) + 1
    top_list = sorted(top.items(), key=lambda kv: (-kv[1], kv[0]))[:8]

    return {
        "total_sessions": total_sessions,
        "strength_sessions": strength_sessions,
        "yoga_sessions": total_sessions - strength_sessions,
        "total_items": sum(len(_done(s)) for s in sessions),
        "items_7": sum(len(_done(s)) for s in sessions if s["day"] in days7),
        "items_30": sum(len(_done(s)) for s in sessions if s["day"] in days30),
        "per_day": per_day,
        "top": [{"name": n, "count": c} for n, c in top_list],
        "day_exercises_done": DayExerciseLog.query.filter_by(done=True).count(),
        "last_wtype": sessions[-1]["wtype"] if sessions else "",
        "last_day": sessions[-1]["day"] if sessions else "",
    }


def activity_map():
    """Для календаря: day -> {s: силовых упр., y: йога-упр., d: упражнение дня сделано}."""
    act = {}
    counts = {}
    for it in SessionItem.query.all():
        counts[it.session_id] = counts.get(it.session_id, 0) + (1 if it.done else 0)
    for s in WorkoutSession.query.all():
        d = act.setdefault(s.day, {"s": 0, "y": 0, "d": False})
        if s.wtype == "yoga":
            d["y"] += counts.get(s.id, 0)
        else:
            d["s"] += counts.get(s.id, 0)
    for log in DayExerciseLog.query.filter_by(done=True).all():
        act.setdefault(log.day, {"s": 0, "y": 0, "d": False})["d"] = True
    return act


def state_payload():
    profile = get_profile()
    board = get_board()
    marks = DayMark.query.all()
    logs = BalanceLog.query.order_by(BalanceLog.day.asc()).all()
    cbt = CbtRecord.query.order_by(CbtRecord.id.desc()).all()
    letters = Letter.query.order_by(Letter.id.desc()).all()
    workouts = WorkoutRecord.query.order_by(WorkoutRecord.id.desc()).all()
    goals = DailyGoal.query.filter_by(day=today_str()).all()
    steps = GoalStep.query.order_by(GoalStep.id.desc()).all()
    urges = UrgeLog.query.order_by(UrgeLog.id.desc()).limit(30).all()
    axioms = DailyAxiom.query.order_by(DailyAxiom.id.asc()).all()

    marks_dict = {}
    for m in marks:
        marks_dict[m.day] = {
            "status": m.status,
            "note": m.note or "",
            "slip_analysis": parse_slip_note(m.note),
        }

    return {
        "ok": True,
        "storage": {
            "dir": DATA_DIR,
            "persistent": os.path.abspath(DATA_DIR) != os.path.abspath(basedir),
        },
        "profile": None if profile is None else {
            "name": profile.name,
            "days": profile.days or 0,
            "slips_avoided": profile.slips_avoided or 0,
            "start_time": profile.start_time,
        },
        "board_content": board.content if board else "",
        "life_goal": life_goal_payload(),
        "goal_steps": [
            {"id": s.id, "text": s.text, "weight": s.weight or 1, "done": bool(s.done), "date": s.date}
            for s in steps
        ],
        "urge_logs": [
            {"id": u.id, "ts": u.ts, "day": u.day, "intensity": u.intensity,
             "trigger": u.trigger, "note": u.note, "choice": u.choice,
             "resolved_at": u.resolved_at, "days_at_stake": u.days_at_stake}
            for u in urges
        ],
        "marks": marks_dict,
        "balance_logs": [
            {
                "day": l.day,
                "index": l.index or 0,
                "boosters": l.boosters or 0,
                "traps": l.traps or 0,
                "boosters_detail": [k for k in (l.boosters_detail or "").split(",") if k],
                "traps_detail": [k for k in (l.traps_detail or "").split(",") if k],
            }
            for l in logs
        ],
        "cbt_records": [
            {
                "id": c.id,
                "category": c.category,
                "automatic_thought": c.automatic_thought,
                "rational_response": c.rational_response,
                "date": c.date,
                "bad_sleep": bool(getattr(c, "bad_sleep", False)),
                "back_pain": bool(getattr(c, "back_pain", False)),
                "isolation": bool(getattr(c, "isolation", False)),
            }
            for c in cbt
        ],
        "letters": [
            {"id": l.id, "title": l.title, "content": l.content, "date": l.date}
            for l in letters
        ],
        "workouts": [
            {"id": w.id, "workout_type": w.workout_type, "exercise_name": w.exercise_name,
             "reps_data": w.reps_data, "date": w.date}
            for w in workouts
        ],
        "daily_goals": [
            {"id": g.id, "text": g.text, "completed": bool(g.completed)}
            for g in goals
        ],
        "axioms": [
            {"id": a.id, "text": a.text, "category": a.category or "Мышление"}
            for a in axioms
        ],
        "exercises": [
            {"id": e.id, "name": e.name, "group": e.group, "workout_type": e.workout_type}
            for e in Exercise.query.order_by(Exercise.id.asc()).all()
        ],
        "day_exercises": [
            {"id": d.id, "name": d.name}
            for d in DayExercise.query.order_by(DayExercise.id.asc()).all()
        ],
        "day_exercise_today": day_exercise_payload(),
        "workout_sessions": _sessions_with_items(),
        "workout_stats": workout_stats_payload(),
        "activity": activity_map(),
    }


# ==========================================
# МАРШРУТЫ
# ==========================================
@app.route("/")
@require_auth
def index():
    return render_template("index.html")


@app.route("/api/state")
@require_auth
def api_state():
    return jsonify(state_payload())


@app.route("/api/day-details", methods=["GET"])
@require_auth
def api_day_details():
    day = request.args.get("day", today_str())
    mark = DayMark.query.filter_by(day=day).first()
    log = BalanceLog.query.filter_by(day=day).first()
    goals = DailyGoal.query.filter_by(day=day).all()

    try:
        dt_obj = datetime.strptime(day, "%Y-%m-%d")
        d_ru_prefix = dt_obj.strftime("%d.%m.%Y")
    except ValueError:
        d_ru_prefix = day

    workouts = WorkoutRecord.query.filter(WorkoutRecord.date.like(f"%{d_ru_prefix}%")).all()
    sport_sessions = [x for x in _sessions_with_items() if x["day"] == day]
    de_log = DayExerciseLog.query.filter_by(day=day).first()

    slip_analysis = None
    if mark and mark.note:
        slip_analysis = parse_slip_note(mark.note)

    return jsonify({
        "ok": True,
        "day": day,
        "status": mark.status if mark else None,
        "note": mark.note if mark else "",
        "slip_analysis": slip_analysis,
        "balance": {
            "index": log.index if log else 0,
            "boosters": [k for k in (log.boosters_detail or "").split(",") if k] if log else [],
            "traps": [k for k in (log.traps_detail or "").split(",") if k] if log else [],
        },
        "goals": [{"id": g.id, "text": g.text, "completed": bool(g.completed)} for g in goals],
        "workouts": [{"workout_type": w.workout_type, "exercise_name": w.exercise_name, "reps_data": w.reps_data} for w in workouts],
        "sport_sessions": sport_sessions,
        "day_exercise": None if de_log is None else {
            "name": de_log.name, "done": bool(de_log.done), "reps": de_log.reps or ""
        },
    })


@app.route("/api/profile", methods=["POST"])
@require_auth
def api_profile():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()[:100] or "Боец"
    try:
        days = max(0, int(data.get("days") or 0))
    except (TypeError, ValueError):
        days = 0

    start_dt = datetime.now() - timedelta(days=days)
    profile = get_profile()
    if profile:
        profile.name = name
        profile.days = days
        profile.start_time = start_dt.isoformat()
    else:
        db.session.add(Profile(name=name, days=days, slips_avoided=0, start_time=start_dt.isoformat()))
    db.session.commit()
    return jsonify(state_payload())


@app.route("/api/slip", methods=["POST"])
@require_auth
def api_slip():
    data = request.get_json(silent=True) or {}
    trigger = (data.get("trigger") or "").strip()
    feelings = (data.get("feelings") or "").strip()
    prevention = (data.get("prevention") or "").strip()
    note = json.dumps({"trigger": trigger, "feelings": feelings, "prevention": prevention}, ensure_ascii=False)
    apply_slip(note)
    db.session.commit()
    return jsonify(state_payload())


@app.route("/api/day/add", methods=["POST"])
@require_auth
def api_day_add():
    profile = get_profile()
    if profile is None:
        return jsonify({"ok": False, "error": "Профиль ещё не создан"}), 400
    profile.days = max(0, (profile.days or 0) + 1)
    key = today_str()
    mark = DayMark.query.filter_by(day=key).first()
    if mark is None:
        mark = DayMark(day=key, note="")
        db.session.add(mark)
    mark.status = "win"
    db.session.commit()
    return jsonify(state_payload())


@app.route("/api/sos", methods=["POST"])
@require_auth
def api_sos():
    profile = get_profile()
    if profile is not None:
        profile.slips_avoided = (profile.slips_avoided or 0) + 1
        db.session.commit()
    return jsonify(state_payload())


@app.route("/api/mark", methods=["POST"])
@require_auth
def api_mark():
    data = request.get_json(silent=True) or {}
    day = (data.get("day") or "").strip()
    status = (data.get("status") or "").strip() or None
    note = (data.get("note") or "").strip()

    if not day:
        return jsonify({"ok": False, "error": "Не передана дата"}), 400

    mark = DayMark.query.filter_by(day=day).first()
    if status is None and not note:
        if mark is not None:
            db.session.delete(mark)
            db.session.commit()
        return jsonify(state_payload())

    if mark is None:
        mark = DayMark(day=day, note="")
        db.session.add(mark)
    mark.status = status
    mark.note = note
    db.session.commit()
    return jsonify(state_payload())


@app.route("/api/balance", methods=["POST"])
@require_auth
def api_balance():
    data = request.get_json(silent=True) or {}
    day = (data.get("day") or today_str()).strip()
    booster_keys = [str(v)[:32] for v in (data.get("boosters") or []) if str(v).strip()]
    trap_keys = [str(v)[:32] for v in (data.get("traps") or []) if str(v).strip()]

    index = 0
    for b in booster_keys:
        index += BOOSTER_WEIGHTS.get(b, 15)
    for t in trap_keys:
        index += TRAP_WEIGHTS.get(t, -15)

    log = BalanceLog.query.filter_by(day=day).first()
    if log is None:
        log = BalanceLog(day=day)
        db.session.add(log)
    log.boosters = len(booster_keys)
    log.traps = len(trap_keys)
    log.index = index
    log.boosters_detail = ",".join(booster_keys)[:255]
    log.traps_detail = ",".join(trap_keys)[:255]

    mark = DayMark.query.filter_by(day=day).first()
    if mark is None:
        mark = DayMark(day=day, note="")
        db.session.add(mark)
    if mark.status != "slip":
        mark.status = "win" if index >= -10 else "slip"

    db.session.commit()
    return jsonify(state_payload())


@app.route("/api/goals", methods=["POST"])
@require_auth
def api_goals_save():
    data = request.get_json(silent=True) or {}
    day = today_str()
    goals_list = data.get("goals", [])
    DailyGoal.query.filter_by(day=day).delete()
    for item in goals_list[:3]:
        text = str(item.get("text", "")).strip()[:255]
        if text:
            db.session.add(DailyGoal(day=day, text=text, completed=bool(item.get("completed", False))))
    db.session.commit()
    return jsonify(state_payload())


@app.route("/api/goal/toggle", methods=["POST"])
@require_auth
def api_goal_toggle():
    data = request.get_json(silent=True) or {}
    g_id = data.get("id")
    if g_id:
        goal = db.session.get(DailyGoal, g_id)
        if goal:
            goal.completed = not goal.completed
            db.session.commit()
    return jsonify(state_payload())


@app.route("/api/cbt", methods=["POST"])
@require_auth
def api_cbt():
    data = request.get_json(silent=True) or {}
    category = (data.get("category") or "").strip()[:100] or "Общее"
    thought = (data.get("automatic_thought") or "").strip()
    response = (data.get("rational_response") or "").strip()

    if thought and response:
        db.session.add(CbtRecord(
            category=category,
            automatic_thought=thought,
            rational_response=response,
            date=datetime.now().strftime("%d.%m.%Y %H:%M"),
            bad_sleep=bool(data.get("bad_sleep", False)),
            back_pain=bool(data.get("back_pain", False)),
            isolation=bool(data.get("isolation", False)),
        ))
        db.session.commit()
    return jsonify(state_payload())


@app.route("/api/cbt/import", methods=["POST"])
@require_auth
def api_cbt_import():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if text:
        paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
        date_str = datetime.now().strftime("%d.%m.%Y %H:%M")
        for p in paragraphs:
            db.session.add(CbtRecord(
                category="Улица / Google Docs",
                automatic_thought=p,
                rational_response="[Импорт с телефона — ждет анализа и рационализации]",
                date=date_str,
                bad_sleep=False, back_pain=False, isolation=False,
            ))
        db.session.commit()
    return jsonify(state_payload())


@app.route("/api/cbt/delete", methods=["POST"])
@require_auth
def api_cbt_delete():
    data = request.get_json(silent=True) or {}
    c_id = data.get("id")
    if c_id:
        rec = db.session.get(CbtRecord, c_id)
        if rec:
            db.session.delete(rec)
            db.session.commit()
    return jsonify(state_payload())


@app.route("/api/letter", methods=["POST"])
@require_auth
def api_letter():
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()[:150]
    content = (data.get("content") or "").strip()
    if title and content:
        db.session.add(Letter(title=title, content=content, date=datetime.now().strftime("%d.%m.%Y %H:%M")))
        db.session.commit()
    return jsonify(state_payload())


@app.route("/api/workout", methods=["POST"])
@require_auth
def api_workout():
    data = request.get_json(silent=True) or {}
    w_type = (data.get("workout_type") or "").strip()[:100]
    ex_name = (data.get("exercise_name") or "").strip()[:150]
    reps = (data.get("reps_data") or "").strip()[:100]
    if w_type and ex_name and reps:
        db.session.add(WorkoutRecord(
            workout_type=w_type, exercise_name=ex_name, reps_data=reps,
            date=datetime.now().strftime("%d.%m.%Y %H:%M"),
        ))
        db.session.commit()
    return jsonify(state_payload())


@app.route("/api/workout/delete", methods=["POST"])
@require_auth
def api_workout_delete():
    data = request.get_json(silent=True) or {}
    w_id = data.get("id")
    if w_id:
        rec = db.session.get(WorkoutRecord, w_id)
        if rec:
            db.session.delete(rec)
            db.session.commit()
    return jsonify(state_payload())


@app.route("/api/board", methods=["POST"])
@require_auth
def api_board():
    data = request.get_json(silent=True) or {}
    content = (data.get("content") or "").strip()
    board = get_board()
    board.content = content
    db.session.commit()
    return jsonify(state_payload())


# ---------- ЦЕЛЬ ЖИЗНИ И ШАГИ ----------
@app.route("/api/life-goal", methods=["POST"])
@require_auth
def api_life_goal():
    data = request.get_json(silent=True) or {}
    goal = get_life_goal()
    if goal is None:
        goal = LifeGoal()
        db.session.add(goal)

    if "age" in data:
        try:
            goal.age = max(1, min(120, int(data.get("age") or 33)))
        except (TypeError, ValueError):
            goal.age = 33
    if "past_dependencies" in data:
        past = data.get("past_dependencies")
        if isinstance(past, str):
            past = [p.strip() for p in past.split(",") if p.strip()]
        if not isinstance(past, list):
            past = []
        goal.past_dependencies = json.dumps([str(p)[:80] for p in past][:20], ensure_ascii=False)
    if "current_dependency" in data:
        goal.current_dependency = (data.get("current_dependency") or "").strip()[:150]
    if "dependency_gives" in data:
        goal.dependency_gives = (data.get("dependency_gives") or "").strip()[:2000]
    if "goal_title" in data:
        goal.goal_title = (data.get("goal_title") or "").strip()[:200]
    if "goal_description" in data:
        goal.goal_description = (data.get("goal_description") or "").strip()[:4000]
    if "goal_days_target" in data:
        try:
            goal.goal_days_target = max(1, min(3650, int(data.get("goal_days_target") or 365)))
        except (TypeError, ValueError):
            goal.goal_days_target = 365
    if "started_at" in data and data.get("started_at"):
        goal.started_at = str(data.get("started_at"))[:100]
    elif not goal.started_at:
        profile = get_profile()
        inherited = None
        if profile and profile.start_time:
            try:
                candidate = datetime.fromisoformat(profile.start_time)
                if candidate <= datetime.now():
                    inherited = candidate.isoformat()
            except (ValueError, TypeError):
                inherited = None
        goal.started_at = inherited or datetime.now().isoformat()

    goal.updated_at = datetime.now().isoformat()
    db.session.commit()
    return jsonify(state_payload())


@app.route("/api/goal-step", methods=["POST"])
@require_auth
def api_goal_step():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:255]
    if text:
        try:
            weight = max(1, min(10, int(data.get("weight") or 1)))
        except (TypeError, ValueError):
            weight = 1
        db.session.add(GoalStep(
            text=text, weight=weight, done=False,
            date=datetime.now().strftime("%d.%m.%Y %H:%M"),
        ))
        db.session.commit()
    return jsonify(state_payload())


@app.route("/api/goal-step/toggle", methods=["POST"])
@require_auth
def api_goal_step_toggle():
    data = request.get_json(silent=True) or {}
    s_id = data.get("id")
    if s_id:
        step = db.session.get(GoalStep, s_id)
        if step:
            step.done = not step.done
            db.session.commit()
    return jsonify(state_payload())


@app.route("/api/goal-step/delete", methods=["POST"])
@require_auth
def api_goal_step_delete():
    data = request.get_json(silent=True) or {}
    s_id = data.get("id")
    if s_id:
        step = db.session.get(GoalStep, s_id)
        if step:
            db.session.delete(step)
            db.session.commit()
    return jsonify(state_payload())


# ---------- ТОЧКА ВЫБОРА (ТЯГА) ----------
@app.route("/api/urge", methods=["POST"])
@require_auth
def api_urge():
    data = request.get_json(silent=True) or {}
    try:
        intensity = max(1, min(10, int(data.get("intensity") or 5)))
    except (TypeError, ValueError):
        intensity = 5

    now = datetime.now()
    urge = UrgeLog(
        ts=now.isoformat(),
        day=now.strftime("%Y-%m-%d"),
        intensity=intensity,
        trigger=(data.get("trigger") or "").strip()[:255],
        note=(data.get("note") or "").strip()[:2000],
        choice="pending",
        days_at_stake=goal_days_in(),
    )
    db.session.add(urge)
    db.session.commit()
    return jsonify({"ok": True, "urge_id": urge.id, "state": state_payload()})


@app.route("/api/urge/resolve", methods=["POST"])
@require_auth
def api_urge_resolve():
    data = request.get_json(silent=True) or {}
    u_id = data.get("id")
    choice = (data.get("choice") or "").strip()
    if choice not in ("strength", "slip"):
        return jsonify({"ok": False, "error": "choice должен быть strength или slip"}), 400

    urge = db.session.get(UrgeLog, u_id) if u_id else None
    if urge is None:
        urge = UrgeLog.query.filter_by(choice="pending").order_by(UrgeLog.id.desc()).first()
    if urge is None:
        return jsonify({"ok": False, "error": "Нет открытой точки выбора"}), 404

    urge.choice = choice
    urge.resolved_at = datetime.now().isoformat()

    if choice == "strength":
        profile = get_profile()
        if profile is not None:
            profile.slips_avoided = (profile.slips_avoided or 0) + 1
    else:
        note = json.dumps({
            "trigger": urge.trigger,
            "feelings": "Точка выбора: сдался",
            "prevention": (data.get("prevention") or "").strip(),
        }, ensure_ascii=False)
        apply_slip(note)

    db.session.commit()
    return jsonify({"ok": True, "choice": choice, "state": state_payload()})


@app.route("/api/urge/stats")
@require_auth
def api_urge_stats():
    urges = UrgeLog.query.order_by(UrgeLog.id.desc()).all()
    total = len(urges)
    wins = sum(1 for u in urges if u.choice == "strength")
    losses = sum(1 for u in urges if u.choice == "slip")
    pending = sum(1 for u in urges if u.choice == "pending")
    by_intensity = {}
    for u in urges:
        k = str(u.intensity)
        by_intensity.setdefault(k, {"total": 0, "wins": 0})
        by_intensity[k]["total"] += 1
        if u.choice == "strength":
            by_intensity[k]["wins"] += 1
    win_rate = round(100.0 * wins / total, 1) if total else 0.0
    return jsonify({"ok": True, "total": total, "wins": wins, "losses": losses,
                    "pending": pending, "win_rate": win_rate, "by_intensity": by_intensity})


# ---------- АКСИОМЫ ----------
@app.route("/api/axioms", methods=["GET", "POST"])
@require_auth
def api_axioms():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        text = (data.get("text") or "").strip()[:255]
        category = (data.get("category") or "").strip()[:50] or "Мышление"
        if text:
            db.session.add(DailyAxiom(text=text, category=category))
            db.session.commit()
    axioms = DailyAxiom.query.order_by(DailyAxiom.id.asc()).all()
    return jsonify([{"id": a.id, "text": a.text, "category": a.category or "Мышление"} for a in axioms])


@app.route("/api/axioms/delete", methods=["POST"])
@require_auth
def api_axioms_delete():
    data = request.get_json(silent=True) or {}
    a_id = data.get("id")
    if a_id:
        axiom = db.session.get(DailyAxiom, a_id)
        if axiom:
            db.session.delete(axiom)
            db.session.commit()
    axioms = DailyAxiom.query.order_by(DailyAxiom.id.asc()).all()
    return jsonify([{"id": a.id, "text": a.text, "category": a.category or "Мышление"} for a in axioms])


@app.route("/api/forecast")
@require_auth
def api_forecast():
    try:
        horizon = int(request.args.get("horizon") or FORECAST_META["horizon_default"])
    except (TypeError, ValueError):
        horizon = FORECAST_META["horizon_default"]
    return jsonify(build_forecast(horizon=horizon))


@app.route("/api/risk")
@require_auth
def api_risk():
    return jsonify(compute_risk())


# ---------- СПОРТ 3.2: БАЗА УПРАЖНЕНИЙ ----------
@app.route("/api/exercises", methods=["GET", "POST"])
@require_auth
def api_exercises():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        name = (data.get("name") or "").strip()[:150]
        group = (data.get("group") or "").strip().lower()
        if group not in ("arms", "legs", "yoga"):
            group = "arms"
        wtype = "yoga" if group == "yoga" else "strength"
        if name and not Exercise.query.filter_by(name=name, group=group).first():
            db.session.add(Exercise(
                name=name, group=group, workout_type=wtype,
                created_at=datetime.now().strftime("%d.%m.%Y %H:%M"),
            ))
            db.session.commit()
    return jsonify(state_payload())


@app.route("/api/exercises/delete", methods=["POST"])
@require_auth
def api_exercises_delete():
    data = request.get_json(silent=True) or {}
    e_id = data.get("id")
    if e_id:
        ex = db.session.get(Exercise, e_id)
        if ex:
            db.session.delete(ex)
            db.session.commit()
    return jsonify(state_payload())


# ---------- УПРАЖНЕНИЕ ДНЯ (отдельный список) ----------
@app.route("/api/day-exercises", methods=["GET", "POST"])
@require_auth
def api_day_exercises():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        name = (data.get("name") or "").strip()[:200]
        if name and not DayExercise.query.filter_by(name=name).first():
            db.session.add(DayExercise(
                name=name, created_at=datetime.now().strftime("%d.%m.%Y %H:%M")
            ))
            db.session.commit()
    return jsonify(state_payload())


@app.route("/api/day-exercises/delete", methods=["POST"])
@require_auth
def api_day_exercises_delete():
    data = request.get_json(silent=True) or {}
    d_id = data.get("id")
    if d_id:
        de = db.session.get(DayExercise, d_id)
        if de:
            db.session.delete(de)
            db.session.commit()
    return jsonify(state_payload())


@app.route("/api/day-exercise/reroll", methods=["POST"])
@require_auth
def api_day_exercise_reroll():
    log = get_day_exercise_log(today_str())
    if log is not None:
        pick = pick_day_exercise(today_str(), exclude=log.name)
        if pick is not None:
            log.name = pick.name
            log.done = False
            log.reps = ""
            log.updated_at = datetime.now().isoformat()
            db.session.commit()
    return jsonify(state_payload())


@app.route("/api/day-exercise/done", methods=["POST"])
@require_auth
def api_day_exercise_done():
    data = request.get_json(silent=True) or {}
    log = get_day_exercise_log(today_str())
    if log is not None:
        if "done" in data:
            log.done = bool(data.get("done"))
        else:
            log.done = not bool(log.done)
        if "reps" in data:
            log.reps = (data.get("reps") or "").strip()[:100]
        log.updated_at = datetime.now().isoformat()
        db.session.commit()
    return jsonify(state_payload())


# ---------- ТРЕНИРОВКИ ----------
@app.route("/api/workout/generate", methods=["POST"])
@require_auth
def api_workout_generate():
    data = request.get_json(silent=True) or {}
    return jsonify(build_workout(data.get("wtype") or "strength", data.get("count") or 6))


@app.route("/api/workout/save", methods=["POST"])
@require_auth
def api_workout_save():
    data = request.get_json(silent=True) or {}
    wtype = "yoga" if data.get("wtype") == "yoga" else "strength"
    items = data.get("items") or []
    if not isinstance(items, list) or not items:
        return jsonify({"ok": False, "error": "Пустая тренировка"}), 400

    session = WorkoutSession(day=today_str(), wtype=wtype, created_at=datetime.now().isoformat())
    db.session.add(session)
    db.session.flush()
    saved = 0
    for it in items[:20]:
        if not isinstance(it, dict):
            continue
        name = (it.get("name") or "").strip()[:150]
        if not name:
            continue
        grp = (it.get("group") or ("yoga" if wtype == "yoga" else "arms"))[:20]
        db.session.add(SessionItem(
            session_id=session.id, name=name, group=grp,
            reps=(it.get("reps") or "").strip()[:100],
            done=bool(it.get("done", True)),
        ))
        saved += 1
    if saved == 0:
        db.session.rollback()
        return jsonify({"ok": False, "error": "Нет отмеченных упражнений"}), 400
    db.session.commit()
    return jsonify(state_payload())


@app.route("/api/workout/session/delete", methods=["POST"])
@require_auth
def api_workout_session_delete():
    data = request.get_json(silent=True) or {}
    s_id = data.get("id")
    if s_id:
        s = db.session.get(WorkoutSession, s_id)
        if s:
            SessionItem.query.filter_by(session_id=s.id).delete()
            db.session.delete(s)
            db.session.commit()
    return jsonify(state_payload())


@app.route("/api/workout/stats")
@require_auth
def api_workout_stats():
    return jsonify({"ok": True, "stats": workout_stats_payload()})


@app.route("/api/reset", methods=["POST"])
@require_auth
def api_reset():
    DayMark.query.delete()
    BalanceLog.query.delete()
    CbtRecord.query.delete()
    Letter.query.delete()
    WorkoutRecord.query.delete()
    StrategyBoard.query.delete()
    DailyGoal.query.delete()
    GoalStep.query.delete()
    UrgeLog.query.delete()
    LifeGoal.query.delete()
    DailyAxiom.query.delete()
    SessionItem.query.delete()
    WorkoutSession.query.delete()
    DayExerciseLog.query.delete()
    DayExercise.query.delete()
    Exercise.query.delete()
    Profile.query.delete()
    db.session.commit()
    return jsonify(state_payload())


@app.route("/export_cbt")
@require_auth
def export_cbt():
    records = CbtRecord.query.order_by(CbtRecord.id.desc()).all()
    text_data = "=== RECOVERY HUB: АРХИВ КПТ-РАЗБОРОВ ===\n\n"
    for r in records:
        text_data += f"📅 Дата: {r.date}\n🏷️ Категория: {r.category}\n🧠 Мысль: {r.automatic_thought}\n💡 Ответ: {r.rational_response}\n" + "-" * 50 + "\n\n"
    return Response(
        text_data,
        mimetype="text/plain; charset=utf-8",
        headers={"Content-disposition": "attachment; filename=cbt_recovery_log.txt"},
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=False)
