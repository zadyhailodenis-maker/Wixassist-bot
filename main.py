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

