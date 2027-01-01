"""
Wix Assistant — API для Mini App (aiohttp + SQLite).
Запускается ОТДЕЛЬНЫМ процессом, код бота менять не нужно.
Использует собственные таблицы ma_* в вашей SQLite-базе.

Переменные окружения:
  BOT_TOKEN        токен бота (только здесь, на сервере)
  DB_PATH          путь к SQLite (по умолчанию bot.db)
  MINIAPP_ORIGIN   https-адрес фронтенда, например https://wix-assistant.vercel.app
  PORT             порт (по умолчанию 8080)
"""
import hashlib, hmac, json, os, sqlite3, time
from contextlib import contextmanager
from urllib.parse import parse_qsl
from aiohttp import web
from dotenv import load_dotenv
load_dotenv("MINIAPP_ORIGIN.env")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
DB_PATH = os.getenv("DB_PATH", "bot.db")
ORIGIN = os.getenv("MINIAPP_ORIGIN", "")
PORT = int(os.getenv("PORT", "8080"))
INIT_MAX_AGE = 24 * 3600
DAY = 86400

# ---- Каталог (измените под свой проект) ----
SHOP = [
    {"id": "themes", "icon": "🎨", "title": "Набор тем", "desc": "Дополнительные цветовые схемы", "price": 150},
    {"id": "templates", "icon": "🧩", "title": "Шаблоны", "desc": "Готовые заготовки для проектов", "price": 300},
    {"id": "priority", "icon": "⚡", "title": "Приоритет", "desc": "Быстрая очередь запросов", "price": 450},
    {"id": "badge", "icon": "🏅", "title": "Значок профиля", "desc": "Особая отметка рядом с именем", "price": 100},
]
PLANS = [
    {"id": "m1", "title": "1 месяц", "note": "30 дней", "days": 30, "price": 500},
    {"id": "m3", "title": "3 месяца", "note": "Выгоднее на 20%", "days": 90, "price": 1200, "best": True},
    {"id": "y1", "title": "12 месяцев", "note": "Выгоднее на 33%", "days": 365, "price": 4000},
]
PERKS = ["Приоритетная обработка запросов", "Удвоенный ежедневный бонус", "Ранний доступ к новым функциям", "Расширенные лимиты"]
BONUS, BONUS_PREMIUM = 50, 100

SCHEMA = """
CREATE TABLE IF NOT EXISTS ma_users(
  user_id INTEGER PRIMARY KEY, name TEXT, username TEXT, balance INTEGER NOT NULL DEFAULT 100,
  premium_until INTEGER NOT NULL DEFAULT 0, notify INTEGER NOT NULL DEFAULT 1, haptics INTEGER NOT NULL DEFAULT 1,
  last_bonus INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS ma_purchases(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, item TEXT NOT NULL, price INTEGER NOT NULL, ts INTEGER NOT NULL,
  UNIQUE(user_id,item));
CREATE TABLE IF NOT EXISTS ma_notifications(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL,
  ts INTEGER NOT NULL, read INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ma_n_user ON ma_notifications(user_id, ts);
"""


@contextmanager
def db():
    c = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    try:
        yield c
    finally:
        c.close()


def init_db():
    with db() as c:
        c.executescript(SCHEMA)


# ---- Проверка подписи Telegram initData ----
def verify_init_data(init_data: str):
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        got = pairs.pop("hash", None)
        if not got:
            return None
        check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, got):
            return None
        if time.time() - int(pairs.get("auth_date", "0")) > INIT_MAX_AGE:
            return None
        return json.loads(pairs["user"])
    except Exception:
        return None


def push(c, uid, title, text):
    c.execute("INSERT INTO ma_notifications(user_id,title,text,ts) VALUES(?,?,?,?)", (uid, title, text, int(time.time())))


def state(c, tg_user):
    uid, now = tg_user["id"], int(time.time())
    name = (tg_user.get("first_name", "") + " " + tg_user.get("last_name", "")).strip() or "Пользователь"
    c.execute("INSERT OR IGNORE INTO ma_users(user_id,name,username,created) VALUES(?,?,?,?)",
              (uid, name, tg_user.get("username"), now))
    c.execute("UPDATE ma_users SET name=?, username=? WHERE user_id=?", (name, tg_user.get("username"), uid))
    u = c.execute("SELECT * FROM ma_users WHERE user_id=?", (uid,)).fetchone()
    owned = [r["item"] for r in c.execute("SELECT item FROM ma_purchases WHERE user_id=?", (uid,))]
    unread = c.execute("SELECT COUNT(*) FROM ma_notifications WHERE user_id=? AND read=0", (uid,)).fetchone()[0]
    return {
        "user": {"id": uid, "name": name, "username": tg_user.get("username"), "photo": tg_user.get("photo_url")},
        "balance": u["balance"], "premium_until": u["premium_until"], "premium_active": u["premium_until"] > now,
        "bonus_ready": now - u["last_bonus"] >= DAY, "created": u["created"], "owned": owned, "unread": unread,
        "settings": {"notify": bool(u["notify"]), "haptics": bool(u["haptics"])},
        "shop": SHOP, "plans": PLANS, "perks": PERKS,
    }


def err(msg, status=400):
    return web.json_response({"error": msg}, status=status)


