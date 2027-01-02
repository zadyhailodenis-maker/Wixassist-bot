"""Wix Assistant — Telegram Business бот (единый файл). Запуск: python main.py"""
import ast
import asyncio
import copy
import html
import json
import logging
import operator as op
import os
import random
import re
import sqlite3
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, available_timezones

import aiohttp
import aiosqlite
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (BusinessConnection, BusinessMessagesDeleted, CallbackQuery, ErrorEvent, FSInputFile,
                           InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice, Message, PreCheckoutQuery)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv

load_dotenv()
load_dotenv("MINIAPP_ORIGIN.env")


# ════════════════════ config ════════════════════
def _int(name, default=0):
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


class config:
    BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
    OWNER_ID = _int("OWNER_ID", 6163657119)
    OWNER_USERNAME = os.getenv("OWNER_USERNAME", "wix1za").lstrip("@")
    BOT_NAME = "Wix Assistant"
    MINIAPP_API_URL = os.getenv("MINIAPP_API_URL", "https://wixassist.freesrv.com").rstrip("/")
    DB_PATH = os.getenv("DB_PATH", "data/bot.db")
    # Картинка/гиф для меню: URL или file_id. Для гифки добавь префикс gif:
    MENU_MEDIA = os.getenv("MENU_MEDIA", "").strip()

    # Единый визуальный стиль анимаций (секунды).
    ANIM_FRAME_DELAY = float(os.getenv("ANIM_FRAME_DELAY", "0.75"))
    ANIM_WORD_DELAY = float(os.getenv("ANIM_WORD_DELAY", "0.55"))
    ANIM_MAX_WORD_STEPS = _int("ANIM_MAX_WORD_STEPS", 3)
    ANIM_MIN_FRAME_DELAY = float(os.getenv("ANIM_MIN_FRAME_DELAY", "0.65"))
    ANIM_REVEAL_WORDS = os.getenv("ANIM_REVEAL_WORDS", "1").lower() not in ("0", "false", "off", "no")

    # Автоудаление пересланного медиа (секунды; по умолчанию 5 минут).
    BURN_MEDIA_TTL = max(1, _int("BURN_MEDIA_TTL", 300))

    FOREVER = 32503680000  # "навсегда" (год 3000)
    TRIAL_DAYS = 3

    # план: (дней, звёзд). 0 дней = навсегда
    PLANS = {
        "7": (7, 50),
        "30": (30, 150),
        "90": (90, 400),
        "365": (365, 1200),
        "life": (0, 2500),
    }

    # Рефералка: награда пригласившему после покупки друга
    REF_DAYS = 3
    REF_INVITE_COUNT = 3   # за каждых N приглашённых...
    REF_INVITE_DAYS = 3    # ...столько дней премиума
    REF_INVITE_CAP = 30    # друзей в месяц, за которых даётся награда
    REF_MIN_DAYS = 30      # покупка от N дней (навсегда тоже считается)
    REF_MONTH_CAP = 30     # максимум бонусных дней в месяц

    PUBLIC_COMMANDS_PER_MIN = 20


# ════════════════════ utils ════════════════════


def norm(s):
    return (s or "").strip().lower().replace("ё", "е")


# ---------- города / часовые пояса ----------
CITY_GROUPS = {
    "Europe/Kyiv": "киев,київ,харьков,одесса,днепр,львов,запорожье,винница,полтава,черкассы,житомир,луцк,ужгород",
    "Europe/Moscow": "москва,питер,санкт-петербург,спб,казань,краснодар,нижний,ростов,сочи,воронеж,тула,симферополь,севастополь",
    "Europe/Samara": "самара,ижевск,ульяновск",
    "Asia/Yekaterinburg": "екатеринбург,челябинск,тюмень,пермь,уфа",
    "Asia/Omsk": "омск",
    "Asia/Novosibirsk": "новосибирск,томск",
    "Asia/Krasnoyarsk": "красноярск",
    "Asia/Irkutsk": "иркутск",
    "Asia/Yakutsk": "якутск",
    "Asia/Vladivostok": "владивосток,хабаровск",
    "Europe/Kaliningrad": "калининград",
    "Europe/Minsk": "минск,гомель,брест",
    "Europe/Warsaw": "варшава,краков,гданьск",
    "Europe/Berlin": "берлин,мюнхен,гамбург,франкфурт",
    "Europe/London": "лондон,манчестер",
    "Europe/Paris": "париж,лион,марсель",
    "Europe/Rome": "рим,милан,венеция",
    "Europe/Madrid": "мадрид,барселона",
    "Europe/Lisbon": "лиссабон",
    "Europe/Amsterdam": "амстердам",
    "Europe/Brussels": "брюссель",
    "Europe/Vienna": "вена",
    "Europe/Prague": "прага",
    "Europe/Budapest": "будапешт",
    "Europe/Bucharest": "бухарест",
    "Europe/Sofia": "софия",
    "Europe/Athens": "афины",
    "Europe/Belgrade": "белград",
    "Europe/Stockholm": "стокгольм",
    "Europe/Oslo": "осло",
    "Europe/Copenhagen": "копенгаген",
    "Europe/Helsinki": "хельсинки",
    "Europe/Riga": "рига",
    "Europe/Vilnius": "вильнюс",
    "Europe/Tallinn": "таллин",
    "Europe/Chisinau": "кишинев",
    "Europe/Istanbul": "стамбул,анкара",
    "Asia/Tbilisi": "тбилиси",
    "Asia/Yerevan": "ереван",
    "Asia/Baku": "баку",
    "Asia/Almaty": "алматы,астана,нурсултан",
    "Asia/Tashkent": "ташкент,самарканд",
    "Asia/Bishkek": "бишкек",
    "Asia/Dushanbe": "душанбе",
    "Asia/Ashgabat": "ашхабад",
    "Asia/Dubai": "дубай,абу-даби",
    "Asia/Jerusalem": "тель-авив,иерусалим",
    "Asia/Riyadh": "эр-рияд,рияд",
    "Africa/Cairo": "каир",
    "Africa/Johannesburg": "йоханнесбург",
    "Asia/Kolkata": "дели,мумбаи",
    "Asia/Bangkok": "бангкок",
    "Asia/Singapore": "сингапур",
    "Asia/Hong_Kong": "гонконг",
    "Asia/Shanghai": "пекин,шанхай",
    "Asia/Tokyo": "токио",
    "Asia/Seoul": "сеул",
    "Australia/Sydney": "сидней",
    "Australia/Melbourne": "мельбурн",
    "Pacific/Auckland": "окленд",
    "America/New_York": "нью-йорк,вашингтон,бостон,майами",
    "America/Chicago": "чикаго",
    "America/Denver": "денвер",
    "America/Los_Angeles": "лос-анджелес,сан-франциско,сиэтл",
    "America/Toronto": "торонто",
    "America/Vancouver": "ванкувер",
    "America/Mexico_City": "мехико",
    "America/Sao_Paulo": "сан-паулу",
    "America/Argentina/Buenos_Aires": "буэнос-айрес",
}
CITIES = {}
for _tz, _names in CITY_GROUPS.items():
    for _n in _names.split(","):
        CITIES[norm(_n)] = _tz

_OFF = re.compile(r"^(?:utc|gmt)?\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$", re.I)


def get_tz(name):
    m = _OFF.match(name or "")
    if m:
        sign = 1 if m.group(1) == "+" else -1
        return timezone(sign * timedelta(hours=int(m.group(2)), minutes=int(m.group(3) or 0)))
    try:
        return ZoneInfo(name)
    except Exception:
        if name == "Europe/Kyiv":
            return ZoneInfo("Europe/Kiev")
        raise


def resolve_city(q):
    """-> (tz_name, label) или None"""
    q = (q or "").strip()
    if not q or len(q) > 40:
        return None
    n = norm(q)
    if n in CITIES:
        tz = CITIES[n]
        try:
            get_tz(tz)
        except Exception:
            return None
        return tz, q.title()
    m = _OFF.match(q)
    if m:
        tz = f"UTC{m.group(1)}{int(m.group(2))}" + (f":{m.group(3)}" if m.group(3) else "")
        return tz, tz
    cand = q.replace(" ", "_")
    try:
        ZoneInfo(cand)
        return cand, cand.split("/")[-1].replace("_", " ")
    except Exception:
        pass
    low = cand.lower()
    try:
        for tzn in available_timezones():
            if tzn.lower() == low or tzn.split("/")[-1].lower() == low:
                return tzn, tzn.split("/")[-1].replace("_", " ")
    except Exception:
        pass
    return None


def now_in(tz):
    return datetime.now(get_tz(tz))


# ---------- оформление времени ----------
CLOCKS = ["🕛", "🕐", "🕑", "🕒", "🕓", "🕔", "🕕", "🕖", "🕗", "🕘", "🕙", "🕚"]
FONT_BASE = {"bold": 0x1D7CE, "double": 0x1D7D8, "sans": 0x1D7E2, "sansbold": 0x1D7EC, "mono": 0x1D7F6}
FONT_RU = {
    "обычный": "normal", "normal": "normal",
    "жирный": "bold", "bold": "bold",
    "двойной": "double", "double": "double",
    "санс": "sans", "sans": "sans",
    "санс-жирный": "sansbold", "sansbold": "sansbold",
    "моно": "mono", "mono": "mono",
}
FONT_NAMES = "обычный, жирный, двойной, санс, санс-жирный, моно"


def apply_font(text, font):
    base = FONT_BASE.get(font)
    if not base:
        return text
    return "".join(chr(base + int(c)) if c.isdigit() else c for c in text)


def fmt_time(dt, fmt24=True, font="normal", emoji=True):
    t = dt.strftime("%H:%M") if fmt24 else dt.strftime("%I:%M %p")
    t = apply_font(t, font)
    if emoji:
        t = f"{CLOCKS[dt.hour % 12]} {t}"
    return t


DEFAULT_TEMPLATE = "{имя} | {время}"


def build_name(s, template, t, label=""):
    """-> (first_name, last_name) с вшитым временем"""
    of, ol = s.get("orig_first") or "", s.get("orig_last") or ""
    template = template if "{время}" in template else template + " {время}"
    fixed = template.replace("{имя}", "").replace("{время}", "").replace("{город}", label)
    room = max(0, 64 - len(fixed) - len(t))
    if s.get("place") == "last":
        v = template.replace("{имя}", ol[:room]).replace("{город}", label).replace("{время}", t)
        v = re.sub(r"^[\s|•·/\-–—]+", "", v).strip()
        return of[:64], v[:64]
    v = template.replace("{имя}", of[:room]).replace("{город}", label).replace("{время}", t)
    v = re.sub(r"^[\s|•·/\-–—]+", "", v).strip()
    return v[:64], ol[:64]


# ---------- калькулятор ----------
_OPS = {
    ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv,
    ast.Pow: op.pow, ast.Mod: op.mod, ast.FloorDiv: op.floordiv,
    ast.USub: op.neg, ast.UAdd: op.pos,
}


def calc(expr):
    expr = expr.replace("^", "**").replace("×", "*").replace("÷", "/").replace(",", ".").replace(":", "/")
    if len(expr) > 60:
        raise ValueError("long")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            l, r = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and (abs(r) > 100 or abs(l) > 1e6):
                raise ValueError("pow")
            return _OPS[type(n.op)](l, r)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        raise ValueError("bad")

    res = ev(ast.parse(expr.strip(), mode="eval"))
    if isinstance(res, float):
        res = round(res, 8)
        if res == int(res):
            res = int(res)
    return res


# ---------- длительности ----------
_UNITS = {"с": 1, "сек": 1, "s": 1, "м": 60, "мин": 60, "m": 60, "ч": 3600, "час": 3600, "h": 3600, "д": 86400, "дн": 86400, "d": 86400}


def parse_duration(tok):
    m = re.fullmatch(r"(\d{1,6})\s*([a-zA-Zа-яА-Я]+)", tok or "")
    if not m:
        return None
    mult = _UNITS.get(m.group(2).lower())
    return int(m.group(1)) * mult if mult else None


def next_time_of_day(hhmm, tz):
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", hhmm or "")
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        return None
    now = now_in(tz)
    t = now.replace(hour=h, minute=mi, second=0, microsecond=0)
    if t <= now:
        t += timedelta(days=1)
    return int(t.timestamp())


# ---------- антифлуд ----------
_hits = defaultdict(list)


def flooded(uid, limit=20, window=60):
    now = time.time()
    h = [t for t in _hits[uid] if now - t < window]
    h.append(now)
    _hits[uid] = h
    return len(h) > limit


# ════════════════════ animations ════════════════════

ANIMS = {}     # имя -> {frames, tier, adult, delay}
ALIASES = {}   # короткое имя -> основное


def reg(name, frames, tier="free", adult=False, delay=1.05, alias=()):
    ANIMS[name] = dict(frames=frames, tier=tier, adult=adult, delay=delay)
    for a in alias:
        ALIASES[a] = name


def bar(p, n=12):
    k = round(n * p / 100)
    return "█" * k + "░" * (n - k)


# ───────────── БЕСПЛАТНЫЕ ─────────────
reg("доброе утро", ["🌑", "🌑✨", "🌄", "🌅", "🌅 Доброе", "🌅 Доброе утро", "☀️ Доброе утро", "☀️ Доброе утро ☕",
                    "☀️ Доброе утро ☕🥐", "🌻 Доброе утро!", "🌻 Доброе утро! Хорошего дня", "🌻 Доброе утро! Хорошего дня ☀️☕🥐🌈"])
reg("сладких снов", ["🌞", "🌇", "🌆", "🌃", "🌙", "🌙 ✨", "🌙 ✨⭐", "🌙 Сладких", "🌙 Сладких снов", "🌛 Сладких снов 💤",
                     "😴 Сладких снов 💤⭐", "😴 Сладких снов 🌙💫⭐", "😴💤 Сладких снов 🌙✨💫⭐"])
reg("спокойной ночи", ["🌇", "🌆", "🌃", "🌃✨", "🌃 Спокойной", "🌃 Спокойной ночи", "🌙 Спокойной ночи ⭐",
                       "🌙 Спокойной ночи ⭐💫", "🌌 Спокойной ночи", "🌌 Спокойной ночи 🌙⭐", "🌌 Спокойной ночи 🌙⭐💫😴"])
reg("с добрым", ["🌫", "☁️", "⛅", "🌤", "🌤☀️", "☀️ Хорошего", "☀️ Хорошего дня", "☀️ Хорошего дня 🌻",
                 "🌞 Хорошего дня!", "🌞 Хорошего дня! 🌻", "🌞 Хорошего дня! 🌻🌈"])
reg("спасибо", ["🌱", "🌷", "🌷✨", "🌷 Спа", "🌷 Спасибо", "💐 Спасибо тебе", "💐 Спасибо тебе 🌸",
                "💐 Огромное спасибо!", "💐 Огромное спасибо! 🌸🌷", "💐 Огромное спасибо! 🌸🌷🌹"])
reg("др", ["🎈", "🎁", "🎁🎈", "🎂", "🎂🎈", "🎉 С Днём", "🎉 С Днём Рождения", "🎉 С Днём Рождения! 🎂",
           "🎉 С Днём Рождения! 🎂🎈", "🎆 С Днём Рождения!", "🎆 С Днём Рождения! 🎁🎈🎂", "🎆🎉 С Днём Рождения! 🎁🎈🎂🎆🎉"])
reg("ёлка", ["❄️", "🎄", "🎄✨", "✨🎄✨", "🎅 🎄", "🎅 🎄 🎁", "❄️ 🎄 ❄️", "❄️ 🎄 ❄️ С Новым годом!",
             "🎆 ✨🎄✨", "🎆 ✨🎄✨ С Новым годом!", "🎆 ✨🎄✨ С Новым годом! 🎁🎆"])
reg("тыква", ["🌑", "🎃", "🎃👻", "🎃👻🦇", "🎃 Бу!", "👻 БУУ!", "👻 БУУ! 🎃", "🦇🎃 Счастливого", "🦇🎃 Счастливого Хэллоуина!",
              "🦇🎃 Счастливого Хэллоуина! 👻🕸"])
reg("извини", ["😐", "🥺", "🥺 Из", "🥺 Извини", "🥺 Извини меня", "😔 Извини меня", "😔 Извини меня 💔",
               "🥺 Извини меня, пожалуйста", "🥺 Извини меня, пожалуйста 💔🙏", "🥺 Прости меня 🙏💐"])
reg("целую", ["🙂", "😊", "😗", "😘", "😘💋", "😘💋💋", "😘💋💋💋", "💋 Целую!", "💋 Целую! 😘💋", "💋 Целую! 😘💋💋💋"], delay=0.85)
reg("грущу", ["🙂", "😐", "😕", "🌧 😔", "🌧🌧 😢", "🌧🌧🌧 😭", "☔ Грущу...", "☔ Грущу... 🌧😢", "☔ Грущу... 🌧😢🌧"])
reg("смешно", ["🙂", "😄", "😄😁", "😂", "😂😂", "😂😂😂", "🤣😂😂😂", "🤣🤣😂😂😂😂", "🤣😂🤣😂🤣😂🤣😂", "Ахахаха 🤣😂🤣😂🤣"], delay=0.75)
reg("ору", ["🙂", "😄", "😆", "😂", "🤣", "🤣 Ору", "🤣 ОРУ", "🤣 ОРУУУ 😭", "😭🤣 ААААА", "😭🤣 ААААААААА 🤣😭"], delay=0.75)
reg("фу", ["🙂", "😐", "🤨", "😬", "🤢", "🤢 Фу", "🤮 Фу, ты что", "🤮 Фу, ты что?!", "🤮 Фу, ты что?! 🚫🚫"])
reg("жду", ["🕛", "🕐", "🕑", "🕒", "🕓", "🕔", "🕕", "🕖 Жду тебя", "🕘 Жду тебя...", "🕛 Жду тебя... ⏳", "🕒 Жду тебя... ⌛"], delay=0.75)
reg("спишь?", ["👀", "💤", "спишь?", "спишь? .", "спишь? . .", "спишь? . . .", "спишь? 👀", "спишь? 👀😏", "спишь? 👀😏 ответь"])
reg("печатает", ["печатает", "печатает.", "печатает..", "печатает...", "печатает.", "печатает..", "печатает...",
                "печатает.", "печатает..", "печатает... ✍️"], delay=0.55)
reg("пиу", ["🐱", "🐱👀", "🐱🔫", "🐱🔫 •", "🐱🔫 • •", "🐱🔫 • • •", "🐱🔫 • • • 💥", "😼 пиу-пиу", "😼 пиу-пиу 💥💥"], delay=0.7)
reg("гав", ["🐾", "🐶", "🐶👀", "🐕 гав", "🐕💨 гав-гав", "🐕💨💨 гав-гав-гав!", "🐶 Гав!", "🐶 Гав! 🦴"], delay=0.85)
reg("мяу", ["🐾", "🐱", "🐱👀", "🐈 мяу", "🐱 мяу-мяу", "😿 мяу...", "😿 мяу... 🍖", "😻 Мяу! Дай поесть 🍗🐟"], delay=0.85)
reg("бе", ["🙂", "😐", "😏", "😛", "😜", "😝 бе-е-е", "😝 бе-е-е 👅", "🤪 бе-бе-бе 👅"], delay=0.8)
reg("лох", ["🔎", "🔍 Ищу...", "📡 Анализ...", "📡 Анализ лица...", "📊 " + bar(30) + " 30%", "📊 " + bar(50) + " 50%",
            "📊 " + bar(80) + " 80%", "📊 " + bar(100) + " 100%", "🤡 Результат готов...", "🤡 Результат: ты лох"])
reg("тупой", ["🧠", "🧠 Загрузка...", "🧠 " + bar(10) + " 10%", "🧠 " + bar(20) + " 20%", "🧠 " + bar(25) + " 25%",
              "🧠 ❌ Сбой...", "🧠 ❌ Мозг не найден", "🤡 Диагноз готов...", "🤡 Ты тупой (шутка 😜)"])
reg("бан", ["🔍 Поиск пользователя...", "👤 Пользователь найден", "📋 Проверка истории...", "⚠️ Нарушение правил",
            "🔨 Подготовка бана...", "🔨 Бан... " + bar(40) + " 40%", "🔨 Бан... " + bar(70) + " 70%",
            "🔨 Бан... " + bar(100) + " 100%", "⛔ Пользователь заблокирован"])


def _dice(a):
    seq = [random.randint(1, 6) for _ in range(5)]
    n = random.randint(1, 6)
    return ["🎲"] + [f"🎲 {x}" for x in seq] + [f"🎲 Выпало: {n}"]


def _coin(a):
    r = random.choice(["ОРЁЛ 🦅", "РЕШКА 🪙"])
    return ["🪙", "🪙 ...", "🪙 крутится...", "🪙 орёл?", "🪙 решка?", "🪙 орёл?", f"🪙 Выпало: {r}"]


_BALL = ["Бесспорно ✅", "Определённо да ✅", "Скорее всего да 👍", "Знаки говорят «да» 👍", "Пока не ясно 🤔",
         "Спроси позже ⏳", "Лучше не рассказывать 🤐", "Не рассчитывай ❌", "Мой ответ — нет ❌", "Весьма сомнительно 🙄"]


def _ball(a):
    q = f"❓ {a[:100]}\n" if a else ""
    return [q + "🎱", q + "🎱 Думаю...", q + "🎱 Думаю.....", q + "🎱 Смотрю в глубину шара...", q + "🎱 Вижу ответ...",
            q + "🎱 " + random.choice(_BALL)]


_WHO = ["🐶 собака", "🐱 кот", "🦊 лиса", "🐼 панда", "🦁 лев", "🐸 лягушка", "🦉 сова", "🐧 пингвин", "🦄 единорог", "🐨 коала",
        "🦖 динозавр", "🐙 осьминог", "🦥 ленивец", "🐺 волк", "🐰 зайчик"]


def _who(a):
    return ["🔮", "🔮 Смотрю в хрустальный шар...", "🔮 Вижу силуэт...", "🔮 Проступают черты...",
            "🎭 Ты сегодня: " + random.choice(_WHO) + "!"]


def _troll(a):
    pool = [v["frames"] for k, v in ANIMS.items()
            if v["tier"] == "free" and not v["adult"] and isinstance(v["frames"], list)]
    return list(random.choice(pool))