# ---- Middleware: CORS + авторизация ----
@web.middleware
async def mw(request, handler):
    cors = {"Access-Control-Allow-Origin": ORIGIN or "*", "Access-Control-Allow-Headers": "Authorization, Content-Type",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS", "Vary": "Origin"}
    if request.method == "OPTIONS":
        return web.Response(status=204, headers=cors)
    if request.path == "/health":
        return await handler(request)
    auth = request.headers.get("Authorization", "")
    user = verify_init_data(auth[4:]) if auth.startswith("tma ") else None
    if not user:
        return web.json_response({"error": "Сессия Telegram недействительна. Откройте приложение заново."}, status=401, headers=cors)
    request["tg"] = user
    try:
        resp = await handler(request)
    except web.HTTPException as e:
        resp = web.json_response({"error": e.reason}, status=e.status)
    resp.headers.update(cors)
    return resp


async def body(request):
    try:
        return await request.json()
    except Exception:
        return {}


async def h_health(_):
    return web.json_response({"ok": True})


async def h_me(request):
    with db() as c:
        return web.json_response(state(c, request["tg"]))


async def h_bonus(request):
    uid, now = request["tg"]["id"], int(time.time())
    with db() as c:
        state(c, request["tg"])
        c.execute("BEGIN IMMEDIATE")
        u = c.execute("SELECT balance,premium_until,last_bonus FROM ma_users WHERE user_id=?", (uid,)).fetchone()
        if now - u["last_bonus"] < DAY:
            c.execute("ROLLBACK")
            return err("Бонус уже получен. Возвращайтесь завтра.")
        amount = BONUS_PREMIUM if u["premium_until"] > now else BONUS
        c.execute("UPDATE ma_users SET balance=balance+?, last_bonus=? WHERE user_id=?", (amount, now, uid))
        push(c, uid, "Ежедневный бонус", f"Начислено {amount} ◈")
        c.execute("COMMIT")
        return web.json_response({"amount": amount, "state": state(c, request["tg"])})


async def h_buy(request):
    uid, item_id = request["tg"]["id"], (await body(request)).get("id")
    item = next((i for i in SHOP if i["id"] == item_id), None)
    if not item:
        return err("Товар не найден", 404)
    with db() as c:
        state(c, request["tg"])
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT 1 FROM ma_purchases WHERE user_id=? AND item=?", (uid, item_id)).fetchone():
            c.execute("ROLLBACK")
            return err("Товар уже куплен")
        cur = c.execute("UPDATE ma_users SET balance=balance-? WHERE user_id=? AND balance>=?", (item["price"], uid, item["price"]))
        if cur.rowcount == 0:
            c.execute("ROLLBACK")
            return err("Недостаточно средств")
        c.execute("INSERT INTO ma_purchases(user_id,item,price,ts) VALUES(?,?,?,?)", (uid, item_id, item["price"], int(time.time())))
        push(c, uid, "Покупка", f"Вы купили «{item['title']}» за {item['price']} ◈")
        c.execute("COMMIT")
        return web.json_response({"state": state(c, request["tg"])})


async def h_premium(request):
    uid, plan_id, now = request["tg"]["id"], (await body(request)).get("plan"), int(time.time())
    plan = next((p for p in PLANS if p["id"] == plan_id), None)
    if not plan:
        return err("Тариф не найден", 404)
    with db() as c:
        state(c, request["tg"])
        c.execute("BEGIN IMMEDIATE")
        u = c.execute("SELECT premium_until FROM ma_users WHERE user_id=?", (uid,)).fetchone()
        cur = c.execute("UPDATE ma_users SET balance=balance-?, premium_until=? WHERE user_id=? AND balance>=?",
                        (plan["price"], max(now, u["premium_until"]) + plan["days"] * DAY, uid, plan["price"]))
        if cur.rowcount == 0:
            c.execute("ROLLBACK")
            return err("Недостаточно средств")
        push(c, uid, "Premium активирован", f"Тариф «{plan['title']}» оплачен: {plan['price']} ◈")
        c.execute("COMMIT")
        return web.json_response({"state": state(c, request["tg"])})


async def h_settings(request):
    data, uid = await body(request), request["tg"]["id"]
    with db() as c:
        state(c, request["tg"])
        for k in ("notify", "haptics"):
            if k in data:
                c.execute(f"UPDATE ma_users SET {k}=? WHERE user_id=?", (1 if data[k] else 0, uid))
        return web.json_response({"state": state(c, request["tg"])})


async def h_notes(request):
    with db() as c:
        rows = c.execute("SELECT title,text,ts,read FROM ma_notifications WHERE user_id=? ORDER BY ts DESC, id DESC LIMIT 50",
                         (request["tg"]["id"],)).fetchall()
        return web.json_response({"items": [dict(r) for r in rows]})


async def h_notes_read(request):
    with db() as c:
        c.execute("UPDATE ma_notifications SET read=1 WHERE user_id=?", (request["tg"]["id"],))
    return web.json_response({"ok": True})


async def h_notes_clear(request):
    with db() as c:
        c.execute("DELETE FROM ma_notifications WHERE user_id=?", (request["tg"]["id"],))
    return web.json_response({"ok": True})


def make_app():
    init_db()
    app = web.Application(middlewares=[mw])
    app.router.add_route("OPTIONS", "/{tail:.*}", h_health)
    app.add_routes([
        web.get("/health", h_health), web.get("/api/me", h_me), web.post("/api/bonus", h_bonus),
        web.post("/api/shop/buy", h_buy), web.post("/api/premium/buy", h_premium), web.post("/api/settings", h_settings),
        web.get("/api/notifications", h_notes), web.post("/api/notifications/read", h_notes_read),
        web.post("/api/notifications/clear", h_notes_clear),
    ])
    return app


if __name__ == "__main__":
    web.run_app(make_app(), host="0.0.0.0", port=PORT)