def _type(a):
    t = (a or "Привет! Как дела?")[:160]
    n = max(6, min(16, len(t) // 3))
    step = max(1, len(t) // n)
    fr = [t[:i] + "▌" for i in range(step, len(t), step)]
    fr.append(t)
    return fr


def _wave(a):
    t = (a or "привет")[:40].lower()
    fr = []
    for i, c in enumerate(t):
        if not c.isspace():
            fr.append(t[:i] + c.upper() + t[i + 1:])
    if len(fr) > 20:
        fr = fr[::len(fr) // 20 + 1]
    fr.append(t.capitalize())
    return fr


def _hack(a):
    t = (a or "Пентагон")[:40]
    return [f"🔌 Подключение к {t}...", "📡 Соединение установлено", "🔓 Подбор пароля " + bar(15) + " 15%",
            "🔓 Подбор пароля " + bar(40) + " 40%", "🔓 Подбор пароля " + bar(65) + " 65%",
            "🔓 Подбор пароля " + bar(90) + " 90%", "✅ Пароль найден: ********", "📂 Скачивание данных... 35%",
            "📂 Скачивание данных... 73%", "📂 Скачивание данных... 100%", f"💀 {t} взломан! (шутка 😜)"]


def _bomb(a):
    return ["💣", "💣 активирована", "💣 7", "💣 6", "💣 5", "💣 4", "💣 3", "💣 2", "💣 1", "💥💥💥", "🔥💥🔥 БАБАХ! 🔥"]


def _virus(a):
    return ["📩 Новое сообщение...", "📎 Открываю вложение...", "⚠️ Обнаружен вирус!", "🦠 Заражено 12%",
            "🦠🦠 Заражено 35%", "🦠🦠 Заражено 47%", "🦠🦠🦠 Заражено 68%", "🦠🦠🦠 Заражено 89%", "☠️ Заражено 100%",
            "😂 Шутка. Всё в порядке ✅"]


def _love(a):
    p = random.randint(1, 100)
    who = f" с {a[:30]}" if a else ""
    return ["💞 Считаю совместимость...", "💞 Анализирую знаки зодиака...", "💞 " + bar(20) + " 20%",
            "💞 " + bar(45) + " 45%", "💞 " + bar(70) + " 70%", "💞 " + bar(90) + " 90%",
            f"💞 Совместимость{who}: {p}% " + ("🔥" if p > 70 else "😅")]


_FORT = ["Тебя ждёт приятный сюрприз 🎁", "Скоро будет важное сообщение 📩", "Деньги придут оттуда, откуда не ждёшь 💸",
         "Сегодня тебе повезёт 🍀", "Кто-то о тебе думает 💭", "Впереди путешествие ✈️", "Не откладывай то, что задумал 🚀"]


def _fortune(a):
    return ["🃏", "🔮 Тасую карты...", "🃏🃏🃏", "🃏🃏🃏🃏🃏", "🔮 Вытягиваю карту...", "✨ Карта переворачивается...",
            "✨ Карта сказала: " + random.choice(_FORT)]


def _ruler(a):
    n = random.randint(5, 25)
    return ["🍌", "📏 Измеряю...", "📏 " + bar(20) + " 20%", "📏 " + bar(45) + " 45%", "📏 " + bar(70) + " 70%",
            "📏 " + bar(100) + " 100%", f"📏 Результат: {n} см 😏"]


def _custom(a):
    fr = [x.strip() for x in (a or "").split("|") if x.strip()][:15]
    # Убираем RP-вставки в звёздочках; оставляем обычный текст и эмодзи.
    fr = [re.sub(r"\*[^*]*\*", "", x).strip() for x in fr]
    fr = [x for x in fr if x]
    return fr or ["Формат: .анимация кадр1|кадр2|кадр3"]


_COMPLIMENTS = ["у тебя потрясающая улыбка 😊", "с тобой приятно общаться 💬", "ты умеешь поднять настроение 🌟",
                "ты классно выглядишь сегодня ✨", "у тебя отличное чувство юмора 😄", "ты надёжный человек 🤝",
                "с тобой никогда не скучно 🎉"]


def _compliment(a):
    return ["🎁", "🎁 Думаю, что сказать...", "🎁 Подбираю слова...", "💬 " + random.choice(_COMPLIMENTS)]


reg("кубик", _dice, delay=0.6)
reg("монетка", _coin, delay=0.6)
reg("шар", _ball, delay=0.95)
reg("кто я", _who, delay=1.1)
reg("тролль", _troll)
reg("печать", _type, delay=0.5)
reg("комплимент", _compliment, delay=1.0)
reg("удачи", ["🍀", "🍀✨", "🌟 Удачи!", "🌟 Удачи тебе!", "🌟 Удачи тебе во всём! 🍀✨"])
reg("браво", ["👏", "👏👏", "👏👏👏", "🎉 Браво!", "🎉👏 Браво! Отлично! 👏🎉"], delay=0.75)
reg("апчхи", ["🤧", "🤧...", "АПЧХИ! 🤧", "Будь здоров(а)! 🤧🙏", "Будь здоров(а)! 💊🍵"])
reg("чмок", ["😙", "😙💋", "чмок!", "чмок! 💋", "чмок-чмок! 😙💋💋"], delay=0.8)
reg("салют", ["🌃", "🎆", "🎆✨", "🎇🎆", "🎇🎆🎇 Салют!", "🎆✨🎇 С праздником! 🎇✨🎆"])
reg("снег", ["❄️", "❄️❄️", "❄️❄️❄️", "☃️ Снег идёт", "☃️❄️ Снег идёт... 🌨", "☃️❄️ Снег идёт... 🌨❄️☃️"])

# ───────────── ПРЕМИУМ: романтика ─────────────
reg("люблю", ["🤍", "🤍💛", "💛", "💛🧡", "🧡", "🧡❤️", "❤️", "💖", "💖 Я", "💖 Я тебя", "💖 Я тебя люблю",
              "💞 Я тебя люблю ❤️", "❤️‍🔥 Я тебя люблю ❤️‍🔥"], "premium", delay=0.9)
reg("ты мне нравишься", ["🙂", "😳", "😳 Ты", "😳 Ты мне", "😊 Ты мне нравишься", "😍 Ты мне нравишься",
                         "😍 Ты мне нравишься 💕", "🥰 Ты мне очень нравишься", "🥰 Ты мне очень нравишься 💘💕"], "premium")
reg("тебе", ["🎁", "🎁✨", "🎁 Это", "🎁 Это тебе", "🎁 Это тебе 💝", "💐 Это тебе 💝", "💐🎁 Это тебе! 💝✨"], "premium")
reg("мы", ["❤️ · · · · · · 💙", "❤️ · · · · · 💙", "❤️ · · · · 💙", "❤️ · · · 💙", "❤️ · · 💙", "❤️ · 💙",
           "💜 мы?", "💜 мы? 💭", "💜 мы? 💭💭", "💑 Мы? 💕"], "premium")
reg("скучаю", ["💗", "💓", "💗", "💓", "💗", "💗 Скучаю", "💓 Скучаю по тебе", "💗 Скучаю по тебе",
               "💗 Скучаю по тебе 🥺", "💘 Скучаю по тебе... 🥺💗"], "premium")
reg("ревную", ["👀", "👀😒", "😒 Ревную", "😒 Ревную немного", "💚 Ревную", "💚 Ты только мой(я)",
               "😤 Ты только мой(я) 💚", "😈 Ты только мой(я) 💚👀"], "premium")
reg("выходи за меня", ["💍", "💍✨", "💍✨ Выходи", "💍✨ Выходи за", "💍✨ Выходи за меня", "🥹 Выходи за меня",
                       "🥹 Выходи за меня 💍", "💒 Выходи за меня?!", "💒 Выходи за меня?! 💍✨💖"], "premium")
reg("секрет", ["🤫", "🤫 У меня", "🤫 У меня для тебя", "🤫 У меня для тебя секрет...", "🤫 Хочу сказать...",
               "🤫 Готов(а)?", "💥", "💥💥", "💥💥💥", "💖💖💖 Ты мне нравишься! 💖💖💖"], "premium")
reg("обними", ["😊 · · · · · · 😊", "😊 · · · · · 😊", "😊 · · · · 😊", "😊 · · · 😊", "😊 · · 😊", "😊 · 😊",
               "🫂", "🫂 Обнимаю", "🫂 Обнимаю 💞", "🤗🫂 Обнимаю крепко! 💞"], "premium")
reg("без тебя никак", ["❤️", "💔", "💔 Без", "💔 Без тебя", "💔 Без тебя никак", "❤️‍🩹 Без тебя никак",
                       "❤️‍🩹 Без тебя никак...", "❤️ Без тебя никак 💞"], "premium")
reg("моя", ["👑", "👑 Ты", "👑 Ты моя", "👑 Ты моя 💖", "💍 Ты только моя", "💍 Ты только моя 👑💖",
            "👑💞 Ты моя навсегда 💞👑"], "premium")
reg("мой", ["👑", "👑 Ты", "👑 Ты мой", "👑 Ты мой 💙", "💍 Ты только мой", "💍 Ты только мой 👑💙",
            "👑💞 Ты мой навсегда 💞👑"], "premium")
reg("красотка", ["✨", "✨ Ты", "✨ Ты просто", "🔥 Ты красотка", "🔥 Ты красотка ✨", "💃 Ты просто красотка",
                 "💃 Ты просто красотка 🔥✨💋"], "premium")
reg("красавчик", ["✨", "✨ Ты", "✨ Ты просто", "🔥 Ты красавчик", "🔥 Ты красавчик ✨", "😎 Ты просто красавчик",
                  "😎 Ты просто красавчик 🔥✨💪"], "premium")
reg("обожаю", ["💗", "💗💓", "💗 Я тебя", "💗 Я тебя обожаю", "💗 Я тебя обожаю 🥰", "💗🥰 Обожаю тебя безумно 🥰💗"], "premium")
reg("романтика", ["🕯", "🕯🍷", "🕯🍷🥂", "🕯🍷🥂🌹", "🌹 Ужин при свечах...", "🌹 Ужин при свечах только для тебя",
                  "🌹🕯 Ужин при свечах только для тебя 🥂✨"], "premium")
reg("танец", ["🎶", "🎶💃", "🎶💃🕺", "💃🕺 Потанцуем?", "💃🕺 Потанцуем? 🎶", "💃🕺✨ Потанцуем со мной? 🎶💫"], "premium")
reg("огонь", ["🔥", "🔥🔥", "🔥 Ты огонь", "🔥 Ты просто огонь", "🔥🔥 Ты просто огонь 🔥🔥"], "premium", delay=0.85)
reg("признание", ["🥺", "🥺 Мне нужно", "🥺 Мне нужно тебе сказать...", "💓 Ты мне очень дорог(а)",
                  "💓 Ты мне очень дорог(а)...", "💓 С каждым днём всё больше", "💖 Я влюбляюсь в тебя",
                  "💖 Я влюбляюсь в тебя всё сильнее 💞"], "premium")

# ───────────── Команды с RP/18+ содержанием удалены ─────────────

# ───────────── ПРЕМИУМ: резкие ─────────────
reg("иди нахуй", ["🌹", "🌹🌹", "🌹🌹🌹 Иди", "🌹🌹🌹 Иди нахуй", "🥀 Иди нахуй 🌹",
                  "🌹🌹🌹🌹🌹 Иди нахуй 🌹🌹🌹🌹🌹"], "premium", alias=("нах",))
reg("пиздец", ["😐", "🥲", "😢", "😭", "😭😭 Пиздец", "😭😭😭 Пиздец... я плачу", "😭💧 Я плачу 💧😭"], "premium",
    alias=("плачу",))

# ───────────── ПРЕМИУМ: продвинутые ─────────────
reg("взлом", _hack, "premium")
reg("вирус", _virus, "premium")
reg("бомба", _bomb, "premium", delay=1.0)
reg("волна", _wave, "premium", delay=0.5)
reg("гадание", _fortune, "premium", delay=1.1)
reg("любовь", _love, "premium")
reg("анимация", _custom, "premium")
reg("деньги", ["💸", "💸💸", "💰 Считаю деньги...", "💰 " + bar(40) + " 40%", "💰 " + bar(80) + " 80%",
               "💰💵 Деньги, деньги! 💵💰"], "premium")
reg("босс", ["😎", "😎🕶", "👔 Включаю режим босса...", "👔 " + bar(50) + " 50%", "👔 " + bar(100) + " 100%",
             "💼😎 Режим босса активирован 💼"], "premium")

# ───────────── ПРЕМИУМ: мемы ─────────────
for _name, _frames in {
    "кринж": ["😐", "😬", "😬 Фиксирую...", "📈 Кринж " + bar(50), "📈 Кринж " + bar(100), "💀 Уровень кринжа смертельный"],
    "душнила": ["🙂", "😮‍💨", "🪟 Открываю окно...", "🥵 Всё равно душно", "🚨 Обнаружен душнила"],
    "изи": ["🎮", "🎮 Катка...", "😎 Изи", "😎 Изи катка", "🏆 Изи катка, даже не вспотел"],
    "слился": ["👀", "👀 Ждём ответ...", "🦗", "🦗🦗 Тишина...", "🏳️ Оппонент слился"],
    "база": ["🤔", "🤔 Анализирую...", "📚 Сверяюсь с источниками...", "🗿 База"],
    "заебал": ["🙂", "😐", "😤", "😤 Ты", "🤬 Ты заебал", "🤬 Ты заебал, честно 😂"],
    "похуй": ["🤔", "🤔 Думаю...", "📊 Важность " + bar(10), "📊 Важность 0%", "🗿 Похуй"],
    "нихуя": ["👀", "😳", "😳 Ни", "🤯 Нихуя себе", "🤯 Нихуя себе новости"],
}.items():
    reg(_name, _frames, "premium")

# ───────────── Обычные (не анимации) команды ─────────────
FUNCS = {
    # бесплатные
    "время": "free", "стиль": "free", "18": "free", "удалить": "free", "рандом": "free", "выбор": "free",
    "калк": "free", "курс": "free", "меню": "free", "команды": "free", "пинг": "free", "профиль": "free",
    "подписка": "free", "промо": "free", "настройки": "free", "сброс": "free",
    # премиум
    "города": "premium", "пресет": "premium", "алиас": "premium", "префикс": "premium", "скорость": "premium",
    "автоответ": "premium", "привет": "premium", "для": "premium", "сохр": "premium", "сгор": "premium",
    "секретарь": "premium", "афк": "premium", "неафк": "premium", "чс": "premium", "мут": "premium", "антимут": "premium",
    "через": "premium", "напомни": "premium",
}

BUILTIN = set(ANIMS) | set(FUNCS) | set(ALIASES)


def get_frames(name, args=""):
    f = ANIMS[name]["frames"]
    return list(f(args)) if callable(f) else list(f)


def parse_command(text, s):
    """-> (текст_до_команды, имя_команды, аргументы) или None"""
    prefix = s.get("prefix") or "."
    aliases = s.get("aliases") or {}
    pools = [(prefix, BUILTIN | set(aliases))]
    if prefix != ".":
        pools.append((".", {"префикс"}))
    low = text.lower()
    for pfx, names in pools:
        cand = sorted(names, key=len, reverse=True)
        i = low.find(pfx)
        while i != -1:
            if i == 0 or text[i - 1].isspace():
                rest = low[i + len(pfx):]
                for n in cand:
                    if rest.startswith(n) and (len(rest) == len(n) or rest[len(n)].isspace()):
                        args = text[i + len(pfx) + len(n):].strip()
                        return _expand(text[:i].strip(), n, args, aliases)
            i = low.find(pfx, i + len(pfx))
    return None


def _expand(pre, n, args, aliases):
    if n in aliases and n not in BUILTIN:
        target = aliases[n].strip()
        for b in sorted(BUILTIN, key=len, reverse=True):
            if target.lower().startswith(b) and (len(target) == len(b) or target[len(b)].isspace()):
                targs = target[len(b):].strip()
                return pre, ALIASES.get(b, b), (targs + " " + args).strip()
        return None
    return pre, ALIASES.get(n, n), args


# ════════════════════ db ════════════════════



_db = None

DB_DEFAULTS = dict(
    prefix=".", clock_on=False, tz=None, city_label=None, fmt24=True, clock_emoji=True, place="first",
    font="normal", template="{имя} | {время}", cities=[], orig_first=None, orig_last=None,
    adult=False, speed=1.0, autoreply=None, greet=None, save_on=False, burn_on=True, sec_on=False, sec_until=0, sec_text=None, sec_words=[], sec_missed={}, blacklist=[], aliases={},
    presets={}, per_chat={}, demo_seen=[], exp_warn=0, exp_done=0,
    afk_on=False, afk_since=0, afk_reason=None, afk_text=None, afk_until=0, afk_delay=1200, afk_setup_step=None, afk_setup_text=None,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
 id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, joined_at INTEGER,
 premium_until INTEGER DEFAULT 0, trial_used INTEGER DEFAULT 0, banned INTEGER DEFAULT 0,
 referrer_id INTEGER, settings TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS connections(
 conn_id TEXT PRIMARY KEY, user_id INTEGER, user_chat_id INTEGER, active INTEGER DEFAULT 1,
 can_reply INTEGER DEFAULT 0, can_edit_name INTEGER DEFAULT 0, can_delete INTEGER DEFAULT 0,
 can_read INTEGER DEFAULT 0, connected_at INTEGER);
CREATE TABLE IF NOT EXISTS payments(
 id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, charge_id TEXT, plan TEXT,
 stars INTEGER, ts INTEGER, refunded INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS promos(
 code TEXT PRIMARY KEY, days INTEGER, max_uses INTEGER, used INTEGER DEFAULT 0, expires INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS promo_uses(code TEXT, user_id INTEGER, PRIMARY KEY(code, user_id));
CREATE TABLE IF NOT EXISTS admins(user_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS msgs(
 conn_id TEXT, chat_id INTEGER, msg_id INTEGER, from_owner INTEGER, sender TEXT, text TEXT, ts INTEGER,
 media_type TEXT, media_id TEXT,
 PRIMARY KEY(conn_id, chat_id, msg_id));
CREATE TABLE IF NOT EXISTS chat_state(
 conn_id TEXT, chat_id INTEGER, last_owner INTEGER DEFAULT 0, last_auto INTEGER DEFAULT 0,
 PRIMARY KEY(conn_id, chat_id));
CREATE TABLE IF NOT EXISTS reminders(
 id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, conn_id TEXT, chat_id INTEGER,
 text TEXT, run_at INTEGER, kind TEXT);
CREATE TABLE IF NOT EXISTS burn_deletions(
 chat_id INTEGER, msg_id INTEGER, delete_at INTEGER,
 PRIMARY KEY(chat_id, msg_id));
CREATE TABLE IF NOT EXISTS ref_log(referrer INTEGER, referee INTEGER PRIMARY KEY, days INTEGER, ts INTEGER);
CREATE TABLE IF NOT EXISTS admin_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, admin_id INTEGER, action TEXT);
"""


async def db_init():
    global _db
    os.makedirs(os.path.dirname(config.DB_PATH) or ".", exist_ok=True)
    _db = await aiosqlite.connect(config.DB_PATH)
    _db.row_factory = aiosqlite.Row
    await _db.executescript(SCHEMA)
    await _db.commit()
    # мягкие миграции для баз, созданных более ранней версией бота
    for ddl in ("ALTER TABLE msgs ADD COLUMN media_type TEXT", "ALTER TABLE msgs ADD COLUMN media_id TEXT",
                "ALTER TABLE chat_state ADD COLUMN muted INTEGER DEFAULT 0",
                "ALTER TABLE chat_state ADD COLUMN antimute INTEGER DEFAULT 0",
                "ALTER TABLE chat_state ADD COLUMN last_afk INTEGER DEFAULT 0"):
        try:
            await _db.execute(ddl)
            await _db.commit()
        except Exception:
            pass


async def db_q(sql, params=()):
    async with _db.execute(sql, params) as c:
        return [dict(r) for r in await c.fetchall()]


async def db_q1(sql, params=()):
    rows = await db_q(sql, params)
    return rows[0] if rows else None


async def db_scalar(sql, params=()):
    r = await db_q1(sql, params)
    return list(r.values())[0] if r else None


async def db_x(sql, params=()):
    cur = await _db.execute(sql, params)
    await _db.commit()
    return cur.lastrowid


# ───── kv ─────
async def db_kv_get(k, default=None):
    r = await db_q1("SELECT v FROM kv WHERE k=?", (k,))
    return r["v"] if r else default


async def db_kv_set(k, v):
    await db_x("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))


# ───── пользователи ─────
def db__user(row):
    if not row:
        return None
    s = copy.deepcopy(DB_DEFAULTS)
    try:
        s.update(json.loads(row.get("settings") or "{}"))
    except Exception:
        pass
    row["s"] = s
    return row


async def db_get_user(uid):
    return db__user(await db_q1("SELECT * FROM users WHERE id=?", (uid,)))


async def db_find_user(text):
    text = text.strip().lstrip("@")
    if text.isdigit():
        return await db_get_user(int(text))
    return db__user(await db_q1("SELECT * FROM users WHERE lower(username)=lower(?)", (text,)))


async def db_upsert_user(tg, ref=None):
    row = await db_q1("SELECT * FROM users WHERE id=?", (tg.id,))
    if row:
        await db_x("UPDATE users SET username=?, first_name=? WHERE id=?", (tg.username, tg.first_name, tg.id))
        return await db_get_user(tg.id), False
    if ref and ref != tg.id and not await db_q1("SELECT 1 FROM users WHERE id=?", (ref,)):
        ref = None
    if ref == tg.id:
        ref = None
    await db_x("INSERT INTO users(id,username,first_name,joined_at,referrer_id) VALUES(?,?,?,?,?)",
            (tg.id, tg.username, tg.first_name, int(time.time()), ref))
    return await db_get_user(tg.id), True


async def db_save_s(uid, s):
    await db_x("UPDATE users SET settings=? WHERE id=?", (json.dumps(s, ensure_ascii=False), uid))


async def db_set_premium(uid, ts):
    await db_x("UPDATE users SET premium_until=? WHERE id=?", (int(ts), uid))


async def db_add_days(uid, days):
    """days=0 -> навсегда. Возвращает новый срок (ts)."""
    u = await db_get_user(uid)
    now = int(time.time())
    if days == 0 or u["premium_until"] >= config.FOREVER:
        new = config.FOREVER
    else:
        new = max(now, u["premium_until"]) + days * 86400
    await db_set_premium(uid, new)
    return new


async def db_user_ids(audience="all"):
    now = int(time.time())
    if audience == "sub":
        rows = await db_q("SELECT id FROM users WHERE banned=0 AND premium_until>?", (now,))
    elif audience == "free":
        rows = await db_q("SELECT id FROM users WHERE banned=0 AND premium_until<=?", (now,))
    else:
        rows = await db_q("SELECT id FROM users WHERE banned=0")
    return [r["id"] for r in rows]


# ───── подключения Business ─────
async def db_upsert_conn(conn_id, user_id, user_chat_id, active, can_reply, can_edit_name, can_delete, can_read):
    await db_x("""INSERT INTO connections(conn_id,user_id,user_chat_id,active,can_reply,can_edit_name,can_delete,can_read,connected_at)
               VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT(conn_id) DO UPDATE SET user_chat_id=excluded.user_chat_id, active=excluded.active,
               can_reply=excluded.can_reply, can_edit_name=excluded.can_edit_name,
               can_delete=excluded.can_delete, can_read=excluded.can_read""",
            (conn_id, user_id, user_chat_id, active, can_reply, can_edit_name, can_delete, can_read, int(time.time())))
    if active:  # старые подключения этого пользователя гасим
        await db_x("UPDATE connections SET active=0 WHERE user_id=? AND conn_id<>?", (user_id, conn_id))


async def db_get_conn(conn_id):
    return await db_q1("SELECT * FROM connections WHERE conn_id=?", (conn_id,))


async def db_active_conn(user_id):
    return await db_q1("SELECT * FROM connections WHERE user_id=? AND active=1 ORDER BY connected_at DESC LIMIT 1", (user_id,))


# ───── платежи ─────
async def db_add_payment(uid, charge_id, plan, stars):
    return await db_x("INSERT INTO payments(user_id,charge_id,plan,stars,ts) VALUES(?,?,?,?,?)",
                   (uid, charge_id, plan, stars, int(time.time())))


async def db_stats():
    now = int(time.time())
    day, week = now - 86400, now - 7 * 86400
    g = db_scalar
    return dict(
        total=await g("SELECT COUNT(*) FROM users"),
        premium=await g("SELECT COUNT(*) FROM users WHERE premium_until>?", (now,)),
        trial=await g("SELECT COUNT(*) FROM users WHERE trial_used=1"),
        new_day=await g("SELECT COUNT(*) FROM users WHERE joined_at>?", (day,)),
        new_week=await g("SELECT COUNT(*) FROM users WHERE joined_at>?", (week,)),
        connected=await g("SELECT COUNT(DISTINCT user_id) FROM connections WHERE active=1"),
        banned=await g("SELECT COUNT(*) FROM users WHERE banned=1"),
        inc_day=await g("SELECT COALESCE(SUM(stars),0) FROM payments WHERE refunded=0 AND ts>?", (day,)),
        inc_week=await g("SELECT COALESCE(SUM(stars),0) FROM payments WHERE refunded=0 AND ts>?", (week,)),
        inc_all=await g("SELECT COALESCE(SUM(stars),0) FROM payments WHERE refunded=0"),
        pay_cnt=await g("SELECT COUNT(*) FROM payments WHERE refunded=0"),
    )


# ───── промокоды ─────
async def db_promo_create(code, days, max_uses, expires=0):
    await db_x("INSERT OR REPLACE INTO promos(code,days,max_uses,used,expires) VALUES(?,?,?,0,?)",
            (code.upper(), days, max_uses, expires))


async def db_promo_use(code, uid):
    """-> ('ok', days) | ('err', текст)"""
    p = await db_q1("SELECT * FROM promos WHERE code=?", (code.upper(),))
    if not p:
        return "err", "Такого промокода нет"
    if p["expires"] and p["expires"] < time.time():
        return "err", "Срок промокода истёк"
    if p["max_uses"] and p["used"] >= p["max_uses"]:
        return "err", "Промокод закончился"
    if await db_q1("SELECT 1 FROM promo_uses WHERE code=? AND user_id=?", (p["code"], uid)):
        return "err", "Ты уже активировал этот промокод"
    await db_x("INSERT INTO promo_uses(code,user_id) VALUES(?,?)", (p["code"], uid))
    await db_x("UPDATE promos SET used=used+1 WHERE code=?", (p["code"],))
    return "ok", p["days"]


# ───── админы / лог ─────
async def db_is_admin(uid):
    return uid == config.OWNER_ID or bool(await db_q1("SELECT 1 FROM admins WHERE user_id=?", (uid,)))


async def db_log_admin(admin_id, action):
    await db_x("INSERT INTO admin_log(ts,admin_id,action) VALUES(?,?,?)", (int(time.time()), admin_id, action))


# ───── сообщения Business ─────
async def db_log_msg(conn_id, chat_id, msg_id, from_owner, sender, text, media_type=None, media_id=None):
    await db_x("""INSERT OR REPLACE INTO msgs(conn_id,chat_id,msg_id,from_owner,sender,text,ts,media_type,media_id)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (conn_id, chat_id, msg_id, from_owner, sender, text, int(time.time()), media_type, media_id))


async def db_get_msg(conn_id, chat_id, msg_id):
    return await db_q1("SELECT * FROM msgs WHERE conn_id=? AND chat_id=? AND msg_id=?", (conn_id, chat_id, msg_id))


async def db_owner_msg_ids(conn_id, chat_id, n, exclude=0):
    rows = await db_q("""SELECT msg_id FROM msgs WHERE conn_id=? AND chat_id=? AND from_owner=1 AND msg_id<>? AND ts>?
                      ORDER BY msg_id DESC LIMIT ?""", (conn_id, chat_id, exclude, int(time.time()) - 47 * 3600, n))
    return [r["msg_id"] for r in rows]


async def db_drop_msgs(conn_id, chat_id, ids):
    for i in ids:
        await db_x("DELETE FROM msgs WHERE conn_id=? AND chat_id=? AND msg_id=?", (conn_id, chat_id, i))


async def db_purge_old():
    await db_x("DELETE FROM msgs WHERE ts<?", (int(time.time()) - 30 * 86400,))


# ───── состояние чатов ─────
async def db_chat_state(conn_id, chat_id):
    return await db_q1("SELECT * FROM chat_state WHERE conn_id=? AND chat_id=?", (conn_id, chat_id))


async def db_touch_owner(conn_id, chat_id):
    await db_x("""INSERT INTO chat_state(conn_id,chat_id,last_owner) VALUES(?,?,?)
               ON CONFLICT(conn_id,chat_id) DO UPDATE SET last_owner=excluded.last_owner""",
            (conn_id, chat_id, int(time.time())))


async def db_init_chat(conn_id, chat_id):
    await db_x("INSERT OR IGNORE INTO chat_state(conn_id,chat_id) VALUES(?,?)", (conn_id, chat_id))


async def db_set_mute(conn_id, chat_id, on):
    await db_init_chat(conn_id, chat_id)
    await db_x("UPDATE chat_state SET muted=? WHERE conn_id=? AND chat_id=?", (int(on), conn_id, chat_id))


async def db_is_muted(conn_id, chat_id):
    st = await db_chat_state(conn_id, chat_id)
    return bool(st and st["muted"])


async def db_set_antimute(conn_id, chat_id, on):
    await db_init_chat(conn_id, chat_id)
    await db_x("UPDATE chat_state SET antimute=? WHERE conn_id=? AND chat_id=?", (int(on), conn_id, chat_id))


async def db_is_antimute(conn_id, chat_id):
    st = await db_chat_state(conn_id, chat_id)
    return bool(st and st["antimute"])


async def db_touch_afk(conn_id, chat_id):
    await db_init_chat(conn_id, chat_id)
    await db_x("UPDATE chat_state SET last_afk=? WHERE conn_id=? AND chat_id=?", (int(time.time()), conn_id, chat_id))


async def db_touch_auto(conn_id, chat_id):
    await db_x("UPDATE chat_state SET last_auto=? WHERE conn_id=? AND chat_id=?", (int(time.time()), conn_id, chat_id))


# ───── напоминания ─────
async def db_add_reminder(uid, conn_id, chat_id, text, run_at, kind):
    return await db_x("INSERT INTO reminders(user_id,conn_id,chat_id,text,run_at,kind) VALUES(?,?,?,?,?,?)",
                   (uid, conn_id, chat_id, text, run_at, kind))


async def db_due_reminders():
    return await db_q("SELECT * FROM reminders WHERE run_at<=?", (int(time.time()),))


async def db_del_reminder(rid):
    await db_x("DELETE FROM reminders WHERE id=?", (rid,))


async def db_count_reminders(uid):
    return await db_scalar("SELECT COUNT(*) FROM reminders WHERE user_id=?", (uid,))


# ───── рефералы ─────
async def db_ref_done(referee):
    return bool(await db_q1("SELECT 1 FROM ref_log WHERE referee=?", (referee,)))


async def db_ref_month_days(referrer):
    return await db_scalar("SELECT COALESCE(SUM(days),0) FROM ref_log WHERE referrer=? AND ts>?",
                        (referrer, int(time.time()) - 30 * 86400))


async def db_ref_add(referrer, referee, days):
    await db_x("INSERT OR IGNORE INTO ref_log(referrer,referee,days,ts) VALUES(?,?,?,?)",
            (referrer, referee, days, int(time.time())))


async def db_ref_count(uid):
    return await db_scalar("SELECT COUNT(*) FROM users WHERE referrer_id=?", (uid,))


# ════════════════════ services ════════════════════



log = logging.getLogger("wix")
state = {"username": "", "started": time.time()}
_last_name = {}
_throttle = {}


def throttled(key, seconds=3600):
    now = time.time()
    if now - _throttle.get(key, 0) < seconds:
        return True
    _throttle[key] = now
    return False


def is_premium(u):
    return bool(u) and (u["id"] == config.OWNER_ID or u["premium_until"] > time.time())


async def is_admin(uid):
    return await db_is_admin(uid)


def fmt_until(ts):
    if ts >= config.FOREVER:
        return "навсегда ♾"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%d.%m.%Y")


def fmt_duration(seconds):
    seconds = max(0, int(seconds))
    h, m = seconds // 3600, seconds % 3600 // 60
    if h and m:
        return f"{h} ч {m} мин"
    if h:
        return f"{h} ч"
    if m:
        return f"{m} мин"
    return "меньше минуты"


AFK_DEFAULT_TEXT = "💤 Сейчас владелец отошёл.\nПричина: {причина}.\n⏳ Отсутствует: {duration}."
AFK_COOLDOWN = 20 * 60  # не чаще раза в 20 минут на один чат


def afk_render(s):
    reason = s.get("afk_reason") or "не на месте"
    dur = fmt_duration(time.time() - (s.get("afk_since") or time.time()))
    tpl = s.get("afk_text") or AFK_DEFAULT_TEXT
    text = tpl.replace("{причина}", reason).replace("{duration}", dur).replace("{reason}", reason)
    if "{duration}" not in tpl and "⏳" not in tpl:
        text += f"\n⏳ Отсутствует: {dur}"
    return text


def afk_status_text(user):
    s = user["s"]
    if not s.get("afk_on"):
        return ("<b>💤 АФК выключен</b>\nВключить: <code>.афк</code> в бизнес-чате. Бот попросит текст и задержку автоответа.\n"
                "Повторная команда <code>.афк</code> выключает режим.\n"
                f"Сейчас текст: {E(s.get('afk_text') or AFK_DEFAULT_TEXT)}")
    dur = fmt_duration(time.time() - s["afk_since"])
    delay = int(s.get("afk_delay") or AFK_COOLDOWN)
    return (f"<b>💤 АФК включён</b>\nТекст: {E(s.get('afk_reason') or 'не на месте')}\nОтсутствует: {dur}\nЗадержка между ответами одному собеседнику: {fmt_duration(delay)}\n\n"
            f"Текст уведомления:\n{E(s.get('afk_text') or AFK_DEFAULT_TEXT)}\n\nВыключить: повторно напиши <code>.афк</code>")


def plan_label(days):
    return "навсегда" if days == 0 else f"{days} дн."


def uptime():
    s = int(time.time() - state["started"])
    return f"{s // 86400}д {s % 86400 // 3600}ч {s % 3600 // 60}м"


# ───── цены ─────
async def get_prices():
    p = {k: list(v) for k, v in config.PLANS.items()}
    try:
        for k, v in json.loads(await db_kv_get("prices") or "{}").items():
            if k in p:
                p[k][1] = int(v)
    except Exception:
        pass
    pct = 0
    try:
        d = json.loads(await db_kv_get("discount") or "{}")
        if d.get("until", 0) > time.time():
            pct = int(d.get("pct", 0))
    except Exception:
        pass
    return {k: dict(days=v[0], base=v[1], stars=max(1, round(v[1] * (100 - pct) / 100)), pct=pct) for k, v in p.items()}


async def trial_days():
    return int(await db_kv_get("trial_days", config.TRIAL_DAYS))


# ───── отправка ─────
async def notify(bot: Bot, uid, text, kb=None):
    """Сообщение владельцу в чат с ботом."""
    conn = await db_active_conn(uid)
    chat = (conn or {}).get("user_chat_id") or uid
    for target in dict.fromkeys([chat, uid]):
        try:
            await bot.send_message(target, text, reply_markup=kb)
            return True
        except Exception as e:
            log.debug("notify fail %s: %s", target, e)
    return False


async def bsend(bot: Bot, conn_id, chat_id, text):
    return await bot.send_message(chat_id, text, business_connection_id=conn_id, parse_mode=None)


async def bedit(bot: Bot, conn_id, chat_id, msg_id, text):
    for _ in range(2):
        try:
            await bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                                        business_connection_id=conn_id, parse_mode=None)
            return
        except TelegramRetryAfter as e:
            await asyncio.sleep(min(e.retry_after, 10) + 0.5)
        except TelegramBadRequest as e:
            if "not modified" in str(e).lower():
                return
            raise


def clean_anim_text(value):
    """Убирает RP-вставки в звёздочках, сохраняя обычный текст и эмодзи."""
    value = re.sub(r"\*[^*]*\*", "", str(value or ""))
    return re.sub(r"[ \t]{2,}", " ", value).strip()


async def run_anim(bot, conn_id, chat_id, pre, frames, delay=None):
    head = (clean_anim_text(pre) + "\n") if pre else ""
    clean_frames = [clean_anim_text(frame) for frame in frames]
    clean_frames = [frame for frame in clean_frames if frame]
    if not clean_frames:
        return

    frame_delay = max(config.ANIM_MIN_FRAME_DELAY, delay if delay is not None else config.ANIM_FRAME_DELAY)
    msg = await bsend(bot, conn_id, chat_id, head + clean_frames[0])
    last = head + clean_frames[0]

    for frame in clean_frames[1:]:
        # Telegram не поддерживает прозрачность и сдвиг текста в сообщениях.
        # Вместо этого используем короткое поэтапное появление слов без резких скачков.
        if config.ANIM_REVEAL_WORDS:
            prefix, sep, line = frame.rpartition("\n")
            lead = prefix + sep if sep else ""
            words = line.split()
            max_steps = max(1, min(config.ANIM_MAX_WORD_STEPS, len(words) - 1))
            if len(words) >= 4 and max_steps > 0:
                for step in range(1, max_steps + 1):
                    count = max(1, round(len(words) * step / (max_steps + 1)))
                    partial = head + lead + " ".join(words[:count]) + " …"
                    if partial != last:
                        await asyncio.sleep(max(0.25, config.ANIM_WORD_DELAY))
                        try:
                            await bedit(bot, conn_id, chat_id, msg.message_id, partial)
                            last = partial
                        except Exception as e:
                            log.warning("anim reveal failed: %s", e)
                            return

        target = head + frame
        await asyncio.sleep(frame_delay)
        if target == last:
            continue
        try:
            await bedit(bot, conn_id, chat_id, msg.message_id, target)
            last = target
        except Exception as e:
            log.warning("anim edit failed: %s", e)
            break


def lock_kb(user):
    rows = [[InlineKeyboardButton(text="⭐ Купить подписку", callback_data="m:sub")]]
    if not user["trial_used"]:
        rows.append([InlineKeyboardButton(text="🎁 Пробный период", callback_data="trial")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ───── часы в имени ─────
async def apply_clock(bot: Bot, user, conn=None):
    s = user["s"]
    if not s.get("clock_on") or not s.get("tz"):
        return
    conn = conn or await db_active_conn(user["id"])
    if not conn or not conn["can_edit_name"]:
        return
    prem = is_premium(user)
    cities = [tuple(c) for c in s["cities"]] if prem and s["cities"] else [(s["tz"], s.get("city_label") or "")]
    tz, label = cities[(int(time.time()) // 60) % len(cities)]
    dt = now_in(tz)
    font = s["font"] if prem else "normal"
    template = s["template"] if prem else DEFAULT_TEMPLATE
    t = fmt_time(dt, s["fmt24"], font, s["clock_emoji"])
    if len(cities) > 1 and "{город}" not in template:
        t = f"{label} {t}"
    first, last = build_name(s, template, t, label)
    if not first:
        return
    if _last_name.get(user["id"]) == (first, last):
        return
    try:
        await bot.set_business_account_name(business_connection_id=conn["conn_id"], first_name=first, last_name=last)
        _last_name[user["id"]] = (first, last)
    except TelegramRetryAfter:
        pass
    except TelegramBadRequest as e:
        if "not modified" in str(e).lower():
            _last_name[user["id"]] = (first, last)
            return
        log.warning("set name failed: %s", e)
        if not throttled(("nm", user["id"]), 6 * 3600):
            await notify(bot, user["id"], f"⚠️ Не получилось обновить имя: {e}\nПроверь, что у бота есть право «Менять имя».")


async def restore_name(bot: Bot, user, conn=None):
    s = user["s"]
    conn = conn or await db_active_conn(user["id"])
    _last_name.pop(user["id"], None)
    if not conn or not s.get("orig_first"):
        return False
    try:
        await bot.set_business_account_name(business_connection_id=conn["conn_id"],
                                            first_name=s["orig_first"], last_name=s.get("orig_last") or "")
        return True
    except Exception as e:
        log.warning("restore name failed: %s", e)
        return False


# ───── рефералы ─────
async def ref_reward(bot: Bot, buyer_id, plan_days):
    u = await db_get_user(buyer_id)
    if not u or not u["referrer_id"]:
        return
    if plan_days != 0 and plan_days < config.REF_MIN_DAYS:
        return
    if await db_ref_done(buyer_id):
        return
    ref = u["referrer_id"]
    left = config.REF_MONTH_CAP - await db_ref_month_days(ref)
    days = min(config.REF_DAYS, left)
    if days <= 0:
        return
    await db_ref_add(ref, buyer_id, days)
    await db_add_days(ref, days)
    await notify(bot, ref, f"🎉 Твой друг купил подписку! Тебе начислено +{days} дн. премиума.")


async def invite_reward(bot: Bot, ref):
    """Награда за каждых REF_INVITE_COUNT новых друзей."""
    total = await db_ref_count(ref)
    month = await db_scalar("SELECT COUNT(*) FROM users WHERE referrer_id=? AND joined_at>?",
                            (ref, int(time.time()) - 30 * 86400))
    if not await db_get_user(ref) or total % config.REF_INVITE_COUNT or month > config.REF_INVITE_CAP:
        return
    await db_add_days(ref, config.REF_INVITE_DAYS)
    await notify(bot, ref, f"🎉 Приглашено друзей: {total}. Тебе начислено +{config.REF_INVITE_DAYS} дн. премиума!")


# ───── фоновые задачи ─────
async def clock_loop(bot: Bot):
    while True:
        try:
            rows = await db_q("SELECT id FROM users WHERE banned=0 AND settings LIKE ?", ('%"clock_on": true%',))
            for r in rows:
                user = await db_get_user(r["id"])
                await apply_clock(bot, user)
                await asyncio.sleep(0.3)
        except Exception:
            log.exception("clock_loop")
        await asyncio.sleep(60 - time.time() % 60 + 1)


async def reminders_loop(bot: Bot):
    while True:
        try:
            for r in await db_due_reminders():
                await db_del_reminder(r["id"])
                if r["kind"] == "remind":
                    await notify(bot, r["user_id"], f"⏰ Напоминание:\n{r['text']}")
                else:
                    conn = await db_get_conn(r["conn_id"])
                    if conn and conn["active"]:
                        try:
                            await bsend(bot, r["conn_id"], r["chat_id"], r["text"])
                        except Exception as e:
                            await notify(bot, r["user_id"], f"⚠️ Не смог отправить отложенное сообщение: {e}")
        except Exception:
            log.exception("reminders_loop")
        await asyncio.sleep(5)


async def expiry_loop(bot: Bot):
    while True:
        try:
            now = int(time.time())
            rows = await db_q("SELECT id FROM users WHERE premium_until>0 AND premium_until<?", (config.FOREVER,))
            for r in rows:
                u = await db_get_user(r["id"])
                s, until = u["s"], u["premium_until"]
                if until < now and s["exp_done"] != until:
                    s["exp_done"] = until
                    await db_save_s(u["id"], s)
                    await notify(bot, u["id"], "⌛ Подписка закончилась. Данные сохранены, продли — и всё вернётся.", lock_kb(u))
                elif now <= until < now + 86400 and s["exp_warn"] != until:
                    s["exp_warn"] = until
                    await db_save_s(u["id"], s)
                    await notify(bot, u["id"], "⏳ Подписка закончится меньше чем через сутки. Продли, чтобы ничего не отключилось.", lock_kb(u))
            await db_purge_old()
        except Exception:
            log.exception("expiry_loop")
        await asyncio.sleep(3600)


async def send_backup(bot: Bot, to):
    tmp = f"backup_{datetime.now(timezone.utc):%Y%m%d_%H%M}.db"

    def _copy():
        src, dst = sqlite3.connect(config.DB_PATH), sqlite3.connect(tmp)
        src.backup(dst)
        src.close()
        dst.close()

    await asyncio.get_running_loop().run_in_executor(None, _copy)
    try:
        await bot.send_document(to, FSInputFile(tmp), caption="💾 Бэкап базы Wix Assistant")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


async def backup_loop(bot: Bot):
    await asyncio.sleep(120)
    while True:
        try:
            await send_backup(bot, config.OWNER_ID)
        except Exception:
            log.exception("backup_loop")
        await asyncio.sleep(86400)


# ════════════════════ ui ════════════════════



log = logging.getLogger("wix")
E = html.escape


def btn(text, cb):
    return InlineKeyboardButton(text=text, callback_data=cb)


def creator_btn():
    return InlineKeyboardButton(text="👨‍💻 Связаться с создателем", url=f"https://t.me/{config.OWNER_USERNAME}")


def back_kb(extra=None):
    b = InlineKeyboardBuilder()
    for row in extra or []:
        b.row(*row)
    b.row(btn("⬅️ В меню", "m:menu"))
    return b.as_markup()


def main_kb():
    b = InlineKeyboardBuilder()
    b.row(btn("📜 Команды", "m:cmds1"), btn("👤 Профиль", "m:profile"))
    b.row(btn("⭐ Подписка", "m:sub"), btn("⚙️ Настройки", "m:settings"))
    b.row(btn("🎁 Пригласить друга", "m:ref"), btn("❓ Как подключить", "m:how"))
    b.row(creator_btn())
    return b.as_markup()


def menu_text(user):
    if is_premium(user):
        st = "💎 Премиум " + ("(владелец)" if user["id"] == config.OWNER_ID else "до " + fmt_until(user["premium_until"]))
    else:
        st = "🆓 Бесплатный доступ"
    return (f"<b>{config.BOT_NAME}</b> — помощник для Telegram Business\n\n"
            "✨ Анимации в личных чатах\n🕐 Живое время в твоём имени\n🤖 Автоответ и приветствия\n"
            "🎲 Игры, калькулятор, курс валют\n\n"
            f"Статус: {st}\n👨‍💻 Создатель: @{config.OWNER_USERNAME}")


def connect_kb():
    username = state.get("username") or ""
    rows = [
        [InlineKeyboardButton(text="⚙️ Открыть настройки Telegram", url="tg://settings")],
        [InlineKeyboardButton(text="📋 Скопировать юзернейм", copy_text={"text": f"@{username}"})],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def connect_text():
    username = state.get("username") or "указан в кнопке копирования"
    return ("<b>Подключи Wix Assistant к Telegram Business</b>\n\n"
            "Пока бот не подключён к твоему аккаунту, автоматизация личных чатов работать не будет.\n\n"
            "1. Нажми «Открыть настройки Telegram».\n"
            "2. Перейди в <b>Telegram Business → Чат-боты</b>.\n"
            f"3. Найди и выбери <code>@{username}</code>.\n"
            "4. Разреши нужные действия: отвечать и читать сообщения, менять имя, описание и фото профиля; удаление — если хочешь использовать функции очистки.\n"
            "5. Сохрани подключение. После этого бот автоматически пришлёт главное меню.\n\n"
            "Если раздел не открывается по кнопке, зайди в настройки вручную.")


async def send_menu(bot: Bot, chat_id, user):
    # До получения активного BusinessConnection показываем только инструкцию подключения.
    conn = await db_active_conn(user["id"])
    if not conn:
        return await bot.send_message(chat_id, connect_text(), reply_markup=connect_kb())
    text, kb = menu_text(user), main_kb()
    media = config.MENU_MEDIA
    try:
        if media.startswith("gif:"):
            await bot.send_animation(chat_id, media[4:], caption=text, reply_markup=kb)
            return
        if media:
            await bot.send_photo(chat_id, media, caption=text, reply_markup=kb)
            return
    except Exception as e:
        log.warning("menu media failed: %s", e)
    await bot.send_message(chat_id, text, reply_markup=kb)


def how_text():
    return connect_text()


def commands_text(page):
    if page == 1:
        return ("<b>✨ Бесплатные команды</b>\n"
                "<i>Аргументы в [скобках]. Команду можно писать после текста: привет .целую</i>\n\n"
                "<b>Доброе</b>\n.доброе утро · .сладких снов · .спокойной ночи · .с добрым · .спасибо · .др · .ёлка · .тыква\n\n"
                "<b>Эмоции</b>\n.извини · .целую · .грущу · .смешно · .ору · .фу · .жду · .спишь?\n\n"
                "<b>Приколы</b>\n.печатает · .пиу · .гав · .мяу · .бе · .лох · .тупой · .бан\n\n"
                "<b>Игровые</b>\n.тролль · .кто я · .кубик · .монетка · .шар [вопрос] · .печать [текст]\n\n"
                "<b>Время в имени</b>\n.время [город] — включить\n.время выкл / вкл\n"
                ".стиль формат 12|24\n.стиль эмодзи вкл|выкл\n.стиль место имя|фамилия\n\n"
                "<b>Полезное</b>\n.рандом [от] [до] · .выбор [а, б, в] · .калк [пример] · .курс\n"
                ".удалить [число] (до 10)\n\n"
                "<b>О боте</b>\n.меню · .команды · .пинг · .профиль · .подписка · .промо [код] · .настройки · .сброс")
    return ("<b>🤤 Премиум-команды</b>\n\n"
            "<b>Романтика</b>\n.люблю · .ты мне нравишься · .тебе · .мы · .скучаю · .ревную · .выходи за меня · .секрет · "
            ".обними · .без тебя никак · .моя · .мой · .красотка · .красавчик\n\n"
            "<b>Резкие</b>\n.иди нахуй (.нах) · .пиздец (.плачу)\n\n"
            "<b>Мемы</b>\n.кринж · .душнила · .изи · .слился · .база · .заебал · .похуй · .нихуя\n\n"
            "<b>Продвинутые</b>\n.взлом [цель] · .вирус · .бомба · .волна [текст] · .гадание · .любовь [имя]\n"
            ".анимация кадр1|кадр2|... · .скорость [0.5–3]\n\n"
            "<b>Время (расширенное)</b>\n.стиль шрифт [название]\n.стиль шаблон [{имя} | {время}]\n.города [Киев, Токио]\n.пресет сохранить|загрузить|список|удалить [имя]\n\n"
            "<b>Автоматизация</b>\n.автоответ [текст|выкл] · .привет [текст|выкл]\n.для автоответ|привет [текст] · .для сброс — для текущего чата\n"
            ".секретарь вкл [3ч] | выкл | текст [...] | слова [а, б] — отвечает за тебя и пересылает важное\n"
            ".афк — настроить/включить АФК; повторная .афк выключает · задержка отдельно для каждого чата\n"
            ".сохр вкл|выкл · .сгор вкл|выкл (медиа из сгорающих при ответе) · .чс (чёрный список чата)\n"
            ".мут — удалять входящие сообщения в этом чате, не отвечая\n"
            ".антимут — если собеседник удаляет твои сообщения (замутил тебя своим ботом), присылаю их заново\n"
            ".удалить [число] (до 100)\n"
            ".через 10м [текст] · .напомни 18:00 [текст]\n\n"
            "<b>Удобство</b>\n.алиас [лв = .люблю] · .префикс [символ]")


def cmds_kb(page):
    b = InlineKeyboardBuilder()
    b.row(btn("✨ Бесплатные" + (" •" if page == 1 else ""), "m:cmds1"),
          btn("🤤 Премиум" + (" •" if page == 2 else ""), "m:cmds2"))
    b.row(btn("⭐ Подписка", "m:sub"))
    b.row(btn("⬅️ В меню", "m:menu"))
    return b.as_markup()


async def sub_view(user):
    prices = await get_prices()
    td = await trial_days()
    lines = ["<b>⭐ Подписка Wix Assistant</b>", ""]
    if is_premium(user):
        lines.append("Сейчас: 💎 " + ("навсегда (владелец)" if user["id"] == config.OWNER_ID else "до " + fmt_until(user["premium_until"])))
        lines.append("Продление добавляется к текущему сроку.")
    else:
        lines.append("Сейчас: 🆓 бесплатный доступ")
    lines.append("")
    b = InlineKeyboardBuilder()
    for k, p in prices.items():
        old = f" <s>{p['base']}</s>" if p["pct"] else ""
        lines.append(f"• {plan_label(p['days']).capitalize()}: {p['stars']} ⭐{old}")
        b.row(btn(f"{plan_label(p['days']).capitalize()} — {p['stars']} ⭐", f"buy:{k}"))
    if prices["7"]["pct"]:
        lines.append(f"\n🏷 Акция −{prices['7']['pct']}%!")
    if not user["trial_used"]:
        lines.append(f"\n🎁 Пробный период: {td} дн. бесплатно, один раз.")
        b.row(btn(f"🎁 Пробный период ({td} дн.)", "trial"))
    lines.append(f"\nВопросы по оплате: @{config.OWNER_USERNAME}")
    b.row(btn("🎟 Промокод", "m:promo"), btn("⬅️ В меню", "m:menu"))
    return "\n".join(lines), b.as_markup()


async def send_sub_view(bot: Bot, chat_id, user, old_message=None):
    text, kb = await sub_view(user)
    if old_message is not None:
        try:
            await old_message.delete()
        except Exception:
            pass
    return await bot.send_message(chat_id, text, reply_markup=kb)


async def profile_text(user):
    conn = await db_active_conn(user["id"])
    s = user["s"]
    prem = "💎 навсегда (владелец)" if user["id"] == config.OWNER_ID else (
        "💎 до " + fmt_until(user["premium_until"]) if is_premium(user) else "🆓 нет")
    clock = f"✅ {E(s['city_label'] or '')}" if s["clock_on"] else "❌ выключено"
    rights = ""
    if conn:
        rights = (f"\n  ответы {'✅' if conn['can_reply'] else '❌'} · удаление {'✅' if conn['can_delete'] else '❌'}"
                  f" · имя {'✅' if conn['can_edit_name'] else '❌'}")
    return (f"<b>👤 Профиль</b>\n\nИмя: {E(user['first_name'] or '—')}\nID: <code>{user['id']}</code>\n"
            f"Подписка: {prem}\nПробный период: {'использован' if user['trial_used'] else 'доступен'}\n"
            f"Business: {'✅ подключён' if conn else '❌ не подключён'}{rights}\n"
            f"Время в имени: {clock}\n18+: {'вкл' if s['adult'] else 'выкл'}\n"
            f"Приглашено друзей: {await db_ref_count(user['id'])}\n\n"
            f"👨‍💻 Создатель: @{config.OWNER_USERNAME}")


def settings_text(user):
    s = user["s"]
    prem = is_premium(user)
    yn = lambda v: "вкл" if v else "выкл"
    cities = ", ".join(E(c[1]) for c in s["cities"]) or "—"
    return (f"<b>⚙️ Настройки</b>\n\nПрефикс: <code>{E(s['prefix'])}</code>\n"
            f"Скорость анимаций: {s['speed']}{'' if prem else ' (премиум)'}\n18+: {yn(s['adult'])}\n\n"
            f"<b>Время</b>\nГород: {E(s['city_label'] or '—')} · {yn(s['clock_on'])}\nФормат: {'24' if s['fmt24'] else '12'}ч · эмодзи: {yn(s['clock_emoji'])}"
            f" · место: {'имя' if s['place'] == 'first' else 'фамилия'}\nШрифт: {s['font']}\nШаблон: <code>{E(s['template'])}</code>\nГорода по очереди: {cities}\n\n"
            f"<b>Автоматизация</b>\nАвтоответ: {E(s['autoreply'] or '—')}\nПриветствие: {E(s['greet'] or '—')}\n"
            f"Секретарь: {yn(s['sec_on'])}\nСохранять удалённые/изменённые: {yn(s['save_on'])}\nЧёрный список чатов: {len(s['blacklist'])}\n"
            f"Алиасы: {len(s['aliases'])} · пресеты: {len(s['presets'])}")


def ref_text(uid):
    link = f"https://t.me/{state['username']}?start=ref_{uid}"
    return ("<b>🎁 Пригласить друга</b>\n\nТвоя ссылка:\n"
            f"<code>{link}</code>\n\nЗа каждых {config.REF_INVITE_COUNT} новых друзей: +{config.REF_INVITE_DAYS} дн. премиума.\n"
            "Друзья получают пробный период. Когда друг купит подписку от "
            f"{config.REF_MIN_DAYS} дней, ты получишь +{config.REF_DAYS} дн. премиума "
            f"(не больше {config.REF_MONTH_CAP} дн. в месяц).")


# ════════════════════ h_private ════════════════════



private_router = Router()
log = logging.getLogger("wix")
E = html.escape


async def show(cb: CallbackQuery, text, kb=None):
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as e:
        if "not modified" in str(e).lower():
            return
        try:
            await cb.message.delete()
        except Exception:
            pass
        await cb.message.answer(text, reply_markup=kb)


async def give_trial(user):
    if user["trial_used"]:
        return False, "Пробный период уже использован."
    days = await trial_days()
    until = await db_add_days(user["id"], days)
    await db_x("UPDATE users SET trial_used=1 WHERE id=?", (user["id"],))
    return True, f"🎁 Пробный период активирован: {days} дн. Премиум до {fmt_until(until)}."


async def redeem(user, code):
    if not code:
        return "Формат: <code>.промо КОД</code>"
    res, val = await db_promo_use(code.strip(), user["id"])
    if res != "ok":
        return f"❌ {val}"
    until = await db_add_days(user["id"], val)
    return f"✅ Промокод активирован: +{plan_label(val)}. Премиум до {fmt_until(until)}."


@private_router.message(CommandStart())
async def cmd_start(m: Message, command: CommandObject, bot: Bot):
    ref = None
    if command.args and command.args.startswith("ref_"):
        try:
            ref = int(command.args[4:])
        except ValueError:
            pass
    user, created = await db_upsert_user(m.from_user, ref)
    if user["banned"]:
        return
    if created and user["referrer_id"]:
        try:
            await invite_reward(bot, user["referrer_id"])
        except Exception:
            log.exception("invite_reward")
    await send_menu(bot, m.chat.id, user)


@private_router.message(Command("menu"))
async def cmd_menu(m: Message, bot: Bot):
    user, _ = await db_upsert_user(m.from_user)
    if not user["banned"]:
        await send_menu(bot, m.chat.id, user)


@private_router.callback_query(F.data.startswith("m:"))
async def menu_cb(cb: CallbackQuery, bot: Bot):
    user, _ = await db_upsert_user(cb.from_user)
    if user["banned"]:
        return await cb.answer()
    page = cb.data[2:]
    if page == "menu":
        try:
            await cb.message.delete()
        except Exception:
            pass
        await send_menu(bot, cb.message.chat.id, user)
    elif page in ("cmds1", "cmds2"):
        n = int(page[-1])
        await show(cb, commands_text(n), cmds_kb(n))
    elif page == "profile":
        await show(cb, await profile_text(user), back_kb())
    elif page == "sub":
        await send_sub_view(bot, cb.message.chat.id, user, cb.message)
    elif page == "settings":
        await show(cb, settings_text(user), back_kb())
    elif page == "ref":
        await show(cb, ref_text(user["id"]), back_kb())
    elif page == "how":
        await show(cb, how_text(), back_kb())
    elif page == "promo":
        await show(cb, "🎟 Отправь сообщением: <code>.промо КОД</code>", back_kb())
    await cb.answer()


@private_router.callback_query(F.data == "trial")
async def trial_cb(cb: CallbackQuery):
    user, _ = await db_upsert_user(cb.from_user)
    ok, text = await give_trial(user)
    await cb.answer(text, show_alert=True)
    if ok:
        user = await db_get_user(user["id"])
        await send_sub_view(cb.bot, cb.message.chat.id, user, cb.message)


@private_router.callback_query(F.data.startswith("buy:"))
async def buy_cb(cb: CallbackQuery, bot: Bot):
    user, _ = await db_upsert_user(cb.from_user)
    if user["banned"]:
        return await cb.answer()
    if await db_kv_get("pay_off") == "1":
        return await cb.answer("Оплата временно отключена", show_alert=True)
    plan = cb.data[4:]
    p = (await get_prices()).get(plan)
    if not p:
        return await cb.answer("Тариф не найден", show_alert=True)
    title = f"{config.BOT_NAME}: {plan_label(p['days'])}"
    await bot.send_invoice(
        chat_id=cb.from_user.id, title=title[:32],
        description=f"Премиум-доступ ко всем командам Wix Assistant ({plan_label(p['days'])}).",
        payload=f"sub:{plan}", currency="XTR", prices=[LabeledPrice(label=title[:32], amount=p["stars"])],
    )
    await cb.answer()


@private_router.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    if await db_kv_get("pay_off") == "1":
        return await q.answer(ok=False, error_message="Оплата временно отключена")
    payload = q.invoice_payload or ""
    valid = False
    if payload.startswith("sub:"):
        valid = payload[4:] in config.PLANS
    elif payload.startswith("shop:"):
        valid = payload[5:] in {"themes", "templates", "priority", "badge"}
    if not valid or q.currency != "XTR":
        return await q.answer(ok=False, error_message="Счёт недействителен. Откройте магазин заново.")
    await q.answer(ok=True)


async def sync_miniapp_payment(user_id, payload, stars, charge_id, premium_until=0):
    """Передаёт подтверждённый платёж в API Mini App; сбой API не отменяет платёж Telegram."""
    try:
        timeout = aiohttp.ClientTimeout(total=8)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{config.MINIAPP_API_URL}/internal/payment-confirm",
                json={"user_id": user_id, "payload": payload, "stars": stars,
                      "charge_id": charge_id, "premium_until": int(premium_until)},
                headers={"X-Bot-Token": config.BOT_TOKEN},
            ) as response:
                if response.status >= 400:
                    log.warning("Mini App payment sync failed: %s %s", response.status, await response.text())
    except Exception:
        log.exception("Mini App payment sync failed")


@private_router.message(F.successful_payment)
async def paid(m: Message, bot: Bot):
    sp = m.successful_payment
    payload = sp.invoice_payload or ""
    user, _ = await db_upsert_user(m.from_user)
    charge_id = sp.telegram_payment_charge_id
    # Telegram может повторно доставить update; повторно товар/подписку не выдаём.
    if await db_q1("SELECT 1 FROM payments WHERE charge_id=?", (charge_id,)):
        return await m.answer("Этот платёж уже обработан ✅")

    if payload.startswith("sub:"):
        plan = payload[4:]
        if plan not in config.PLANS or sp.currency != "XTR":
            await notify(bot, config.OWNER_ID, f"⚠️ Неизвестный платёж: {E(payload)} · {sp.total_amount} ⭐ · ID {user['id']}")
            return await m.answer("Платёж получен, но тариф не распознан. Напиши владельцу бота.")
        days = config.PLANS[plan][0]
        await db_add_payment(user["id"], charge_id, plan, sp.total_amount)
        until = await db_add_days(user["id"], days)
        await sync_miniapp_payment(user["id"], payload, sp.total_amount, charge_id, until)
        await m.answer(f"✅ Оплата прошла! Premium: {plan_label(days)}. Действует до {fmt_until(until)}. Спасибо 💛")
        try:
            await ref_reward(bot, user["id"], days)
        except Exception:
            log.exception("ref_reward")
        purchase = plan_label(days)
    elif payload.startswith("shop:"):
        item_id = payload[5:]
        shop_names = {"themes": "Набор тем", "templates": "Шаблоны", "priority": "Приоритет", "badge": "Значок профиля"}
        if item_id not in shop_names or sp.currency != "XTR":
            await notify(bot, config.OWNER_ID, f"⚠️ Неизвестный товарный платёж: {E(payload)} · {sp.total_amount} ⭐ · ID {user['id']}")
            return await m.answer("Платёж получен, но товар не распознан. Напиши владельцу бота.")
        await db_add_payment(user["id"], charge_id, payload, sp.total_amount)
        await sync_miniapp_payment(user["id"], payload, sp.total_amount, charge_id)
        purchase = shop_names[item_id]
        await m.answer(f"✅ Покупка «{purchase}» оплачена — {sp.total_amount} ⭐. Спасибо!")
    else:
        await notify(bot, config.OWNER_ID, f"⚠️ Платёж с неизвестным payload: {E(payload)} · {sp.total_amount} ⭐ · ID {user['id']}")
        return await m.answer("Платёж получен. Напиши владельцу для проверки.")

    try:
        balance = (await bot.get_my_star_balance()).amount
        balance_line = f"\nБаланс бота: {balance} ⭐"
    except Exception:
        balance_line = ""
    await notify(bot, config.OWNER_ID,
                 f"💰 Покупка Mini App/бота: {E(user['first_name'] or '')} (<code>{user['id']}</code>), "
                 f"{E(purchase)}, {sp.total_amount} ⭐{balance_line}")


@private_router.message(F.text & ~F.text.startswith("."))
async def afk_setup_input(m: Message, bot: Bot):
    user, _ = await db_upsert_user(m.from_user)
    if user["banned"] or not is_premium(user):
        return
    s = user["s"]
    step = s.get("afk_setup_step")
    if not step:
        return
    value = (m.text or "").strip()
    if not value:
        return await m.answer("Отправьте текст сообщением.")
    if step == "text":
        s["afk_setup_text"] = value[:500]
        s["afk_setup_step"] = "delay"
        await db_save_s(user["id"], s)
        return await m.answer("⏳ Через какое время можно повторно отправлять АФК-ответ одному собеседнику?\nНапример: <code>5м</code>, <code>30с</code> или <code>1ч</code>.")
    if step == "delay":
        seconds = parse_duration(value)
        if seconds is None or seconds < 1 or seconds > 7 * 86400:
            return await m.answer("Не понял задержку. Примеры: <code>5м</code>, <code>30с</code>, <code>1ч</code>. Максимум — 7 дней.")
        s["afk_on"] = True
        s["afk_since"] = int(time.time())
        s["afk_reason"] = (s.get("afk_setup_text") or AFK_DEFAULT_TEXT)[:500]
        s["afk_text"] = s["afk_reason"]
        s["afk_delay"] = seconds
        s["afk_until"] = 0
        s["afk_setup_step"] = None
        s["afk_setup_text"] = None
        await db_save_s(user["id"], s)
        return await m.answer(f"💤 АФК включён.\nТекст: {E(s['afk_reason'])}\nЗадержка для каждого собеседника: {E(value)}.\nРежим будет работать, пока ты сам не напишешь <code>.афк</code> в бизнес-чате.")


@private_router.message(F.text.startswith("."))
async def dot_commands(m: Message, bot: Bot):
    user, _ = await db_upsert_user(m.from_user)
    if user["banned"]:
        return
    parts = m.text[1:].strip().split(None, 1)
    if not parts:
        return
    name, args = parts[0].lower(), (parts[1] if len(parts) > 1 else "")
    if name == "отмена":
        s = user["s"]
        if s.get("afk_setup_step"):
            s["afk_setup_step"] = None
            s["afk_setup_text"] = None
            await db_save_s(user["id"], s)
            return await m.answer("Настройка АФК отменена.")
    if name in ("меню", "start"):
        await send_menu(bot, m.chat.id, user)
    elif name == "команды":
        await m.answer(commands_text(1), reply_markup=cmds_kb(1))
    elif name == "профиль":
        await m.answer(await profile_text(user), reply_markup=back_kb())
    elif name == "подписка":
        await send_sub_view(bot, m.chat.id, user)
    elif name == "настройки":
        await m.answer(settings_text(user), reply_markup=back_kb())
    elif name == "промо":
        await m.answer(await redeem(user, args))
    elif name == "пинг":
        await m.answer(f"🏓 Понг! Аптайм: {uptime()}")
    elif name == "афк":
        if args.lower().startswith("текст") and is_premium(user):
            tpl = args[5:].strip()
            s = user["s"]
            if tpl.lower() == "сброс":
                s["afk_text"] = None
            elif "{duration}" in tpl:
                s["afk_text"] = tpl[:500]
            else:
                return await m.answer("В шаблоне обязательно должно быть <code>{duration}</code>.")
            await db_save_s(user["id"], s)
            return await m.answer("✅ Текст АФК обновлён:\n" + E(s["afk_text"] or AFK_DEFAULT_TEXT))
        await m.answer(afk_status_text(user) if is_premium(user) else
                       "🔒 АФК доступен с подпиской. Включается прямо в переписке командой <code>.афк [причина]</code>.")


# ════════════════════ h_business ════════════════════



business_router = Router()
log = logging.getLogger("wix")
E = html.escape
H = {}  # обработчики не-анимационных команд


def cmd(name):
    def deco(f):
        H[name] = f
        return f
    return deco


class Ctx:
    def __init__(self, bot, m, conn, user, pre, args):
        self.bot, self.m, self.conn, self.user = bot, m, conn, user
        self.pre, self.args = pre, args
        self.s = user["s"]
        self.premium = is_premium(user)
        self.chat_id = m.chat.id
        self.conn_id = conn["conn_id"]
        self.deleted = False
        self.pre_used = False

    async def delete_cmd(self):
        try:
            await self.bot.delete_business_messages(business_connection_id=self.conn_id, message_ids=[self.m.message_id])
            self.deleted = True
        except Exception as e:
            self.deleted = False
            self.pre = ""
            if not throttled(("del", self.user["id"]), 3600):
                await self.tell("⚠️ Не смог удалить твою команду из чата. Проверь в Telegram Business → Чат-боты, "
                                f"что у бота есть право «Удалять сообщения».\n<i>{E(str(e))[:150]}</i>")

    async def say(self, text):
        head = (self.pre + "\n") if self.pre else ""
        self.pre_used = True
        await bsend(self.bot, self.conn_id, self.chat_id, head + text)

    async def tell(self, text, kb=None):
        return await notify(self.bot, self.user["id"], text, kb)

    async def save(self):
        await db_save_s(self.user["id"], self.s)

    async def gate(self, label):
        if self.premium:
            return True
        await self.tell(f"🔒 «{label}» доступно с подпиской.", lock_kb(self.user))
        return False


# ───────────────────────── подключение ─────────────────────────
@business_router.business_connection()
async def on_connection(bc: BusinessConnection, bot: Bot):
    r = getattr(bc, "rights", None)

    def g(name, legacy=False):
        if r is not None:
            return int(bool(getattr(r, name, False)))
        return int(bool(getattr(bc, name, False))) if legacy else 0

    can_reply = g("can_reply", True)
    can_edit_name = g("can_edit_name")
    can_delete = g("can_delete_all_messages")
    can_read = g("can_read_messages")
    user, _ = await db_upsert_user(bc.user)
    await db_upsert_conn(bc.id, bc.user.id, bc.user_chat_id, int(bc.is_enabled), can_reply, can_edit_name, can_delete, can_read)
    chat = bc.user_chat_id or bc.user.id
    if not bc.is_enabled:
        if user["s"]["clock_on"]:
            user["s"]["clock_on"] = False
            await db_save_s(user["id"], user["s"])
        try:
            await bot.send_message(chat, connect_text(), reply_markup=connect_kb())
        except Exception as e:
            log.warning("disconnect notice failed: %s", e)
        return
    # чистим чат с ботом и показываем меню
    try:
        tmp = await bot.send_message(chat, "⏳")
        top = tmp.message_id
        ids = list(range(max(1, top - 200), top + 1))
        for i in range(0, len(ids), 100):
            try:
                await bot.delete_messages(chat, ids[i:i + 100])
            except Exception:
                pass
    except Exception as e:
        log.warning("cleanup failed: %s", e)
    await send_menu(bot, chat, user)
    if r is not None:
        missing = []
        if not can_reply:
            missing.append("отвечать на сообщения")
        if not can_read:
            missing.append("читать сообщения")
        if not can_delete:
            missing.append("удалять сообщения (чтобы убирать команды)")
        if not can_edit_name:
            missing.append("менять имя (нужно для времени в имени)")
        if not bool(getattr(r, "can_edit_bio", False)):
            missing.append("менять описание профиля")
        if not bool(getattr(r, "can_edit_profile_photo", False)):
            missing.append("менять фото профиля")
        if missing:
            try:
                await bot.send_message(chat, "⚠️ Не хватает прав: " + ", ".join(missing) +
                                       ".\nОткрой Настройки → Telegram Business → Чат-боты и включи их.")
            except Exception:
                pass


# ───────────────────────── входящие сообщения ─────────────────────────
def extract_media(m: Message):
    """-> (media_type, file_id) для фото/видео/кружка/гифки/файла. Голосовые и аудио не трогаем (кроме гс)."""
    if m.photo:
        return "photo", m.photo[-1].file_id
    if m.video:
        return "video", m.video.file_id
    if m.video_note:
        return "video_note", m.video_note.file_id
    if m.animation:
        return "animation", m.animation.file_id
    if m.document:
        return "document", m.document.file_id
    return None, None


async def send_media(bot: Bot, chat, media_type, media_id, caption=None, spoiler=True, conn_id=None):
    """Отправляет сохранённое медиа. Фото/видео/гифки — сгорающими (спойлер, скрыты до тапа).
    conn_id передаём, только если нужно отправить от имени владельца в его business-чат."""
    kw = dict(business_connection_id=conn_id) if conn_id else {}
    if media_type == "photo":
        return await bot.send_photo(chat, media_id, caption=caption, has_spoiler=spoiler, **kw)
    if media_type == "video":
        return await bot.send_video(chat, media_id, caption=caption, has_spoiler=spoiler, **kw)
    if media_type == "animation":
        return await bot.send_animation(chat, media_id, caption=caption, has_spoiler=spoiler, **kw)
    if media_type == "video_note":
        return await bot.send_video_note(chat, media_id, **kw)  # спойлер для кружков Telegram не поддерживает
    if media_type == "document":
        return await bot.send_document(chat, media_id, caption=caption, **kw)  # и для файлов тоже
    return None


_burn_spoiler_status = {}


async def send_burn_media(bot: Bot, chat, media_type, media_id, caption=None):
    """Отправляет медиа владельцу и ставит его в очередь удаления через BURN_MEDIA_TTL."""
    spoiler_supported = media_type in ("photo", "video", "animation")
    try:
        sent = await send_media(
            bot, chat, media_type, media_id, caption=caption, spoiler=True
        )
        spoiler_ok = bool(sent is not None and spoiler_supported)
    except TelegramBadRequest as e:
        log.info(
            "send_burn_media spoiler rejected: type=%s chat=%s error=%s; retrying without spoiler",
            media_type, chat, e
        )
        try:
            sent = await send_media(
                bot, chat, media_type, media_id, caption=caption, spoiler=False
            )
            spoiler_ok = False
        except Exception:
            log.exception("send_burn_media fallback failed: type=%s chat=%s", media_type, chat)
            return None
    except Exception:
        log.exception("send_burn_media failed: type=%s chat=%s", media_type, chat)
        return None

    if sent is None:
        return None

    burn_scheduled = False
    try:
        delete_at = int(time.time()) + config.BURN_MEDIA_TTL
        await db_x(
            "INSERT OR REPLACE INTO burn_deletions(chat_id, msg_id, delete_at) VALUES(?,?,?)",
            (chat, sent.message_id, delete_at)
        )
        burn_scheduled = True
    except Exception:
        log.exception(
            "send_burn_media schedule failed: type=%s chat=%s msg=%s",
            media_type, chat, sent.message_id
        )

    _burn_spoiler_status[(chat, sent.message_id)] = spoiler_ok
    log.info(
        "burn media sent: media_type=%s chat_id=%s msg_id=%s spoiler_ok=%s burn_scheduled=%s",
        media_type, chat, sent.message_id, spoiler_ok, burn_scheduled
    )
    return sent


_WORD_RE = re.compile(r"^([A-Za-zА-Яа-яЁё]{2,20})(?=[\s.,!?;:]|$)")


def unknown_command_token(text, prefix):
    """Похоже на попытку набрать команду с этим префиксом, но такой команды нет. None, если это обычный текст."""
    if not text or not prefix:
        return None
    i = text.find(prefix)
    while i != -1:
        if i == 0 or text[i - 1].isspace():
            m = _WORD_RE.match(text[i + len(prefix):])
            if m:
                return m.group(1)
        i = text.find(prefix, i + len(prefix))
    return None


async def _cleanup_notice(bot: Bot, conn_id, chat_id, msg_id, delay=5):
    await asyncio.sleep(delay)
    try:
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[msg_id])
    except Exception as e:
        log.info("cleanup notice failed: %s", e)


async def handle_unknown_command(bot: Bot, conn, m: Message):
    try:
        await bot.delete_business_messages(business_connection_id=conn["conn_id"], message_ids=[m.message_id])
    except Exception as e:
        log.info("unknown-cmd delete failed: %s", e)
        return
    try:
        notice = await bsend(bot, conn["conn_id"], m.chat.id,
                             "❌ Команда не найдена или введена неправильно.\nПроверьте правильность написания команды.")
    except Exception as e:
        log.info("unknown-cmd notice failed: %s", e)
        return
    asyncio.create_task(_cleanup_notice(bot, conn["conn_id"], m.chat.id, notice.message_id))


async def afk_turn_off(bot: Bot, user, manual=False):
    s = user["s"]
    if not s.get("afk_on"):
        return
    dur = fmt_duration(time.time() - s["afk_since"])
    s["afk_on"] = False
    s["afk_until"] = 0
    await db_save_s(user["id"], s)
    if not manual:
        await notify(bot, user["id"], f"👋 С возвращением! АФК был включён {dur}. Автоматически выключил.")


@business_router.business_message()
async def on_bmsg(m: Message, bot: Bot):
    conn = await db_get_conn(m.business_connection_id)
    if not conn or not conn["active"] or not m.from_user:
        return
    owner_id = conn["user_id"]
    user = await db_get_user(owner_id)
    if not user or user["banned"]:
        return
    s = user["s"]
    from_owner = m.from_user.id == owner_id
    if not from_owner and conn["can_delete"] and await db_is_muted(conn["conn_id"], m.chat.id):
        try:
            await bot.delete_business_messages(business_connection_id=conn["conn_id"], message_ids=[m.message_id])
            return
        except Exception as e:
            log.info("mute delete failed: %s", e)
    text = m.text or m.caption or ""
    media_type, media_id = extract_media(m)
    if not text and m.content_type != "text":
        text_log = f"[{m.content_type}]"
    else:
        text_log = text
    keep = s["save_on"] and is_premium(user)
    # Медиа сохраняем для обработки BusinessMessagesDeleted независимо от save_on/premium.
    await db_log_msg(conn["conn_id"], m.chat.id, m.message_id, int(from_owner), m.from_user.full_name,
                     text_log if keep else None, media_type, media_id)
    if not from_owner:
        return await incoming(m, bot, conn, user)
    await db_touch_owner(conn["conn_id"], m.chat.id)
    # Сгорающая копия при ответе владельца работает независимо от burn_on и premium.
    if m.reply_to_message:
        await save_replied_media(bot, conn, user, m)
    bl = [int(x) for x in s["blacklist"]]
    parsed = parse_command(text, s) if text else None
    if not parsed and text and m.chat.id not in bl:
        bad = unknown_command_token(text, s.get("prefix") or ".")
        if bad:
            if not flooded(owner_id, config.PUBLIC_COMMANDS_PER_MIN):
                await handle_unknown_command(bot, conn, m)
            else:
                try:
                    await bot.delete_business_messages(business_connection_id=conn["conn_id"], message_ids=[m.message_id])
                except Exception:
                    pass
            return
    if not parsed:
        # обычное сообщение владельца (не команда и не похоже на опечатку в команде)
        if (text or media_type) and is_premium(user) and await db_is_antimute(conn["conn_id"], m.chat.id):
            anti_cache_put(conn["conn_id"], m.chat.id, m.message_id, text, media_type, media_id)
        return
    pre, name, args = parsed
    if m.chat.id in bl and name not in ("чс", "мут", "антимут"):
        return
    ctx = Ctx(bot, m, conn, user, pre, args)
    await run_command(ctx, name)


_burn_seen = set()
_anti_cache = {}       # (conn_id, chat_id, msg_id) -> (ts, text, media_type, media_id, resend_count)
ANTI_MAX_RESEND = 3
ANTI_TTL = 600


def anti_cache_put(conn_id, chat_id, msg_id, text, media_type, media_id, resend_count=0):
    if len(_anti_cache) > 2000:
        for k in list(_anti_cache)[:500]:
            _anti_cache.pop(k, None)
    _anti_cache[(conn_id, chat_id, msg_id)] = (time.time(), text, media_type, media_id, resend_count)


def anti_cache_pop(conn_id, chat_id, msg_id):
    v = _anti_cache.pop((conn_id, chat_id, msg_id), None)
    if v and time.time() - v[0] > ANTI_TTL:
        return None
    return v


async def burn_media_loop(bot: Bot):
    """Удаляет копии медиа по сроку; очередь сохраняется при перезапуске бота."""
    while True:
        try:
            due = await db_q("SELECT chat_id, msg_id FROM burn_deletions WHERE delete_at<=?",
                             (int(time.time()),))
            for item in due:
                try:
                    await bot.delete_message(chat_id=item["chat_id"], message_id=item["msg_id"])
                    log.info("burn media deleted: chat=%s message=%s", item["chat_id"], item["msg_id"])
                except TelegramBadRequest as e:
                    # Сообщение уже удалено или больше недоступно.
                    log.info("burn media already unavailable: %s", e)
                except Exception:
                    # При временной ошибке оставляем запись для следующей попытки.
                    log.exception("burn media delete failed: chat=%s message=%s",
                                  item["chat_id"], item["msg_id"])
                    continue
                await db_x("DELETE FROM burn_deletions WHERE chat_id=? AND msg_id=?",
                           (item["chat_id"], item["msg_id"]))
        except Exception:
            log.exception("burn_media_loop")
        await asyncio.sleep(3)


async def save_replied_media(bot: Bot, conn, user, m: Message):
    """Ответ владельца на чужое медиа -> сгорающая копия в ЛС владельца."""
    r = m.reply_to_message
    if not r or (r.from_user and r.from_user.id == user["id"]):
        return
    key = (m.chat.id, r.message_id)
    if key in _burn_seen:
        return
    media_type, media_id = extract_media(r)
    if not media_type:
        return
    chat = conn["user_chat_id"] or user["id"]
    who = E(r.from_user.full_name) if r.from_user else "?"
    sent = await send_burn_media(
        bot, chat, media_type, media_id, caption=f"🔥 Медиа от {who}"
    )
    if sent is None:
        log.info(
            "save_replied_media: media_type=%s chat_id=%s msg_id=%s spoiler_ok=%s burn_scheduled=%s",
            media_type, chat, r.message_id, False, False
        )
        return
    _burn_seen.add(key)
    spoiler_ok = _burn_spoiler_status.pop((chat, sent.message_id), False)
    scheduled = bool(await db_q1(
        "SELECT 1 FROM burn_deletions WHERE chat_id=? AND msg_id=?",
        (chat, sent.message_id)
    ))
    log.info(
        "save_replied_media: media_type=%s chat_id=%s msg_id=%s spoiler_ok=%s burn_scheduled=%s",
        media_type, chat, sent.message_id, spoiler_ok, scheduled
    )



async def run_command(ctx: Ctx, name):
    uid = ctx.user["id"]
    await ctx.delete_cmd()
    if flooded(uid, config.PUBLIC_COMMANDS_PER_MIN):
        if not throttled(("flood", uid), 60):
            await ctx.tell("⏳ Слишком много команд подряд, подожди минуту.")
        return
    if await db_kv_get("maintenance") == "1" and not await is_admin(uid):
        if not throttled(("maint", uid), 600):
            await ctx.tell("🛠 Технические работы, бот скоро вернётся.")
        return
    is_anim = name in ANIMS
    tier = ANIMS[name]["tier"] if is_anim else FUNCS[name]
    adult = is_anim and ANIMS[name]["adult"]
    if tier == "premium" and not ctx.premium:
        return await locked(ctx, name)
    if adult and not ctx.s["adult"]:
        return await ctx.tell("🔞 18+ команды выключены. Чтобы включить, напиши <code>.18 вкл</code>.")
    try:
        if is_anim:
            await play(ctx, name)
        else:
            await H[name](ctx)
        if ctx.pre and not ctx.pre_used and ctx.deleted:
            await bsend(ctx.bot, ctx.conn_id, ctx.chat_id, ctx.pre)
    except Exception as e:
        log.exception("command %s failed", name)
        await ctx.tell(f"⚠️ Команда «{E(name)}» не сработала: <i>{E(str(e))[:200]}</i>")


async def play(ctx: Ctx, name):
    a = ANIMS[name]
    frames = get_frames(name, ctx.args)
    if not frames:
        return
    delay = config.ANIM_FRAME_DELAY
    if ctx.premium:
        delay = max(config.ANIM_MIN_FRAME_DELAY, delay / (ctx.s["speed"] or 1))
    ctx.pre_used = True
    await run_anim(ctx.bot, ctx.conn_id, ctx.chat_id, ctx.pre, frames, delay)


async def locked(ctx: Ctx, name):
    a = ANIMS.get(name)
    seen = ctx.s["demo_seen"]
    if a and not a["adult"] and name != "анимация" and name not in seen:
        seen.append(name)
        await ctx.save()
        frames = get_frames(name, ctx.args)[:4]
        frames[-1] += f"\n\n🔒 демо · полная версия в премиуме @{state['username']}"
        ctx.pre_used = True
        return await run_anim(ctx.bot, ctx.conn_id, ctx.chat_id, ctx.pre, frames, config.ANIM_FRAME_DELAY)
    await ctx.tell(f"🔒 Команда <code>.{E(name)}</code> доступна с подпиской.", lock_kb(ctx.user))


# ───────────────────────── автоответ / приветствие / сохранение ─────────────────────────
SEC_TEXT = ("Привет! {имя} сейчас не на связи. Я его секретарь 🤖 — передам твоё сообщение, "
            "как только он освободится. Если что-то срочное, напиши слово «срочно».")
SEC_WORDS = ["срочно", "важно", "помоги", "помощь", "позвони", "перезвони", "urgent", "asap", "ответь", "где ты"]


def sec_active(s):
    return bool(s["sec_on"]) and (not s["sec_until"] or s["sec_until"] > time.time())


async def sec_digest(bot: Bot, user):
    s = user["s"]
    missed = s["sec_missed"]
    s["sec_missed"] = {}
    s["sec_on"] = False
    s["sec_until"] = 0
    await db_save_s(user["id"], s)
    if not missed:
        return await notify(bot, user["id"], "📋 Секретарь выключен. Пока тебя не было, никто не писал.")
    total = sum(v["n"] for v in missed.values())
    lines = [f"• <b>{E(v['name'])}</b>: {v['n']} шт. Последнее: {E(v['last'])}"
             for v in sorted(missed.values(), key=lambda v: -v["ts"])[:15]]
    await notify(bot, user["id"], f"📋 <b>Сводка секретаря</b>\nСообщений: {total} из чатов: {len(missed)}\n\n" + "\n".join(lines))


async def secretary(m: Message, bot: Bot, conn, user):
    s = user["s"]
    cid, chat = conn["conn_id"], m.chat.id
    text = m.text or m.caption or f"[{m.content_type}]"
    name = m.from_user.full_name
    rec = s["sec_missed"].get(str(chat)) or {"name": name, "n": 0, "last": "", "ts": 0}
    rec.update(name=name, n=rec["n"] + 1, last=text[:120], ts=int(time.time()))
    s["sec_missed"][str(chat)] = rec
    if len(s["sec_missed"]) > 50:
        oldest = min(s["sec_missed"], key=lambda k: s["sec_missed"][k]["ts"])
        s["sec_missed"].pop(oldest, None)
    await db_save_s(user["id"], s)
    await db_init_chat(cid, chat)
    st = await db_chat_state(cid, chat)
    if time.time() - st["last_auto"] > 3 * 3600:
        reply = (s["sec_text"] or SEC_TEXT).replace("{имя}", user["first_name"] or "владелец")
        await bsend(bot, cid, chat, reply)
        await db_touch_auto(cid, chat)
    words = s["sec_words"] or SEC_WORDS
    low = text.lower()
    if any(w in low for w in words):
        await notify(bot, user["id"], f"🚨 <b>Важное от {E(name)}</b>\n{E(text)[:1500]}")


async def afk_notify(bot: Bot, conn, user, m: Message):
    """Отправляет автоответ с индивидуальной задержкой для каждого собеседника."""
    cid, chat = conn["conn_id"], m.chat.id
    await db_init_chat(cid, chat)
    st = await db_chat_state(cid, chat)
    last = (st["last_afk"] if st else 0) or 0
    delay = max(1, int(user["s"].get("afk_delay") or AFK_COOLDOWN))
    if time.time() - last < delay:
        return
    await bsend(bot, cid, chat, afk_render(user["s"]))
    await db_touch_afk(cid, chat)


async def incoming(m: Message, bot: Bot, conn, user):
    if m.from_user.is_bot or not is_premium(user):
        return
    s = user["s"]
    if s.get("afk_on"):
        return await afk_notify(bot, conn, user, m)
    if s["sec_on"]:
        if sec_active(s):
            return await secretary(m, bot, conn, user)
        await sec_digest(bot, user)  # срок вышел: выключаем и шлём сводку
        user = await db_get_user(user["id"])
        s = user["s"]
    cid, chat = conn["conn_id"], m.chat.id
    pc = s["per_chat"].get(str(chat), {})
    st = await db_chat_state(cid, chat)
    if st is None:
        await db_init_chat(cid, chat)
        greet = pc.get("greet", s["greet"])
        if greet:
            await bsend(bot, cid, chat, greet)
        return
    auto = pc.get("auto", s["autoreply"])
    now = time.time()
    if auto and now - st["last_owner"] > 600 and now - st["last_auto"] > 6 * 3600:
        await bsend(bot, cid, chat, auto)
        await db_touch_auto(cid, chat)


@business_router.edited_business_message()
async def on_edit(m: Message, bot: Bot):
    conn = await db_get_conn(m.business_connection_id)
    if not conn or not conn["active"] or not m.from_user:
        return
    user = await db_get_user(conn["user_id"])
    if not user or not user["s"]["save_on"] or not is_premium(user) or m.from_user.id == conn["user_id"]:
        return
    new = m.text or m.caption or f"[{m.content_type}]"
    old = await db_get_msg(conn["conn_id"], m.chat.id, m.message_id)
    await db_log_msg(conn["conn_id"], m.chat.id, m.message_id, 0, m.from_user.full_name, new)
    if old and old["text"] and old["text"] != new:
        await notify(bot, user["id"], f"✏️ <b>{E(m.from_user.full_name)}</b> изменил(а) сообщение\n"
                                      f"Было: {E(old['text'])[:1500]}\nСтало: {E(new)[:1500]}")


@business_router.deleted_business_messages()
async def on_deleted(ev: BusinessMessagesDeleted, bot: Bot):
    conn = await db_get_conn(ev.business_connection_id)
    if not conn or not conn["active"]:
        return
    user = await db_get_user(conn["user_id"])
    if not user:
        return
    # ── антимут: моё же сообщение пропало (его удалили) -> шлю заново в тот же чат ──
    if is_premium(user) and await db_is_antimute(conn["conn_id"], ev.chat.id):
        for mid in ev.message_ids:
            cached = anti_cache_pop(conn["conn_id"], ev.chat.id, mid)
            if not cached:
                continue
            _, text, media_type, media_id, cnt = cached
            if cnt >= ANTI_MAX_RESEND:
                continue
            try:
                if media_type:
                    m2 = await send_media(bot, ev.chat.id, media_type, media_id, caption=text or None,
                                          spoiler=False, conn_id=conn["conn_id"])
                elif text:
                    m2 = await bsend(bot, conn["conn_id"], ev.chat.id, text)
                else:
                    continue
                if m2 is not None:
                    anti_cache_put(conn["conn_id"], ev.chat.id, m2.message_id, text, media_type, media_id, cnt + 1)
            except Exception as e:
                log.info("antimute resend failed: %s", e)
                continue

    chat = conn["user_chat_id"] or user["id"]
    lines = []
    for mid in ev.message_ids:
        row = await db_get_msg(conn["conn_id"], ev.chat.id, mid)
        if not row or row["from_owner"]:
            continue
        who = row["sender"] or "?"
        if row["media_type"] and row["media_id"]:
            caption = f"🗑 Удалённое медиа от {E(who)}" + (
                f": {E(row['text'])[:300]}" if row["text"] else ""
            )
            sent = await send_burn_media(
                bot, chat, row["media_type"], row["media_id"], caption=caption
            )
            if sent is None:
                log.info(
                    "on_deleted: media_type=%s chat_id=%s msg_id=%s spoiler_ok=%s burn_scheduled=%s",
                    row["media_type"], chat, mid, False, False
                )
                lines.append(f"• <b>{E(who)}</b>: [{row['media_type']}] (не смог переслать — файл недоступен)")
                continue
            spoiler_ok = _burn_spoiler_status.pop((chat, sent.message_id), False)
            scheduled = bool(await db_q1(
                "SELECT 1 FROM burn_deletions WHERE chat_id=? AND msg_id=?",
                (chat, sent.message_id)
            ))
            log.info(
                "on_deleted: media_type=%s chat_id=%s msg_id=%s spoiler_ok=%s burn_scheduled=%s",
                row["media_type"], chat, sent.message_id, spoiler_ok, scheduled
            )
        elif row["text"] and user["s"]["save_on"] and is_premium(user):
            lines.append(f"• <b>{E(who)}</b>: {E(row['text'])[:500]}")
    if lines:
        await notify(bot, user["id"], "🗑 Удалены сообщения собеседника:\n" + "\n".join(lines[:15]))



# ───────────────────────── команды: о боте ─────────────────────────
@cmd("меню")
async def c_menu(ctx):
    await send_menu(ctx.bot, ctx.conn["user_chat_id"] or ctx.user["id"], ctx.user)


@cmd("команды")
async def c_cmds(ctx):
    await ctx.tell(commands_text(1), cmds_kb(1))


@cmd("пинг")
async def c_ping(ctx):
    await ctx.tell(f"🏓 Понг! Аптайм: {uptime()}")


@cmd("профиль")
async def c_profile(ctx):
    await ctx.tell(await profile_text(ctx.user), back_kb())


@cmd("подписка")
async def c_sub(ctx):
    await send_sub_view(ctx.bot, ctx.user["id"], ctx.user)


@cmd("настройки")
async def c_settings(ctx):
    await ctx.tell(settings_text(ctx.user), back_kb())


@cmd("промо")
async def c_promo(ctx):
    await ctx.tell(await redeem(ctx.user, ctx.args))


@cmd("сброс")
async def c_reset(ctx):
    s = ctx.s
    was_on = s["clock_on"]
    keep = {k: s[k] for k in ("orig_first", "orig_last", "demo_seen", "exp_warn", "exp_done")}
    s.clear()
    s.update(copy_defaults())
    s.update(keep)
    await ctx.save()
    if was_on:
        await restore_name(ctx.bot, ctx.user, ctx.conn)
    await ctx.tell("♻️ Все настройки сброшены. Имя возвращено.")


def copy_defaults():
    import copy
    return copy.deepcopy(DB_DEFAULTS)


@cmd("18")
async def c_adult(ctx):
    v = ctx.args.lower()
    if v not in ("вкл", "выкл"):
        return await ctx.tell("Формат: <code>.18 вкл</code> или <code>.18 выкл</code>")
    ctx.s["adult"] = v == "вкл"
    await ctx.save()
    await ctx.tell("🔞 18+ анимации " + ("включены (нужна подписка)." if ctx.s["adult"] else "выключены."))


# ───────────────────────── время в имени ─────────────────────────
async def enable_clock(ctx):
    if not ctx.conn["can_edit_name"]:
        await ctx.tell("⚠️ У бота нет права «Менять имя». Включи его: Настройки → Telegram Business → Чат-боты.")
        return False
    s = ctx.s
    if not s["clock_on"] or not s["orig_first"]:
        bc = await ctx.bot.get_business_connection(ctx.conn_id)
        s["orig_first"] = bc.user.first_name
        s["orig_last"] = bc.user.last_name or ""
    s["clock_on"] = True
    await ctx.save()
    await apply_clock(ctx.bot, ctx.user, ctx.conn)
    return True


@cmd("время")
async def c_time(ctx):
    s, a = ctx.s, ctx.args.strip()
    low = a.lower()
    if low in ("выкл", "off", "стоп"):
        if s["clock_on"]:
            s["clock_on"] = False
            await ctx.save()
            await restore_name(ctx.bot, ctx.user, ctx.conn)
        return await ctx.tell("⏹ Время в имени выключено, имя возвращено.")
    if low in ("вкл", "on"):
        if not s["tz"]:
            return await ctx.tell("Сначала укажи город: <code>.время Киев</code>")
    elif not a:
        return await ctx.tell("Формат: <code>.время Киев</code>, <code>.время выкл</code>, <code>.время вкл</code>\n"
                              "Можно писать город, часовой пояс (<code>Europe/Kyiv</code>) или смещение (<code>UTC+3</code>).")
    else:
        res = resolve_city(a)
        if not res:
            return await ctx.tell(f"Не нашёл город «{E(a)}». Попробуй другой или пояс вида <code>Europe/Berlin</code> / <code>UTC+2</code>.")
        s["tz"], s["city_label"] = res
    if await enable_clock(ctx):
        await ctx.tell(f"✅ Время в имени включено: {E(s['city_label'] or s['tz'])}")


@cmd("стиль")
async def c_style(ctx):
    s = ctx.s
    parts = ctx.args.split(None, 1)
    sub = parts[0].lower() if parts else ""
    val = parts[1].strip() if len(parts) > 1 else ""
    vl = val.lower()
    if sub == "формат" and vl in ("12", "24"):
        s["fmt24"] = vl == "24"
    elif sub == "эмодзи" and vl in ("вкл", "выкл"):
        s["clock_emoji"] = vl == "вкл"
    elif sub == "место" and vl in ("имя", "фамилия"):
        s["place"] = "first" if vl == "имя" else "last"
    elif sub == "шрифт":
        if not await ctx.gate("Шрифт времени"):
            return
        if vl not in FONT_RU:
            return await ctx.tell(f"Шрифты: {FONT_NAMES}\nПример: <code>.стиль шрифт жирный</code>")
        s["font"] = FONT_RU[vl]
    elif sub == "шаблон":
        if not await ctx.gate("Свой шаблон времени"):
            return
        if "{время}" not in val:
            return await ctx.tell("В шаблоне должно быть <code>{время}</code>. Пример: <code>.стиль шаблон {имя} | {время}</code>\n"
                                  "Ещё доступны <code>{имя}</code> и <code>{город}</code>.")
        s["template"] = val[:60]
    else:
        return await ctx.tell("<b>.стиль</b>\nформат 12|24 · эмодзи вкл|выкл · место имя|фамилия\n"
                              "🔒 шрифт [название] · шаблон [текст]")
    await ctx.save()
    if s["clock_on"]:
        await apply_clock(ctx.bot, ctx.user, ctx.conn)
    await ctx.tell("✅ Оформление времени обновлено.")


@cmd("города")
async def c_cities(ctx):
    if not await ctx.gate("Несколько городов"):
        return
    s, a = ctx.s, ctx.args.strip()
    if not a or a.lower() in ("выкл", "off"):
        s["cities"] = []
        await ctx.save()
        return await ctx.tell("Города по очереди выключены. Формат: <code>.города Киев, Токио, Лондон</code>")
    res, bad = [], []
    for it in [x.strip() for x in re.split(r"[;,]", a) if x.strip()][:5]:
        r = resolve_city(it)
        (res.append(list(r)) if r else bad.append(it))
    if not res:
        return await ctx.tell("Не нашёл ни одного города.")
    s["cities"] = res
    s["tz"], s["city_label"] = res[0]
    if await enable_clock(ctx):
        extra = f"\nНе нашёл: {E(', '.join(bad))}" if bad else ""
        await ctx.tell("✅ Города по очереди: " + ", ".join(E(c[1]) for c in res) + extra)


PRESET_KEYS = ("fmt24", "clock_emoji", "place", "font", "template", "cities", "tz", "city_label")


@cmd("пресет")
async def c_preset(ctx):
    if not await ctx.gate("Пресеты"):
        return
    s = ctx.s
    parts = ctx.args.split(None, 1)
    sub = parts[0].lower() if parts else ""
    name = parts[1].strip()[:20] if len(parts) > 1 else ""
    if sub == "список":
        return await ctx.tell("Пресеты: " + (", ".join(E(k) for k in s["presets"]) or "—"))
    if sub in ("сохранить", "загрузить", "удалить") and name:
        if sub == "сохранить":
            s["presets"][name] = {k: s[k] for k in PRESET_KEYS}
        elif name not in s["presets"]:
            return await ctx.tell("Такого пресета нет.")
        elif sub == "удалить":
            del s["presets"][name]
        else:
            s.update(s["presets"][name])
        await ctx.save()
        if sub == "загрузить" and s["clock_on"]:
            await apply_clock(ctx.bot, ctx.user, ctx.conn)
        return await ctx.tell(f"✅ Пресет «{E(name)}»: {sub}.")
    await ctx.tell("<b>.пресет</b> сохранить|загрузить|удалить [имя] · список")


@cmd("алиас")
async def c_alias(ctx):
    if not await ctx.gate("Алиасы"):
        return
    s, a = ctx.s, ctx.args.strip()
    if a.lower() == "список":
        return await ctx.tell("Алиасы:\n" + ("\n".join(f"{E(k)} = {E(v)}" for k, v in s["aliases"].items()) or "—"))
    if a.lower().startswith("удалить "):
        s["aliases"].pop(a[8:].strip().lower(), None)
        await ctx.save()
        return await ctx.tell("✅ Алиас удалён.")
    m = re.fullmatch(r"(\S{1,15})\s*=\s*(.+)", a)
    if not m:
        return await ctx.tell("Формат: <code>.алиас лв = .люблю</code> · <code>.алиас список</code> · <code>.алиас удалить лв</code>")
    name, target = m.group(1).lower(), m.group(2).strip()
    target = target[len(s["prefix"]):] if target.startswith(s["prefix"]) else target.lstrip(".")
    if len(s["aliases"]) >= 30:
        return await ctx.tell("Максимум 30 алиасов.")
    s["aliases"][name] = target
    await ctx.save()
    await ctx.tell(f"✅ Теперь <code>{E(s['prefix'] + name)}</code> = <code>{E(s['prefix'] + target)}</code>")


@cmd("префикс")
async def c_prefix(ctx):
    if not await ctx.gate("Свой префикс"):
        return
    p = ctx.args.strip()
    if not p or len(p) > 2 or p.isalnum():
        return await ctx.tell("Формат: <code>.префикс !</code> (1–2 символа, не буквы и цифры). Вернуть точку: <code>.префикс .</code>")
    ctx.s["prefix"] = p
    await ctx.save()
    await ctx.tell(f"✅ Теперь команды начинаются с <code>{E(p)}</code>")


@cmd("скорость")
async def c_speed(ctx):
    if not await ctx.gate("Скорость анимаций"):
        return
    try:
        v = float(ctx.args.replace(",", "."))
        assert 0.5 <= v <= 3
    except Exception:
        return await ctx.tell("Формат: <code>.скорость 1.5</code> (от 0.5 до 3)")
    ctx.s["speed"] = v
    await ctx.save()
    await ctx.tell(f"✅ Скорость анимаций: ×{v}")


# ───────────────────────── автоматизация ─────────────────────────
async def _text_setting(ctx, key, title):
    if not await ctx.gate(title):
        return
    a = ctx.args.strip()
    if not a:
        return await ctx.tell(f"Формат: <code>.{'автоответ' if key == 'autoreply' else 'привет'} текст</code> или <code>выкл</code>")
    ctx.s[key] = None if a.lower() in ("выкл", "off") else a[:1000]
    await ctx.save()
    await ctx.tell(f"✅ {title}: " + (E(ctx.s[key]) if ctx.s[key] else "выключено"))


@cmd("автоответ")
async def c_auto(ctx):
    await _text_setting(ctx, "autoreply", "Автоответ")


@cmd("привет")
async def c_greet(ctx):
    await _text_setting(ctx, "greet", "Приветствие")


@cmd("для")
async def c_for(ctx):
    if not await ctx.gate("Настройки для чата"):
        return
    parts = ctx.args.split(None, 1)
    kind = parts[0].lower() if parts else ""
    text = parts[1].strip()[:1000] if len(parts) > 1 else ""
    key = str(ctx.chat_id)
    pc = ctx.s["per_chat"].setdefault(key, {})
    if kind == "автоответ" and text:
        pc["auto"] = text
    elif kind == "привет" and text:
        pc["greet"] = text
    elif kind == "сброс":
        ctx.s["per_chat"].pop(key, None)
    else:
        return await ctx.tell("Пиши в нужном чате: <code>.для автоответ текст</code> · <code>.для привет текст</code> · <code>.для сброс</code>")
    await ctx.save()
    await ctx.tell("✅ Настройки для этого чата сохранены.")


@cmd("сохр")
async def c_save(ctx):
    if not await ctx.gate("Сохранение сообщений"):
        return
    v = ctx.args.lower()
    if v not in ("вкл", "выкл"):
        return await ctx.tell("Формат: <code>.сохр вкл</code> / <code>.сохр выкл</code>")
    ctx.s["save_on"] = v == "вкл"
    await ctx.save()
    await ctx.tell("✅ Сохранение удалённых и изменённых сообщений собеседников: " + v)


@cmd("афк")
async def c_afk(ctx):
    if not await ctx.gate("Режим АФК"):
        return
    s = ctx.s
    if s.get("afk_on"):
        await afk_turn_off(ctx.bot, ctx.user, manual=True)
        return await ctx.tell("👋 АФК выключен. Сохранённый текст и задержка остались без изменений.")
    # Если пользователь уже настраивал АФК, повторно используем сохранённые значения.
    saved_text = s.get("afk_text") or s.get("afk_reason")
    saved_delay = int(s.get("afk_delay") or AFK_COOLDOWN)
    if saved_text:
        s["afk_on"] = True
        s["afk_since"] = int(time.time())
        s["afk_reason"] = saved_text[:500]
        s["afk_text"] = saved_text[:500]
        s["afk_delay"] = saved_delay
        s["afk_until"] = 0
        s["afk_setup_step"] = None
        s["afk_setup_text"] = None
        await ctx.save()
        return await ctx.tell(
            f"💤 АФК включён.\nТекст: {E(s['afk_text'])}\n"
            f"Задержка для каждого собеседника: {fmt_duration(saved_delay)}.\n"
            "Чтобы выключить режим, повторно напиши <code>.афк</code>."
        )
    s["afk_setup_step"] = "text"
    s["afk_setup_text"] = None
    await ctx.save()
    await ctx.tell("💤 <b>Настройка АФК</b>\nОтправьте мне в личные сообщения текст, который я буду отправлять собеседникам.\nНапример: <i>Отошёл, скоро вернусь.</i>\n\nДля отмены отправьте боту <code>.отмена</code>.")


@cmd("неафк")
async def c_unafk(ctx):
    if ctx.s.get("afk_setup_step"):
        ctx.s["afk_setup_step"] = None
        ctx.s["afk_setup_text"] = None
        await ctx.save()
    if not ctx.s.get("afk_on"):
        return await ctx.tell("АФК и так выключен.")
    await afk_turn_off(ctx.bot, ctx.user, manual=True)
    await ctx.tell("👋 АФК выключен вручную.")


@cmd("секретарь")
async def c_secretary(ctx):
    if not await ctx.gate("Режим секретаря"):
        return
    s = ctx.s
    parts = ctx.args.split(None, 1)
    sub = parts[0].lower() if parts else "статус"
    val = parts[1].strip() if len(parts) > 1 else ""
    if sub == "вкл":
        sec = parse_duration(val.split()[0]) if val else 0
        if val and not sec:
            return await ctx.tell("Формат: <code>.секретарь вкл</code> или <code>.секретарь вкл 3ч</code> (с, м, ч, д; до 7 дней)")
        s["sec_on"] = True
        s["sec_until"] = int(time.time()) + min(sec, 7 * 86400) if sec else 0
        s["sec_missed"] = {}
        await ctx.save()
        left = f"на {val.split()[0]}" if sec else "пока не выключишь командой <code>.секретарь выкл</code>"
        return await ctx.tell(f"🤖 Секретарь включён {left}.\nОн отвечает собеседникам за тебя (раз в 3 часа на чат), "
                              "важное (слова вроде «срочно») пересылает сюда сразу, остальное придёт сводкой.")
    if sub == "выкл":
        if not s["sec_on"]:
            return await ctx.tell("Секретарь и так выключен.")
        return await sec_digest(ctx.bot, ctx.user)
    if sub == "текст":
        if not val:
            return await ctx.tell("Формат: <code>.секретарь текст Я на встрече, отвечу позже</code>\nМожно использовать <code>{имя}</code>. "
                                  "<code>.секретарь текст сброс</code> вернёт стандартный.")
        s["sec_text"] = None if val.lower() == "сброс" else val[:1000]
        await ctx.save()
        return await ctx.tell("✅ Текст секретаря: " + (E(s["sec_text"]) if s["sec_text"] else "стандартный"))
    if sub == "слова":
        if not val:
            return await ctx.tell("Сейчас важные слова: " + E(", ".join(s["sec_words"] or SEC_WORDS)) +
                                  "\nИзменить: <code>.секретарь слова срочно, деньги, встреча</code> · <code>.секретарь слова сброс</code>")
        s["sec_words"] = [] if val.lower() == "сброс" else [w.strip().lower() for w in re.split(r"[,;]", val) if w.strip()][:20]
        await ctx.save()
        return await ctx.tell("✅ Важные слова: " + E(", ".join(s["sec_words"] or SEC_WORDS)))
    state_line = "включён" + (f" до {datetime.fromtimestamp(s['sec_until'], tz=timezone.utc):%d.%m %H:%M} UTC" if s["sec_until"] else "") if sec_active(s) else "выключен"
    await ctx.tell(f"🤖 <b>Секретарь</b>: {state_line}\nПропущено сообщений: {sum(v['n'] for v in s['sec_missed'].values())}\n\n"
                   "<code>.секретарь вкл [3ч]</code> · <code>выкл</code> · <code>текст [...]</code> · <code>слова [а, б]</code>")


@cmd("сгор")
async def c_burn(ctx):
    if not await ctx.gate("Сохранение медиа"):
        return
    v = ctx.args.lower()
    if v not in ("вкл", "выкл"):
        return await ctx.tell("Формат: <code>.сгор вкл</code> / <code>.сгор выкл</code>")
    ctx.s["burn_on"] = v == "вкл"
    await ctx.save()
    await ctx.tell("✅ Сохранение медиа при ответе: " + v)


@cmd("чс")
async def c_bl(ctx):
    if not await ctx.gate("Чёрный список чатов"):
        return
    bl = [int(x) for x in ctx.s["blacklist"]]
    if ctx.args.lower() == "список":
        return await ctx.tell(f"В чёрном списке чатов: {len(bl)}")
    if ctx.chat_id in bl:
        bl.remove(ctx.chat_id)
        msg = "✅ Чат убран из чёрного списка, команды снова работают."
    else:
        bl.append(ctx.chat_id)
        msg = "🚫 Чат в чёрном списке: команды здесь игнорируются. Чтобы вернуть, напиши <code>.чс</code> ещё раз."
    ctx.s["blacklist"] = bl
    await ctx.save()
    await ctx.tell(msg)


@cmd("мут")
async def c_mute(ctx):
    if not await ctx.gate("Мут чата"):
        return
    muted = await db_is_muted(ctx.conn_id, ctx.chat_id)
    await db_set_mute(ctx.conn_id, ctx.chat_id, not muted)
    if muted:
        return await ctx.tell("🔊 Мут снят: сообщения из этого чата снова доходят.")
    if not ctx.conn["can_delete"]:
        return await ctx.tell("⚠️ Включил мут, но у бота нет права «Удалять сообщения» — само удаление работать не будет. "
                              "Включи право в Настройках → Telegram Business → Чат-боты.")
    await ctx.tell("🔇 Чат замучен: новые сообщения от собеседника будут сразу удаляться, ты их не увидишь и не получишь уведомление. "
                   "Чтобы вернуть, напиши <code>.мут</code> ещё раз.")


@cmd("антимут")
async def c_antimute(ctx):
    if not await ctx.gate("Антимут"):
        return
    on = await db_is_antimute(ctx.conn_id, ctx.chat_id)
    await db_set_antimute(ctx.conn_id, ctx.chat_id, not on)
    if on:
        return await ctx.tell("⏹ Антимут выключен для этого чата.")
    await ctx.tell("🛡 Антимут включён для этого чата.\nЕсли после этого одно из твоих сообщений (текст или медиа) пропадёт — "
                   "кто-то его удалил — пришлю его заново в этот же чат. Команды сюда не относятся, только обычные сообщения. "
                   "Максимум 3 повтора на сообщение, чтобы не зациклиться.")


@cmd("удалить")
async def c_delete(ctx):
    try:
        n = int(ctx.args.split()[0]) if ctx.args else 1
    except ValueError:
        return await ctx.tell("Формат: <code>.удалить 5</code>")
    limit = 100 if ctx.premium else 10
    n = max(1, min(n, limit))
    ids = await db_owner_msg_ids(ctx.conn_id, ctx.chat_id, n, ctx.m.message_id)
    if not ids:
        return await ctx.tell("Не нашёл твоих недавних сообщений в этом чате (бот видит только те, что написаны после подключения).")
    try:
        await ctx.bot.delete_business_messages(business_connection_id=ctx.conn_id, message_ids=ids)
    except Exception as e:
        return await ctx.tell(f"⚠️ Не получилось удалить: {E(str(e))[:150]}\nНужно право «Удалять сообщения».")
    await db_drop_msgs(ctx.conn_id, ctx.chat_id, ids)
    await ctx.tell(f"🗑 Удалено сообщений: {len(ids)}" + ("" if ctx.premium else f" (бесплатно до {limit} за раз)"))


@cmd("через")
async def c_later(ctx):
    if not await ctx.gate("Отложенные сообщения"):
        return
    parts = ctx.args.split(None, 1)
    sec = parse_duration(parts[0]) if parts else None
    if not sec or len(parts) < 2:
        return await ctx.tell("Формат: <code>.через 10м текст</code> (с, м, ч, д; до 7 дней)")
    if sec > 7 * 86400 or await db_count_reminders(ctx.user["id"]) >= 20:
        return await ctx.tell("Максимум 7 дней и 20 отложенных задач.")
    await db_add_reminder(ctx.user["id"], ctx.conn_id, ctx.chat_id, parts[1][:1000], int(time.time()) + sec, "send")
    await ctx.tell(f"✅ Отправлю через {parts[0]}.")


@cmd("напомни")
async def c_remind(ctx):
    if not await ctx.gate("Напоминания"):
        return
    parts = ctx.args.split(None, 1)
    ts = next_time_of_day(parts[0], ctx.s["tz"] or "Europe/Kyiv") if parts else None
    if not ts or len(parts) < 2:
        return await ctx.tell("Формат: <code>.напомни 18:00 позвонить</code> (по времени твоего города из <code>.время</code>)")
    if await db_count_reminders(ctx.user["id"]) >= 20:
        return await ctx.tell("Максимум 20 задач.")
    await db_add_reminder(ctx.user["id"], ctx.conn_id, ctx.chat_id, parts[1][:1000], ts, "remind")
    await ctx.tell(f"✅ Напомню в {E(parts[0])}.")


# ───────────────────────── полезное ─────────────────────────
@cmd("рандом")
async def c_random(ctx):
    nums = re.findall(r"-?\d+", ctx.args)
    a, b = (int(nums[0]), int(nums[1])) if len(nums) >= 2 else (1, int(nums[0])) if nums else (1, 100)
    if a > b:
        a, b = b, a
    await ctx.say(f"🎲 Случайное число от {a} до {b}: {random.randint(a, b)}")


@cmd("выбор")
async def c_choice(ctx):
    opts = [x.strip() for x in re.split(r",|;|\sили\s", ctx.args) if x.strip()]
    if len(opts) < 2:
        return await ctx.tell("Формат: <code>.выбор пицца, суши, шаурма</code>")
    await ctx.say(f"🎯 Выбираю: {random.choice(opts)}")


@cmd("калк")
async def c_calc(ctx):
    try:
        res = calc(ctx.args)
    except Exception:
        return await ctx.tell("Не смог посчитать. Пример: <code>.калк (12+8)*3</code>")
    await ctx.say(f"🧮 {ctx.args} = {res}")


@cmd("курс")
async def c_rates(ctx):
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as ses:
            async with ses.get("https://open.er-api.com/v6/latest/USD") as r:
                rates = (await r.json())["rates"]
        eur_rub = rates["RUB"] / rates["EUR"]
        await ctx.say(f"💱 Курс валют\n💵 1 USD = {rates['RUB']:.2f} ₽ · {rates['UAH']:.2f} ₴ · {rates['KZT']:.0f} ₸\n"
                      f"💶 1 EUR = {eur_rub:.2f} ₽ · {rates['UAH'] / rates['EUR']:.2f} ₴\n(1 USD = {rates['EUR']:.3f} EUR)")
    except Exception:
        await ctx.tell("⚠️ Не смог получить курс валют, попробуй позже.")


# ════════════════════ h_admin ════════════════════



admin_router = Router()
log = logging.getLogger("wix")
E = html.escape


class St(StatesGroup):
    wait = State()


PROMPTS = {
    "find": "🔎 Отправь ID или @username пользователя.",
    "promo": "🎟 Создать промокод: <code>КОД дни лимит [дней_действия]</code>\nПример: <code>SUMMER 7 50 30</code> (лимит 0 = без лимита).",
    "disc": "🏷 Скидка: <code>процент часы</code>\nПример: <code>30 48</code> — −30% на 48 часов. <code>0</code> — убрать.",
    "prices": "💲 Новая цена: <code>тариф звёзды</code>\nТарифы: 7, 30, 90, 365, life. Пример: <code>30 180</code>",
    "refund": "↩️ Отправь номер платежа (из списка в «Доход») или ID пользователя — верну последнюю оплату.",
    "admin_add": "👮 Отправь ID нового админа.",
    "admin_del": "👮 Отправь ID админа, которого убрать.",
    "trial": "⏱ Сколько дней пробного периода? Число.",
}


def panel_kb():
    b = InlineKeyboardBuilder()
    b.row(btn("📊 Статистика", "a:stats"), btn("💰 Доход", "a:income"))
    b.row(btn("⭐ Баланс Stars", "a:balance"), btn("👥 Пользователи", "a:find"))
    b.row(btn("🎟 Промокоды", "a:promo"), btn("📣 Рассылка", "a:bc"))
    b.row(btn("🏷 Скидка", "a:disc"), btn("💲 Цены", "a:prices"))
    b.row(btn("↩️ Возврат", "a:refund"), btn("⏱ Пробный период", "a:trial"))
    b.row(btn("👮 Админы", "a:admins"), btn("📜 Лог", "a:log"))
    b.row(btn("🛠 Техработы", "a:maint"), btn("💳 Оплата вкл/выкл", "a:pay"))
    b.row(btn("💾 Бэкап базы", "a:backup"))
    return b.as_markup()


def back():
    return btn("⬅️ В админку", "a:menu")


async def panel_text():
    maint = "🛠 ВКЛ" if await db_kv_get("maintenance") == "1" else "выкл"
    pay = "выкл ⛔" if await db_kv_get("pay_off") == "1" else "вкл ✅"
    return f"<b>🔧 Админ-панель</b>\nТехработы: {maint} · Оплата: {pay}"


def fmt_ts(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%d.%m %H:%M")


def user_card(u):
    prem = "навсегда" if u["premium_until"] >= config.FOREVER else (fmt_until(u["premium_until"]) if u["premium_until"] > time.time() else "нет")
    return (f"👤 <b>{E(u['first_name'] or '—')}</b> @{E(u['username'] or '—')}\nID: <code>{u['id']}</code>\n"
            f"Премиум: {prem}\nПробный: {'использован' if u['trial_used'] else 'нет'}\n"
            f"Бан: {'да 🚫' if u['banned'] else 'нет'}\nВ боте с: {fmt_ts(u['joined_at'])}")


def user_kb(uid, banned):
    b = InlineKeyboardBuilder()
    b.row(btn("+7д", f"u:give:{uid}:7"), btn("+30д", f"u:give:{uid}:30"), btn("+90д", f"u:give:{uid}:90"), btn("♾", f"u:give:{uid}:0"))
    b.row(btn("❌ Забрать премиум", f"u:take:{uid}"))
    b.row(btn("✅ Разбанить" if banned else "🚫 Забанить", f"u:{'unban' if banned else 'ban'}:{uid}"))
    b.row(back())
    return b.as_markup()


async def guard_msg(m: Message):
    if not m.from_user or not await is_admin(m.from_user.id):
        return False
    return True


# ───── команды ─────
@admin_router.message(Command("admin"))
async def cmd_admin(m: Message, state: FSMContext):
    if not await guard_msg(m):
        return
    await state.clear()
    await m.answer(await panel_text(), reply_markup=panel_kb())


@admin_router.message(Command("give"))
async def cmd_give(m: Message, command: CommandObject, bot: Bot):
    if not await guard_msg(m):
        return
    try:
        uid, days = (int(x) for x in command.args.split()[:2])
    except Exception:
        return await m.answer("Формат: <code>/give ID дни</code> (0 = навсегда)")
    if not await db_get_user(uid):
        return await m.answer("Пользователь не найден (он должен запустить бота).")
    until = await db_add_days(uid, days)
    await db_log_admin(m.from_user.id, f"give {uid} {days}")
    await m.answer(f"✅ Выдано {plan_label(days)} → {uid}. Премиум до {fmt_until(until)}")
    await notify(bot, uid, f"🎁 Тебе выдана подписка: {plan_label(days)}. Премиум до {fmt_until(until)}.")


async def do_refund(bot: Bot, admin_id, value):
    if value < 1_000_000:
        p = await db_q1("SELECT * FROM payments WHERE id=?", (value,))
    else:
        p = await db_q1("SELECT * FROM payments WHERE user_id=? AND refunded=0 ORDER BY id DESC LIMIT 1", (value,))
    if not p:
        return "Платёж не найден."
    if p["refunded"]:
        return "Этот платёж уже возвращён."
    try:
        await bot.refund_star_payment(user_id=p["user_id"], telegram_payment_charge_id=p["charge_id"])
    except Exception as e:
        return f"⚠️ Telegram отказал: {E(str(e))[:200]}"
    await db_x("UPDATE payments SET refunded=1 WHERE id=?", (p["id"],))
    await db_set_premium(p["user_id"], 0)
    await db_log_admin(admin_id, f"refund payment {p['id']} user {p['user_id']} {p['stars']}⭐")
    await notify(bot, p["user_id"], f"↩️ Оплата {p['stars']} ⭐ возвращена, подписка отозвана.")
    return f"✅ Возвращено {p['stars']} ⭐ пользователю {p['user_id']}, подписка отозвана."


@admin_router.message(Command("refund"))
async def cmd_refund(m: Message, command: CommandObject, bot: Bot):
    if not await guard_msg(m):
        return
    try:
        val = int(command.args.strip())
    except Exception:
        return await m.answer("Формат: <code>/refund НОМЕР_ПЛАТЕЖА</code> или <code>/refund ID_пользователя</code>")
    await m.answer(await do_refund(bot, m.from_user.id, val))


@admin_router.message(Command("ban", "unban"))
async def cmd_ban(m: Message, command: CommandObject):
    if not await guard_msg(m):
        return
    try:
        uid = int(command.args.strip())
    except Exception:
        return await m.answer(f"Формат: <code>/{command.command} ID</code>")
    ban = command.command == "ban"
    if uid == config.OWNER_ID:
        return await m.answer("Владельца банить нельзя 🙂")
    await db_x("UPDATE users SET banned=? WHERE id=?", (int(ban), uid))
    await db_log_admin(m.from_user.id, f"{command.command} {uid}")
    await m.answer("🚫 Забанен." if ban else "✅ Разбанен.")


@admin_router.message(Command("test"))
async def cmd_test(m: Message, bot: Bot):
    if not await guard_msg(m):
        return
    me = await bot.get_me()
    lines = [f"🤖 @{me.username}",
             f"Business Mode в BotFather: {'✅' if getattr(me, 'can_connect_to_business', False) else '❌ включи Bot Settings → Business Mode'}"]
    conns = await db_q("SELECT * FROM connections WHERE active=1")
    if not conns:
        lines.append("Активных подключений нет. Подключи бота: Настройки → Telegram Business → Чат-боты.")
    for c in conns[:10]:
        miss = [n for n, k in (("ответы", "can_reply"), ("чтение", "can_read"), ("удаление", "can_delete"), ("имя", "can_edit_name")) if not c[k]]
        lines.append(f"• {c['user_id']}: " + ("всё ок ✅" if not miss else "не хватает: " + ", ".join(miss) + " ❌"))
    await m.answer("\n".join(lines))


# ───── панель ─────
async def ask(cb: CallbackQuery, state: FSMContext, act):
    await state.set_state(St.wait)
    await state.update_data(act=act)
    b = InlineKeyboardBuilder()
    b.row(back())
    await cb.message.edit_text(PROMPTS.get(act.split(":")[0], "Отправь текст рассылки одним сообщением.") if not act.startswith("bc") else
                               "📣 Отправь текст рассылки одним сообщением (отмена — /admin).", reply_markup=b.as_markup())


@admin_router.callback_query(F.data.startswith("a:"))
async def admin_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    if not await is_admin(cb.from_user.id):
        return await cb.answer("Нет доступа", show_alert=True)
    act = cb.data[2:]
    if act in ("admins", "admin_add", "admin_del") and cb.from_user.id != config.OWNER_ID:
        return await cb.answer("Только владелец", show_alert=True)
    kb_back = InlineKeyboardBuilder()
    kb_back.row(back())
    kb_back = kb_back.as_markup()
    await cb.answer()
    if act == "menu":
        await state.clear()
        return await cb.message.edit_text(await panel_text(), reply_markup=panel_kb())
    if act == "stats":
        s = await db_stats()
        t = (f"<b>📊 Статистика</b>\nПользователей: {s['total']}\nПодключили Business: {s['connected']}\n"
             f"С подпиской сейчас: {s['premium']}\nБрали пробный: {s['trial']}\nНовых: {s['new_day']} за сутки · {s['new_week']} за неделю\nЗабанено: {s['banned']}")
        return await cb.message.edit_text(t, reply_markup=kb_back)
    if act == "income":
        s = await db_stats()
        last = await db_q("SELECT * FROM payments ORDER BY id DESC LIMIT 10")
        rows = "\n".join(f"#{p['id']} {fmt_ts(p['ts'])} · {p['user_id']} · {p['plan']} · {p['stars']}⭐" + (" ↩️" if p["refunded"] else "") for p in last) or "—"
        t = (f"<b>💰 Доход</b>\nЗа сутки: {s['inc_day']} ⭐\nЗа неделю: {s['inc_week']} ⭐\nВсего: {s['inc_all']} ⭐ ({s['pay_cnt']} покупок)\n\n"
             f"<b>Последние платежи</b>\n{rows}")
        return await cb.message.edit_text(t, reply_markup=kb_back)
    if act == "balance":
        try:
            bal = (await bot.get_my_star_balance()).amount
            line = f"Баланс бота: <b>{bal} ⭐</b>"
        except Exception as e:
            line = f"Не удалось получить баланс автоматически ({E(str(e))[:80]}). Обнови aiogram или смотри в профиле бота."
        t = (f"<b>⭐ Баланс Stars</b>\n{line}\n\nВывести через API нельзя. Вывод делается вручную: "
             "@BotFather → My Bots → твой бот → Bot Settings → Balance → вывод через Fragment. "
             "Деньги становятся доступны спустя несколько недель после получения, условия показаны на экране вывода.")
        return await cb.message.edit_text(t, reply_markup=kb_back)
    if act in ("find", "promo", "disc", "prices", "refund", "trial"):
        if act == "promo":
            ps = await db_q("SELECT * FROM promos ORDER BY rowid DESC LIMIT 10")
            PROMPTS["promo"] = PROMPTS["promo"].split("\n\nАктивные")[0] + "\n\nАктивные:\n" + (
                "\n".join(f"<code>{p['code']}</code> · {p['days']}д · {p['used']}/{p['max_uses'] or '∞'}" for p in ps) or "—")
        if act == "prices":
            pr = await get_prices()
            PROMPTS["prices"] = PROMPTS["prices"].split("\n\nСейчас")[0] + "\n\nСейчас: " + ", ".join(f"{k}={v['base']}⭐" for k, v in pr.items())
        if act == "trial":
            PROMPTS["trial"] = f"⏱ Сейчас пробный период: {await trial_days()} дн. Отправь новое число."
        return await ask(cb, state, act)
    if act == "bc":
        b = InlineKeyboardBuilder()
        b.row(btn("Всем", "a:bc:all"), btn("Подписчикам", "a:bc:sub"), btn("Без подписки", "a:bc:free"))
        b.row(back())
        return await cb.message.edit_text("📣 Кому отправить рассылку?", reply_markup=b.as_markup())
    if act.startswith("bc:"):
        return await ask(cb, state, act)
    if act == "admins":
        rows = await db_q("SELECT user_id FROM admins")
        b = InlineKeyboardBuilder()
        b.row(btn("➕ Добавить", "a:admin_add"), btn("➖ Убрать", "a:admin_del"))
        b.row(back())
        t = "<b>👮 Админы</b>\nВладелец: " + str(config.OWNER_ID) + "\n" + ("\n".join(str(r["user_id"]) for r in rows) or "Других админов нет.")
        return await cb.message.edit_text(t, reply_markup=b.as_markup())
    if act in ("admin_add", "admin_del"):
        return await ask(cb, state, act)
    if act == "log":
        rows = await db_q("SELECT * FROM admin_log ORDER BY id DESC LIMIT 15")
        t = "<b>📜 Лог действий</b>\n" + ("\n".join(f"{fmt_ts(r['ts'])} · {r['admin_id']} · {E(r['action'])}" for r in rows) or "Пусто.")
        return await cb.message.edit_text(t, reply_markup=kb_back)
    if act == "maint":
        new = "0" if await db_kv_get("maintenance") == "1" else "1"
        await db_kv_set("maintenance", new)
        await db_log_admin(cb.from_user.id, f"maintenance {new}")
        if new == "1":
            for uid in await db_user_ids("all"):
                if uid != cb.from_user.id:
                    await notify(bot, uid, "🛠 Начались технические работы. Команды временно не работают, скоро вернёмся.")
                    await asyncio.sleep(0.05)
        return await cb.message.edit_text(await panel_text(), reply_markup=panel_kb())
    if act == "pay":
        new = "0" if await db_kv_get("pay_off") == "1" else "1"
        await db_kv_set("pay_off", new)
        await db_log_admin(cb.from_user.id, f"pay_off {new}")
        return await cb.message.edit_text(await panel_text(), reply_markup=panel_kb())
    if act == "backup":
        await send_backup(bot, cb.from_user.id)


@admin_router.callback_query(F.data.startswith("u:"))
async def user_cb(cb: CallbackQuery, bot: Bot):
    if not await is_admin(cb.from_user.id):
        return await cb.answer("Нет доступа", show_alert=True)
    parts = cb.data.split(":")
    act, uid = parts[1], int(parts[2])
    u = await db_get_user(uid)
    if not u:
        return await cb.answer("Пользователь не найден", show_alert=True)
    if act == "give":
        days = int(parts[3])
        until = await db_add_days(uid, days)
        await notify(bot, uid, f"🎁 Тебе выдана подписка: {plan_label(days)}. Премиум до {fmt_until(until)}.")
    elif act == "take":
        await db_set_premium(uid, 0)
    elif act in ("ban", "unban"):
        if uid == config.OWNER_ID:
            return await cb.answer("Владельца банить нельзя", show_alert=True)
        await db_x("UPDATE users SET banned=? WHERE id=?", (int(act == "ban"), uid))
    await db_log_admin(cb.from_user.id, f"{act} {uid} {parts[3] if len(parts) > 3 else ''}".strip())
    u = await db_get_user(uid)
    await cb.message.edit_text(user_card(u), reply_markup=user_kb(uid, u["banned"]))
    await cb.answer("Готово")


@admin_router.message(St.wait)
async def admin_input(m: Message, state: FSMContext, bot: Bot):
    if not await guard_msg(m):
        return await state.clear()
    txt = (m.text or "").strip()
    data = await state.get_data()
    act = data.get("act", "")
    await state.clear()
    if txt.startswith("/"):
        return await m.answer("Отменено.")
    uid = m.from_user.id
    try:
        if act == "find":
            u = await db_find_user(txt)
            if not u:
                return await m.answer("Не нашёл. Пользователь должен хотя бы раз запустить бота.")
            return await m.answer(user_card(u), reply_markup=user_kb(u["id"], u["banned"]))
        if act == "promo":
            p = txt.split()
            code, days, limit = p[0].upper(), int(p[1]), int(p[2])
            exp = int(time.time()) + int(p[3]) * 86400 if len(p) > 3 else 0
            await db_promo_create(code, days, limit, exp)
            await db_log_admin(uid, f"promo {code} {days}д лимит {limit}")
            return await m.answer(f"✅ Промокод <code>{E(code)}</code>: +{days} дн., лимит {limit or '∞'}", reply_markup=panel_kb())
        if act == "disc":
            p = txt.split()
            pct = int(p[0])
            until = int(time.time()) + int(p[1]) * 3600 if pct and len(p) > 1 else 0
            await db_kv_set("discount", json.dumps({"pct": pct, "until": until}))
            await db_log_admin(uid, f"discount {pct}% {p[1] if len(p) > 1 else ''}ч")
            return await m.answer(f"✅ Скидка −{pct}%" + (f" на {p[1]} ч." if pct else " убрана."), reply_markup=panel_kb())
        if act == "prices":
            plan, stars = txt.split()[:2]
            if plan not in config.PLANS:
                return await m.answer("Тариф: 7, 30, 90, 365 или life.")
            cur = json.loads(await db_kv_get("prices") or "{}")
            cur[plan] = int(stars)
            await db_kv_set("prices", json.dumps(cur))
            await db_log_admin(uid, f"price {plan}={stars}")
            return await m.answer(f"✅ Цена тарифа {plan}: {stars} ⭐", reply_markup=panel_kb())
        if act == "refund":
            return await m.answer(await do_refund(bot, uid, int(txt)))
        if act == "trial":
            await db_kv_set("trial_days", int(txt))
            await db_log_admin(uid, f"trial_days {txt}")
            return await m.answer(f"✅ Пробный период: {int(txt)} дн.", reply_markup=panel_kb())
        if act == "admin_add" and uid == config.OWNER_ID:
            await db_x("INSERT OR IGNORE INTO admins(user_id) VALUES(?)", (int(txt),))
            await db_log_admin(uid, f"admin_add {txt}")
            return await m.answer("✅ Админ добавлен.")
        if act == "admin_del" and uid == config.OWNER_ID:
            await db_x("DELETE FROM admins WHERE user_id=?", (int(txt),))
            await db_log_admin(uid, f"admin_del {txt}")
            return await m.answer("✅ Админ убран.")
        if act.startswith("bc:"):
            ids = await db_user_ids(act[3:])
            await m.answer(f"📣 Рассылаю {len(ids)} получателям…")
            ok = 0
            for i in ids:
                try:
                    await bot.copy_message(i, m.chat.id, m.message_id)
                    ok += 1
                except Exception:
                    pass
                await asyncio.sleep(0.05)
            await db_log_admin(uid, f"broadcast {act[3:]} {ok}/{len(ids)}")
            return await m.answer(f"✅ Доставлено: {ok} из {len(ids)}", reply_markup=panel_kb())
    except (ValueError, IndexError):
        return await m.answer("Не понял формат. Открой /admin и попробуй ещё раз.")


# ════════════════════ main ════════════════════



log = logging.getLogger("wix")


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not config.BOT_TOKEN or not config.OWNER_ID:
        print("❌ Заполни BOT_TOKEN и OWNER_ID (в переменных окружения или в файле .env)")
        return
    await db_init()
    bot = Bot(config.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    me = await bot.get_me()
    state["username"] = me.username
    log.info("Бот @%s запущен. Business Mode: %s", me.username, getattr(me, "can_connect_to_business", "?"))

    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(admin_router)
    dp.include_router(private_router)
    dp.include_router(business_router)

    last_err = {"t": 0}

    @dp.error()
    async def on_error(event: ErrorEvent):
        log.error("Ошибка в обработчике", exc_info=event.exception)
        if time.time() - last_err["t"] > 30:
            last_err["t"] = time.time()
            try:
                await bot.send_message(config.OWNER_ID, "⚠️ Ошибка: <code>" +
                                       html.escape(f"{type(event.exception).__name__}: {event.exception}")[:500] + "</code>")
            except Exception:
                pass
        return True

    tasks = [asyncio.create_task(f(bot)) for f in
             (clock_loop, reminders_loop, expiry_loop, backup_loop, burn_media_loop)]
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        while True:
            try:
                await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
                break
            except Exception:
                log.exception("Polling упал, перезапуск через 5 сек")
                await asyncio.sleep(5)
    finally:
        for t in tasks:
            t.cancel()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
