"""
🚀 Fake Mail Checker Bot — FINAL (Termux 24/7 edition, port 25)
  • 🔍 NORMAL + 📦 BULK email checks (hi2.in / telegmail.com)
  • 🔒 Force-join channels: @Mirtorrez + @Mizzivouhch
  • 🛡️ WHITELIST with EXPIRY
  • 🎁 Referrals, 🏆 Leaderboard, 📊 Status
  • 👑 ADMIN PANEL — fixed to work reliably from the admin chat ID:
      – /panel works inside any admin flow (commands checked first)
      – /panel always clears a stuck state
      – non-admin /panel gets a visible reply
      – /id shows your chat ID for verification
      – admins get a startup notification

Termux:
  pkg update -y && pkg install python -y
  pip install -U "aiogram>=3.4" dnspython python-dotenv
Run:
  cd ~ && python jay.py
"""

import os
import re
import html
import asyncio
import logging
import time

# ============================ VERSION CHECK ============================
import aiogram

try:
    _ver = tuple(int(p) for p in aiogram.__version__.split(".")[:2])
except Exception:
    _ver = (0, 0)
if _ver < (3, 0):
    raise SystemExit(
        f"\n❌ aiogram {aiogram.__version__} installed — this bot needs aiogram 3.x\n"
        "   Fix:  pip install -U \"aiogram>=3.4\"\n")

# ============================ CONFIG ============================
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

BOT_TOKEN = os.getenv("BOT_TOKEN", "PUT_YOUR_TOKEN_HERE")
ADMIN_BOT_TOKEN = os.getenv("ADMIN_BOT_TOKEN", BOT_TOKEN)

# ⚠️ ADMIN IDs — send /id to the bot to see your chat ID.
# If /id shows a different number, CHANGE IT HERE:
ADMIN_IDS = [int(x) for x in os.getenv(
    "ADMIN_IDS", "9266828170").replace(" ", "").split(",") if x.strip()]
# hard fallback so the panel ALWAYS has an owner
if not ADMIN_IDS:
    ADMIN_IDS = [9266828170]

if not BOT_TOKEN or ":" not in BOT_TOKEN:
    raise SystemExit("❌ BOT_TOKEN is missing/invalid! Set it above or in .env")

CHANNEL = "@Mirtorrez"
DEVELOPER = "@Mirtorrez"

FAKE_DOMAINS = ["hi2.in", "telegmail.com"]

RATE_LIMIT_SECONDS = 2
DB_PATH = "bot.db"

FORCE_JOIN = True
REQUIRED_CHANNELS = ["@Mirtorrez", "@Mizzivouhch"]

# 🔒 WHITELIST — when True, ONLY whitelisted users + admins can use the bot
WHITELIST_MODE = True

# =========================== CHECKER CONFIG =====================
KNOWN_MX = {
    "hi2.in": "mail.hi2.in",
    "telegmail.com": "mx.telegmail.com",
}

MX_PORTS = [25]           # Termux / home Wi-Fi — port 25 works ✅
SMTP_TIMEOUT = 8
SMTP_HELO = "mx.checker.in"
MX_CACHE_TTL = 3600
CHECK_CONCURRENCY = 8

TXT_TAKEN = ("blocked by the fakemail user", "blocked by the user",
             "user blocked", "address blocked")
TXT_EXISTS = ("does not exist", "deleted his telegram", "no such user",
              "user unknown", "unknown user", "invalid recipient",
              "recipient not found", "mailbox unavailable", "no mailbox")

SMTP_DEBUG = False

# ========================== DATABASE ============================
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, date, timedelta

_DB_LOCK = threading.Lock()


@contextmanager
def _db():
    with _DB_LOCK:
        conn = sqlite3.connect(DB_PATH, timeout=10, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def init_db():
    with _db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT, first_name TEXT,
                total_checks INTEGER DEFAULT 0,
                available INTEGER DEFAULT 0, taken INTEGER DEFAULT 0,
                referrals INTEGER DEFAULT 0, referred_by INTEGER,
                banned_until TEXT, last_check TEXT, created_at TEXT
            )""")
        db.execute("""
            CREATE TABLE IF NOT EXISTS checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER, email TEXT, status TEXT,
                created_at TEXT, check_date TEXT
            )""")
        db.execute("""CREATE TABLE IF NOT EXISTS daily_points (
                user_id INTEGER, day TEXT, points INTEGER DEFAULT 0,
                PRIMARY KEY (user_id, day))""")
        db.execute("""
            CREATE TABLE IF NOT EXISTS whitelist (
                user_id INTEGER PRIMARY KEY,
                username TEXT, first_name TEXT,
                added_by INTEGER, added_at TEXT,
                expires_at TEXT
            )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_dp_day ON daily_points(day)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_checks_user ON checks(user_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_checks_date ON checks(check_date)")


def get_user(user_id):
    with _db() as db:
        return db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()


def create_user(user_id, username, first_name, referred_by=None):
    with _db() as db:
        try:
            db.execute(
                "INSERT INTO users (user_id, username, first_name, referred_by, created_at) "
                "VALUES (?,?,?,?,?)",
                (user_id, username or "", first_name or "", referred_by,
                 datetime.utcnow().isoformat()))
        except sqlite3.IntegrityError:
            return False
        if referred_by:
            db.execute("UPDATE users SET referrals = referrals + 1 WHERE user_id=?",
                       (referred_by,))
            db.execute(
                "INSERT INTO daily_points (user_id, day, points) VALUES (?, ?, 10) "
                "ON CONFLICT(user_id, day) DO UPDATE SET points = points + 10",
                (referred_by, date.today().isoformat()))
        return True


def bulk_log_checks(user_id, results):
    if not results:
        return
    today = date.today().isoformat()
    now = datetime.utcnow().isoformat()
    with _db() as db:
        db.executemany(
            "INSERT INTO checks (user_id, email, status, created_at, check_date) VALUES (?,?,?,?,?)",
            [(user_id, e, s, now, today) for e, s in results])
        avail = sum(1 for _, s in results if s == "available")
        taken = sum(1 for _, s in results if s == "taken")
        db.execute(
            "UPDATE users SET total_checks=total_checks+?, available=available+?, "
            "taken=taken+?, last_check=? WHERE user_id=?",
            (len(results), avail, taken, now, user_id))
        db.execute(
            "INSERT INTO daily_points (user_id, day, points) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, day) DO UPDATE SET points = points + ?",
            (user_id, today, len(results), len(results)))


def get_leaderboard(period="total"):
    with _db() as db:
        if period == "daily":
            cur = db.execute(
                "SELECT u.user_id, u.username, u.first_name, COALESCE(dp.points,0) AS pts "
                "FROM users u LEFT JOIN daily_points dp ON u.user_id=dp.user_id AND dp.day=? "
                "ORDER BY pts DESC LIMIT 10", (date.today().isoformat(),))
            return cur.fetchall()
        return db.execute(
            "SELECT user_id, username, first_name, (referrals * 10 + total_checks) AS pts "
            "FROM users ORDER BY pts DESC LIMIT 10").fetchall()


def get_all_users():
    with _db() as db:
        return db.execute("SELECT user_id FROM users").fetchall()


def get_stats():
    with _db() as db:
        users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        checks = db.execute("SELECT COUNT(*) FROM checks").fetchone()[0]
        avail = db.execute("SELECT COUNT(*) FROM checks WHERE status='available'").fetchone()[0]
        taken = db.execute("SELECT COUNT(*) FROM checks WHERE status='taken'").fetchone()[0]
        banned = db.execute("SELECT COUNT(*) FROM users WHERE banned_until IS NOT NULL").fetchone()[0]
        return users, checks, avail, taken, banned


def ban_user(user_id, until_iso):
    with _db() as db:
        db.execute("UPDATE users SET banned_until=? WHERE user_id=?", (until_iso, user_id))


def unban_user(user_id):
    with _db() as db:
        db.execute("UPDATE users SET banned_until=NULL WHERE user_id=?", (user_id,))


def is_banned(user_id):
    user = get_user(user_id)
    if not user or not user[8]:
        return False, None
    try:
        until = datetime.fromisoformat(user[8])
        if datetime.utcnow() < until:
            return True, user[8]
        unban_user(user_id)
        return False, None
    except Exception:
        return False, None


def clear_cache():
    cutoff = (date.today() - timedelta(days=30)).isoformat()
    with _db() as db:
        db.execute("DELETE FROM checks WHERE check_date < ?", (cutoff,))
        db.execute("DELETE FROM daily_points WHERE day < ?", (cutoff,))
    conn = sqlite3.connect(DB_PATH, timeout=10)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("VACUUM")
    finally:
        conn.close()
    return True


# ==================== WHITELIST DB FUNCTIONS ====================
def wl_add(user_id, username, first_name, added_by, expires_at):
    with _db() as db:
        try:
            db.execute(
                "INSERT INTO whitelist (user_id, username, first_name, added_by, added_at, expires_at) "
                "VALUES (?,?,?,?,?,?)",
                (user_id, username or "", first_name or "", added_by,
                 datetime.utcnow().isoformat(), expires_at))
            return True
        except sqlite3.IntegrityError:
            return False


def wl_remove(user_id):
    with _db() as db:
        cur = db.execute("DELETE FROM whitelist WHERE user_id=?", (user_id,))
        return cur.rowcount > 0


def wl_is_allowed(user_id):
    with _db() as db:
        row = db.execute("SELECT expires_at FROM whitelist WHERE user_id=?",
                         (user_id,)).fetchone()
        if not row:
            return False
        if row[0] is None:
            return True
        try:
            if datetime.utcnow() < datetime.fromisoformat(row[0]):
                return True
        except Exception:
            return False
        db.execute("DELETE FROM whitelist WHERE user_id=?", (user_id,))
        return False


def wl_count():
    with _db() as db:
        return db.execute("SELECT COUNT(*) FROM whitelist").fetchone()[0]


def wl_list(limit=25):
    with _db() as db:
        return db.execute(
            "SELECT user_id, username, first_name, expires_at FROM whitelist "
            "ORDER BY added_at DESC LIMIT ?", (limit,)).fetchall()


def wl_cleanup_expired():
    removed = 0
    with _db() as db:
        rows = db.execute("SELECT user_id, expires_at FROM whitelist").fetchall()
        for uid, exp in rows:
            if exp is not None:
                try:
                    if datetime.utcnow() > datetime.fromisoformat(exp):
                        db.execute("DELETE FROM whitelist WHERE user_id=?", (uid,))
                        removed += 1
                except Exception:
                    pass
    return removed


def fmt_remaining(expires_at):
    if expires_at is None:
        return "♾️ permanent"
    try:
        delta = datetime.fromisoformat(expires_at) - datetime.utcnow()
        if delta.total_seconds() <= 0:
            return "⛔ expired"
        days = delta.days
        hours, rem = divmod(delta.seconds, 3600)
        minutes = rem // 60
        if days > 0:
            return f"⏳ {days}d {hours}h left"
        if hours > 0:
            return f"⏳ {hours}h {minutes}m left"
        return f"⏳ {minutes}m left"
    except Exception:
        return "??"


# =========================== CHECKER ============================
import smtplib

try:
    import dns.resolver
    try:
        _resolver = dns.resolver.Resolver(configure=True)
    except Exception:
        _resolver = dns.resolver.Resolver(configure=False)
    _resolver.nameservers = ["8.8.8.8", "1.1.1.1", "8.8.4.4"]
    _resolver.timeout = 4
    _resolver.lifetime = 4
    DNS_OK = True
except Exception:
    _resolver = None
    DNS_OK = False

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
_MX_CACHE = {}


def _dbg(*args):
    if SMTP_DEBUG:
        print("[checker]", *args)


def extract_emails(text: str):
    if not text:
        return []
    result, seen = [], set()
    for e in EMAIL_REGEX.findall(text):
        e_lower = e.lower().strip(".")
        if "@" not in e_lower:
            continue
        local, domain = e_lower.rsplit("@", 1)
        if any(domain == d or domain.endswith("." + d) for d in FAKE_DOMAINS):
            if e_lower not in seen and len(local) >= 1:
                seen.add(e_lower)
                result.append(e_lower)
    return result


def _get_mx(domain: str):
    now = time.time()
    cached = _MX_CACHE.get(domain)
    if cached and cached[1] > now:
        return cached[0]

    mx = None
    if DNS_OK:
        try:
            answers = _resolver.resolve(domain, "MX")
            mx = str(sorted(answers, key=lambda r: r.preference)[0].exchange).rstrip(".")
        except Exception as e:
            _dbg("DNS fail", domain, e)
    if not mx and domain in KNOWN_MX:
        mx = KNOWN_MX[domain]

    _MX_CACHE[domain] = (mx, now + (MX_CACHE_TTL if mx else 300))
    return mx


def _classify(code: int, message: str) -> str:
    m = (message or "").lower()
    if any(k in m for k in TXT_TAKEN):
        return "taken"
    if any(k in m for k in TXT_EXISTS):
        return "available"
    if code in (250, 251):
        return "taken"
    if code in (550, 551, 552, 553, 554):
        return "available"
    return "unknown"


def _smtp_check_sync(email: str) -> str:
    domain = email.split("@")[-1]
    mx = _get_mx(domain)
    if not mx:
        return "unknown"

    for port in MX_PORTS:
        smtp = None
        try:
            smtp = smtplib.SMTP(timeout=SMTP_TIMEOUT)
            code_connect, _ = smtp.connect(mx, port)
            if code_connect != 220:
                try:
                    smtp.quit()
                except Exception:
                    pass
                continue

            smtp.ehlo(SMTP_HELO)

            code, msg = smtp.docmd("MAIL FROM:<>")
            _dbg("MAIL FROM <> ->", code, msg)
            if code not in (250, 251):
                try:
                    smtp.quit()
                except Exception:
                    pass
                continue

            code, msg = smtp.docmd(f"RCPT TO:<{email}>")
            _dbg("RCPT", email, "->", code, msg)
            try:
                smtp.quit()
            except Exception:
                pass

            msg_text = msg.decode("utf-8", errors="ignore") if isinstance(msg, bytes) else str(msg)
            return _classify(code, msg_text)

        except (ConnectionRefusedError, OSError):
            try:
                if smtp:
                    smtp.quit()
            except Exception:
                pass
            continue
        except Exception:
            try:
                if smtp:
                    smtp.quit()
            except Exception:
                pass
            return "unknown"
    return "unknown"


async def check_email(email: str) -> str:
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_smtp_check_sync, email),
            timeout=SMTP_TIMEOUT + 6)
    except Exception:
        return "unknown"


async def check_emails_parallel(emails):
    sem = asyncio.Semaphore(CHECK_CONCURRENCY)

    async def run(e):
        async with sem:
            return e, await check_email(e)

    return await asyncio.gather(*[run(e) for e in emails])


# ============================= BOT ==============================
from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    Message, CallbackQuery, ErrorEvent,
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton
)
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
log = logging.getLogger("bot")

bot = Bot(BOT_TOKEN)
admin_bot = Bot(ADMIN_BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
_RATE = {}


class States(StatesGroup):
    normal_wait = State()
    bulk_wait = State()
    contact_wait = State()
    ban_id = State()
    ban_duration = State()
    unban_id = State()
    broadcast_msg = State()
    wl_add_id = State()
    wl_add_dur = State()
    wl_remove = State()


# ---------------------------- DESIGN -----------------------------
LINE = "━━━━━━━━━━━━━━━━━━"

SPINNER = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
BARS = ["▱▱▱▱▱▱▱▱▱▱", "▰▱▱▱▱▱▱▱▱▱", "▰▰▱▱▱▱▱▱▱▱", "▰▰▰▱▱▱▱▱▱▱",
       "▰▰▰▰▱▱▱▱▱▱", "▰▰▰▰▰▱▱▱▱▱", "▰▰▰▰▰▰▱▱▱▱", "▰▰▰▰▰▰▰▱▱▱",
       "▰▰▰▰▰▰▰▰▱▱", "▰▰▰▰▰▰▰▰▰▱", "▰▰▰▰▰▰▰▰▰▰"]

STATUS_EMOJI = {"available": "✅", "taken": "❌", "unknown": "⚠️"}
STATUS_WORD = {"available": "AVAILABLE", "taken": "TAKEN", "unknown": "UNKNOWN"}

BANNERS = {
    "welcome":  "╔═══════════════════╗\n   ✨ W E L C O M E ✨\n╚═══════════════════╝",
    "check":    "╔═══════════════════╗\n   🔍 C H E C K E R 🔍\n╚═══════════════════╝",
    "bulk":     "╔═══════════════════╗\n   📦 B U L K 📦\n╚═══════════════════╝",
    "status":   "╔═══════════════════╗\n  📊 S T A T U S 📊\n╚═══════════════════╝",
    "join":     "╔═══════════════════╗\n   🔒 J O I N 🔒\n╚═══════════════════╝",
}


def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🔍 NORMAL CHECK"), KeyboardButton(text="📦 BULK CHECK")],
            [KeyboardButton(text="📊 STATUS"), KeyboardButton(text="🏆 LEADERBOARD")],
            [KeyboardButton(text="🎁 REFER & EARN"), KeyboardButton(text="❓ HELP")],
            [KeyboardButton(text="📩 CONTACT ADMIN")],
        ],
        resize_keyboard=True,
        input_field_placeholder="✨ Choose an option..."
    )


def leaderboard_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📅 Daily", callback_data="lb_daily"),
         InlineKeyboardButton(text="🌐 Total", callback_data="lb_total")],
        [InlineKeyboardButton(text="❌ Close", callback_data="lb_close")]
    ])


def admin_panel_kb(mode_on=True):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Add User", callback_data="adm_wl_add"),
         InlineKeyboardButton(text="➖ Remove User", callback_data="adm_wl_remove")],
        [InlineKeyboardButton(text="👥 Whitelist", callback_data="adm_wl_list"),
         InlineKeyboardButton(
             text=f"🔒 Mode: {'ON' if mode_on else 'OFF'}",
             callback_data="adm_wl_mode")],
        [InlineKeyboardButton(text="🚫 Ban", callback_data="adm_ban"),
         InlineKeyboardButton(text="✅ Unban", callback_data="adm_unban")],
        [InlineKeyboardButton(text="📢 Broadcast", callback_data="adm_msg"),
         InlineKeyboardButton(text="🧹 Clear Cache", callback_data="adm_clear")],
        [InlineKeyboardButton(text="📊 Stats", callback_data="adm_stats")],
    ])


def esc(s):
    return html.escape(str(s or ""))


async def animate_check(msg: Message, email: str):
    tips = [
        "📡 Connecting to mail server...",
        "🔐 Negotiating handshake...",
        "✉️ Probing mailbox...",
        "🧠 Analyzing response...",
    ]
    try:
        for i in range(len(BARS)):
            frame = (
                f"🔍 <b>CHECKING</b>\n\n"
                f"📧 <code>{esc(email)}</code>\n\n"
                f"{BARS[i]}\n"
                f"{SPINNER[i % len(SPINNER)]} {tips[i // 3] if i // 3 < len(tips) else tips[-1]}"
            )
            try:
                await msg.edit_text(frame, parse_mode="HTML")
            except Exception:
                pass
            await asyncio.sleep(0.45)
    except asyncio.CancelledError:
        pass


async def animate_bulk(msg: Message, total: int):
    try:
        step = max(1, total // 50)
        i = 0
        while True:
            done = min(i * step, total)
            pct = min(int(done / total * 10), len(BARS) - 1)
            frame = (
                f"📦 <b>BULK CHECKING</b>\n\n"
                f"📧 <code>done {done}/{total}</code>\n\n"
                f"{BARS[pct]}\n"
                f"{SPINNER[i % len(SPINNER)]} SMTP probes running..."
            )
            try:
                await msg.edit_text(frame, parse_mode="HTML")
            except Exception:
                pass
            await asyncio.sleep(0.8)
            i += 1
    except asyncio.CancelledError:
        pass


async def pop_result(msg: Message, text: str, kb=None):
    await asyncio.sleep(0.2)
    await msg.answer(text, parse_mode="HTML",
                    reply_markup=kb or main_menu(), disable_web_page_preview=True)


# ----------------------- GUARDS / UTILS -----------------------
async def check_ban(msg: Message):
    if not msg.from_user:
        return False
    banned, until = is_banned(msg.from_user.id)
    if banned:
        if msg.from_user.id in ADMIN_IDS:
            unban_user(msg.from_user.id)
            return False
        try:
            dt = datetime.fromisoformat(until)
            await msg.answer(
                f"🚫 <b>BANNED</b>\n{LINE}\n\n"
                f"⏰ Until: <code>{dt.strftime('%Y-%m-%d %H:%M')} UTC</code>\n"
                f"📩 Contact: {DEVELOPER}", parse_mode="HTML")
        except Exception:
            await msg.answer("🚫 You are banned.")
        return True
    return False


async def check_whitelist(msg: Message):
    """True = allowed to continue."""
    if not WHITELIST_MODE:
        return True
    if msg.from_user.id in ADMIN_IDS:
        return True                       # admins always allowed
    if wl_is_allowed(msg.from_user.id):
        return True
    await msg.answer(
        f"🔒 <b>ACCESS DENIED</b>\n{LINE}\n\n"
        f"🚷 This bot is <b>invite-only</b> right now.\n"
        f"📩 Ask the admin for access: {DEVELOPER}",
        parse_mode="HTML")
    return False


async def check_force_join(user_id) -> bool:
    if not FORCE_JOIN:
        return True
    for ch in REQUIRED_CHANNELS:
        try:
            member = await bot.get_chat_member(ch, user_id)
            if member.status in ("left", "kicked"):
                return False
        except Exception:
            return True
    return True


async def force_join_msg(msg: Message):
    rows = []
    for ch in REQUIRED_CHANNELS:
        name = ch.lstrip("@")
        rows.append([InlineKeyboardButton(text=f"📢 Join @{name}",
                                         url=f"https://t.me/{name}")])
    rows.append([InlineKeyboardButton(text="✅ I Joined", callback_data="joined_check")])
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    channels = "\n".join(f"  📢 {ch}" for ch in REQUIRED_CHANNELS)
    await msg.answer(
        f"{BANNERS['join']}\n{LINE}\n\n"
        f"🔒 <b>JOIN REQUIRED</b>\n\n"
        f"To use this bot you must join:\n\n{channels}\n\n"
        f"👇 Then press <b>I Joined</b>", parse_mode="HTML", reply_markup=kb)


def rate_limited(user_id):
    now = time.time()
    last = _RATE.get(user_id, 0)
    if now - last < RATE_LIMIT_SECONDS:
        return True
    _RATE[user_id] = now
    return False


# ------------------------- ERROR HANDLER -------------------------
@dp.errors()
async def global_errors_handler(event: ErrorEvent):
    log.exception("Unhandled error", exc_info=event.exception)
    try:
        update = event.update
        msg = getattr(update, "message", None) or getattr(update, "edited_message", None)
        if msg:
            await msg.answer("⚠️ Something went wrong. Please try again.")
    except Exception:
        pass
    return True


# =================================================================
#  ⭐ COMMANDS REGISTERED FIRST — so /panel etc. work in ANY state
# =================================================================
@dp.message(CommandStart())
async def start_cmd(msg: Message, state: FSMContext):
    await state.clear()
    is_admin = msg.from_user.id in ADMIN_IDS
    if not is_admin:
        if await check_ban(msg):
            return
        if not await check_whitelist(msg):
            return

    uid = msg.from_user.id
    if is_admin or await check_force_join(uid):
        pass
    else:
        await force_join_msg(msg)
        return

    args = (msg.text or "").split(maxsplit=1)
    referred_by = None
    if len(args) > 1 and args[1].startswith("ref_"):
        try:
            ref_id = int(args[1].replace("ref_", ""))
            if ref_id != uid:
                referred_by = ref_id
        except ValueError:
            pass

    user = get_user(uid)
    if not user:
        created = create_user(uid, msg.from_user.username or "",
                              msg.from_user.first_name or "", referred_by)
        if created and referred_by:
            try:
                await bot.send_message(
                    referred_by,
                    f"🎉 <b>NEW REFERRAL!</b>\n{LINE}\n"
                    f"👤 {esc(msg.from_user.first_name)} joined via your link!",
                    parse_mode="HTML")
            except Exception:
                pass

    await msg.answer(
        f"{BANNERS['welcome']}\n{LINE}\n\n"
        f"👋 Hey <b>{esc(msg.from_user.first_name)}</b>!\n\n"
        f"🚀 <b>Fake Mail Checker</b> — instant email availability\n"
        f"🌐 Supported: <code>hi2.in</code> · <code>telegmail.com</code>\n\n"
        f"✅ Check if an address is FREE or TAKEN\n"
        f"📦 Bulk check up to 10 emails at once\n"
        f"🎁 Invite friends &amp; climb the leaderboard\n\n"
        + (f"👑 <b>You are an ADMIN</b> — use /panel\n{LINE}\n" if is_admin else "")
        + f"{LINE}\n"
        f"👇 <i>Choose from the menu below</i>",
        parse_mode="HTML", reply_markup=main_menu())


@dp.message(Command("id"))
async def id_cmd(msg: Message):
    """Shows chat ID — use this to verify your admin chat ID."""
    you = "👑 YES — you are an ADMIN" if msg.from_user.id in ADMIN_IDS \
        else "⛔ no (you are NOT an admin)"
    await msg.answer(
        f"🆔 <b>YOUR CHAT ID</b>\n{LINE}\n"
        f"🆔 <code>{msg.from_user.id}</code>\n"
        f"👑 Admin: {you}\n{LINE}\n"
        f"⚙️ Admin IDs configured: <code>{ADMIN_IDS}</code>",
        parse_mode="HTML")


@dp.message(Command("cancel"))
async def cancel_cmd(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer("❌ <b>Cancelled.</b>", parse_mode="HTML", reply_markup=main_menu())


@dp.message(Command("panel"))
async def panel_cmd(msg: Message, state: FSMContext):
    # ⭐ ALWAYS clear any stuck state first, then show the panel
    await state.clear()

    if msg.from_user.id not in ADMIN_IDS:
        # visible reply instead of silence, so ID problems are obvious
        await msg.answer(
            f"⛔ <b>ACCESS DENIED</b>\n{LINE}\n"
            f"👑 Admins only.\n"
            f"🆔 Your chat ID: <code>{msg.from_user.id}</code>\n"
            f"⚙️ Configured admins: <code>{ADMIN_IDS}</code>\n"
            f"(send /id to check)",
            parse_mode="HTML")
        log.info(f"Non-admin {msg.from_user.id} tried /panel")
        return

    removed = wl_cleanup_expired()
    users, checks, avail, taken, banned = get_stats()
    wl = wl_count()
    mode = "🔒 ON — invite only" if WHITELIST_MODE else "🌐 OFF — public"
    extra = f"\n🧹 Auto-removed <b>{removed}</b> expired whitelist entry(ies)" if removed else ""
    await msg.answer(
        f"👑 <b>ADMIN PANEL</b>\n{LINE}\n"
        f"👤 Admin: {esc(msg.from_user.first_name)} (<code>{msg.from_user.id}</code>)\n{LINE}\n"
        f"👥 Users: <b>{users}</b>\n"
        f"🛡️ Whitelist: <b>{wl}</b> user(s) · {mode}\n"
        f"📨 Checks: <b>{checks}</b>\n"
        f"✅ Available: <b>{avail}</b>\n"
        f"❌ Taken: <b>{taken}</b>\n"
        f"🚫 Banned: <b>{banned}</b>{extra}\n{LINE}\n"
        f"👇 Choose an action:", parse_mode="HTML",
        reply_markup=admin_panel_kb(WHITELIST_MODE))


# --------------------------- CALLBACKS ---------------------------
@dp.callback_query(F.data == "joined_check")
async def joined_check_cb(cb: CallbackQuery):
    ok = await check_force_join(cb.from_user.id)
    if ok:
        try:
            await cb.message.delete()
        except Exception:
            pass
        await cb.message.answer("🎉 <b>Verified!</b> Use /start to continue.",
                                 parse_mode="HTML", reply_markup=main_menu())
        await cb.answer("✅ Verified")
    else:
        await cb.answer("❌ Join ALL the channels first!", show_alert=True)


# --------------------------- NORMAL CHECK ---------------------------
@dp.message(F.text == "🔍 NORMAL CHECK")
async def normal_prompt(msg: Message, state: FSMContext):
    if await check_ban(msg):
        return
    if not await check_whitelist(msg):
        return
    if not await check_force_join(msg.from_user.id):
        await force_join_msg(msg)
        return
    await state.set_state(States.normal_wait)
    await msg.answer(
        f"{BANNERS['check']}\n{LINE}\n\n"
        f"📩 Send one email (<code>hi2.in</code> / <code>telegmail.com</code>)\n"
        f"↪️ You can also forward a message containing an email\n\n"
        f"<i>❔ /cancel — exit</i>", parse_mode="HTML")


@dp.message(States.normal_wait)
async def normal_run(msg: Message, state: FSMContext):
    if await check_ban(msg):
        await state.clear()
        return
    if rate_limited(msg.from_user.id):
        await msg.answer("⏳ <i>A bit fast... wait 2s</i>", parse_mode="HTML")
        return
    emails = extract_emails(msg.text or "")
    if not emails:
        await msg.answer("⚠️ No valid email found. Please send an email.", parse_mode="HTML")
        return
    if len(emails) > 1:
        await msg.answer("⚠️ Normal mode = <b>1 email</b> only. Use <b>📦 BULK CHECK</b>.",
                        parse_mode="HTML")
        return

    email = emails[0]
    wait = await msg.answer("🔎 ...", parse_mode="HTML")

    anim = asyncio.create_task(animate_check(wait, email))
    status = await check_email(email)
    anim.cancel()
    bulk_log_checks(msg.from_user.id, [(email, status)])

    icon = STATUS_EMOJI[status]
    word = STATUS_WORD[status]
    if status == "available":
        body = "💚 This address is <b>FREE</b> — claim it!"
    elif status == "unknown":
        body = "🟡 Server busy — try again in a moment."
    else:
        body = "❤️ This address is <b>already registered</b>."

    result = (
        f"{icon} <b>{word}</b>\n{LINE}\n\n"
        f"📧 <code>{esc(email)}</code>\n\n"
        f"{body}\n{LINE}\n"
        f"🔎 Result: <b>{icon} {word}</b>"
    )
    try:
        await wait.delete()
    except Exception:
        pass
    await state.clear()
    await pop_result(msg, result)


# ---------------------------- BULK CHECK ----------------------------
@dp.message(F.text == "📦 BULK CHECK")
async def bulk_prompt(msg: Message, state: FSMContext):
    if await check_ban(msg):
        return
    if not await check_whitelist(msg):
        return
    if not await check_force_join(msg.from_user.id):
        await force_join_msg(msg)
        return
    await state.set_state(States.bulk_wait)
    await msg.answer(
        f"{BANNERS['bulk']}\n{LINE}\n\n"
        f"📩 Send emails (2–10), separated by newlines/spaces\n\n"
        f"<b>Example:</b>\n<code>a@hi2.in\nb@telegmail.com</code>\n\n"
        f"<i>❔ /cancel — exit</i>", parse_mode="HTML")


@dp.message(States.bulk_wait)
async def bulk_run(msg: Message, state: FSMContext):
    if await check_ban(msg):
        await state.clear()
        return
    if rate_limited(msg.from_user.id):
        await msg.answer("⏳ <i>A bit fast... wait 2s</i>", parse_mode="HTML")
        return
    emails = extract_emails(msg.text or "")
    if not emails:
        await msg.answer("⚠️ No valid email found.", parse_mode="HTML")
        return
    if len(emails) > 10:
        emails = emails[:10]
        await msg.answer("⚠️ Max <b>10</b> — checking the first 10.", parse_mode="HTML")

    progress = await msg.answer("📦 ...", parse_mode="HTML")
    anim = asyncio.create_task(animate_bulk(progress, len(emails)))
    results = await check_emails_parallel(emails)
    anim.cancel()
    bulk_log_checks(msg.from_user.id, results)

    lines = []
    avail = taken = unknown = 0
    for e, s in results:
        if s == "available": avail += 1
        elif s == "unknown": unknown += 1
        else: taken += 1
        lines.append(f"{STATUS_EMOJI[s]} <code>{esc(e)}</code> — <b>{STATUS_WORD[s]}</b>")

    pct_a = avail / len(results) * 100
    result = (
        f"📦 <b>BULK RESULT</b>\n{LINE}\n\n" + "\n".join(lines) +
        f"\n\n{LINE}\n"
        f"✅ Available: <b>{avail}</b>  ·  ❌ Taken: <b>{taken}</b>  ·  ⚠️ Unknown: <b>{unknown}</b>\n"
        f"📊 Checked: <b>{len(emails)}</b> · Free rate: <b>{pct_a:.0f}%</b>"
    )
    await state.clear()
    try:
        await progress.delete()
    except Exception:
        pass
    await pop_result(msg, result)


# ----------------------------- STATUS -----------------------------
@dp.message(F.text == "📊 STATUS")
async def status_cmd(msg: Message, state: FSMContext):
    await state.clear()
    if await check_ban(msg):
        return
    if not await check_whitelist(msg):
        return
    user = get_user(msg.from_user.id)
    if not user:
        await msg.answer("Please use /start first.")
        return

    _, username, first_name, total, avail, taken, refs, *_ = user

    if total >= 500: rank = "👑 Legend"
    elif total >= 200: rank = "🥇 Master"
    elif total >= 50: rank = "🥈 Pro"
    elif total >= 10: rank = "⭐ Active"
    else: rank = "🥉 Rookie"

    await msg.answer(
        f"{BANNERS['status']}\n{LINE}\n\n"
        f"👤 {esc(first_name)}\n"
        f"🆔 <code>{msg.from_user.id}</code>\n"
        f"🏅 Rank: <b>{rank}</b>\n\n{LINE}\n"
        f"📨 Total checks: <b>{total}</b>\n"
        f"✅ Available found: <b>{avail}</b>\n"
        f"❌ Taken found: <b>{taken}</b>\n"
        f"👥 Referrals: <b>{refs}</b>", parse_mode="HTML")


# --------------------------- LEADERBOARD ---------------------------
@dp.message(F.text == "🏆 LEADERBOARD")
async def lb_cmd(msg: Message, state: FSMContext):
    await state.clear()
    if await check_ban(msg):
        return
    if not await check_whitelist(msg):
        return
    await msg.answer(
        f"🏆 <b>LEADERBOARD</b>\n{LINE}\n\nChoose a view:",
        parse_mode="HTML", reply_markup=leaderboard_kb())


@dp.callback_query(F.data.startswith("lb_"))
async def lb_show(cb: CallbackQuery):
    period = cb.data.replace("lb_", "")
    if period == "close":
        try:
            await cb.message.delete()
        except Exception:
            pass
        await cb.answer()
        return

    rows = get_leaderboard(period)
    if period == "daily":
        header = "📅 <b>DAILY LEADERBOARD</b>"
    else:
        header = "🌐 <b>ALL-TIME LEADERBOARD</b>"

    if not rows:
        await cb.message.edit_text(f"{header}\n{LINE}\n\n<i>No data yet...</i>", parse_mode="HTML")
        await cb.answer()
        return

    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
    lines = [header, LINE, ""]
    for i, (uid, uname, fname, pts) in enumerate(rows):
        name = f"@{uname}" if uname else (fname or f"user_{uid}")
        lines.append(f"{medals[i]} {esc(name)} — <b>{pts}</b> pts")

    lines += ["", "💡 10 pts/referral · 1 pt/check"]
    await cb.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=leaderboard_kb())
    await cb.answer()


# ---------------------------- REFER ----------------------------
@dp.message(F.text == "🎁 REFER & EARN")
async def refer_cmd(msg: Message, state: FSMContext):
    await state.clear()
    if await check_ban(msg):
        return
    if not await check_whitelist(msg):
        return
    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=ref_{msg.from_user.id}"
    user = get_user(msg.from_user.id)
    refs = user[6] if user else 0

    await msg.answer(
        f"🎁 <b>REFER &amp; EARN</b>\n{LINE}\n\n"
        f"🔗 Share your special link:\n"
        f"🔗 <code>{esc(link)}</code>\n\n"
        f"👥 Referrals: <b>{refs}</b>\n{LINE}\n"
        f"🏆 Invite friends and climb the leaderboard!", parse_mode="HTML")


# ----------------------------- HELP -----------------------------
@dp.message(F.text == "❓ HELP")
async def help_cmd(msg: Message, state: FSMContext):
    await state.clear()
    if await check_ban(msg):
        return
    if not await check_whitelist(msg):
        return
    channels = "\n".join(f"  📢 {ch}" for ch in REQUIRED_CHANNELS)
    await msg.answer(
        f"❓ <b>HELP CENTER</b>\n{LINE}\n\n"
        f"🔍 <b>NORMAL CHECK</b> — single email\n"
        f"📦 <b>BULK CHECK</b> — 2 to 10 emails\n"
        f"📊 <b>STATUS</b> — your stats &amp; rank\n"
        f"🏆 <b>LEADERBOARD</b> — daily &amp; all-time top\n"
        f"🎁 <b>REFER</b> — invite friends\n"
        f"📩 <b>CONTACT</b> — message admin\n\n{LINE}\n"
        f"⚠️ <b>UNKNOWN</b> = server busy, retry later\n\n"
        f"🔒 <b>Required channels:</b>\n{channels}\n\n"
        f"👨‍💻 {DEVELOPER}", parse_mode="HTML")


# ------------------------- CONTACT ADMIN -------------------------
@dp.message(F.text == "📩 CONTACT ADMIN")
async def contact_prompt(msg: Message, state: FSMContext):
    if await check_ban(msg):
        return
    if not await check_whitelist(msg):
        return
    await state.set_state(States.contact_wait)
    await msg.answer("📩 Write your message:\n\n<i>❔ /cancel — exit</i>", parse_mode="HTML")


@dp.message(States.contact_wait)
async def contact_send(msg: Message, state: FSMContext):
    uid = msg.from_user.id
    uname = msg.from_user.username or "no_username"
    name = msg.from_user.first_name or "User"

    forward_text = (
        f"📩 <b>CONTACT MESSAGE</b>\n{LINE}\n"
        f"👤 {esc(name)} (@{esc(uname)})\n"
        f"🆔 <code>{uid}</code>\n{LINE}\n"
        f"💬 {esc(msg.text)}"
    )
    sent = 0
    for admin_id in ADMIN_IDS:
        try:
            await admin_bot.send_message(admin_id, forward_text, parse_mode="HTML")
            sent += 1
        except Exception:
            pass

    await state.clear()
    if sent:
        await msg.answer("✅ <b>Sent!</b> Your message was delivered to the admin.",
                         parse_mode="HTML", reply_markup=main_menu())
    else:
        await msg.answer("⚠️ Failed — the admin bot needs /start first.",
                         reply_markup=main_menu())


# ================= ADMIN PANEL CALLBACKS =================
@dp.callback_query(F.data == "adm_stats")
async def adm_stats_cb(cb: CallbackQuery):
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer("Admin only", show_alert=True)
        return
    users, checks, avail, taken, banned = get_stats()
    await cb.message.edit_text(
        f"📊 <b>ADMIN STATS</b>\n{LINE}\n"
        f"👥 <b>{users}</b> · 📨 <b>{checks}</b>\n"
        f"✅ <b>{avail}</b> · ❌ <b>{taken}</b> · 🚫 <b>{banned}</b>",
        parse_mode="HTML", reply_markup=admin_panel_kb(WHITELIST_MODE))
    await cb.answer()


# ================= WHITELIST — ADD (2 steps: id → duration) =================
@dp.callback_query(F.data == "adm_wl_add")
async def wl_add_cb(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer("Admin only", show_alert=True)
        return
    await state.set_state(States.wl_add_id)
    await cb.message.answer(
        f"➕ <b>ADD USER</b>\n{LINE}\n\n"
        f"Send the <b>user ID</b> (e.g. <code>123456789</code>)\n"
        f"↪️ or simply <b>forward</b> a message from that user\n\n"
        f"<i>❔ /cancel — exit · /panel — back to panel</i>", parse_mode="HTML")
    await cb.answer()


@dp.message(States.wl_add_id)
async def wl_add_id_run(msg: Message, state: FSMContext):
    if msg.from_user.id not in ADMIN_IDS:
        return
    uid = None
    name = ""

    if msg.forward_from:
        uid = msg.forward_from.id
        name = msg.forward_from.first_name or ""
    elif getattr(msg, "forward_origin", None):
        try:
            fo = msg.forward_origin
            if getattr(fo, "type", "") == "user":
                uid = fo.user.id
                name = fo.user.first_name or ""
        except Exception:
            pass

    if uid is None:
        text = (msg.text or "").strip()
        if text.startswith("@"):
            try:
                chat = await bot.get_chat(text)
                uid = chat.id
                name = chat.first_name or chat.title or ""
            except Exception:
                await msg.answer("❌ Couldn't find that @username. Send the numeric ID instead.")
                return
        else:
            try:
                uid = int(text)
            except ValueError:
                await msg.answer("❌ Not a valid ID. Send a number or forward a message. "
                                 "(or /cancel)")
                return

    await state.update_data(wl_target=uid, wl_name=name)
    await state.set_state(States.wl_add_dur)
    await msg.answer(
        f"⏳ <b>ACCESS DURATION</b>\n{LINE}\n\n"
        f"👤 <code>{uid}</code> ({esc(name) or '<i>no name</i>'})\n\n"
        f"How long should this user have access?\n\n"
        f"⏱️ Send duration in <b>minutes</b>:\n"
        f"    <code>60</code> = 1 hour\n"
        f"    <code>1440</code> = 1 day\n"
        f"    <code>10080</code> = 7 days\n"
        f"    <code>43200</code> = 30 days\n\n"
        f"♾️ Or send <code>perm</code> for permanent access\n\n"
        f"<i>❔ /cancel — exit · /panel — back to panel</i>", parse_mode="HTML")


@dp.message(States.wl_add_dur)
async def wl_add_dur_run(msg: Message, state: FSMContext):
    if msg.from_user.id not in ADMIN_IDS:
        return
    data = await state.get_data()
    uid = data.get("wl_target")
    name = data.get("wl_name", "")
    if uid is None:
        await state.clear()
        await msg.answer("⚠️ Session lost. Open /panel again.")
        return

    text = (msg.text or "").strip().lower()
    expires_at = None

    if text in ("perm", "permanent", "0", "forever", "∞"):
        expires_at = None
    else:
        try:
            minutes = int(text)
            if minutes < 0:
                raise ValueError
            expires_at = (datetime.utcnow() + timedelta(minutes=minutes)
                          ).isoformat() if minutes > 0 else None
        except ValueError:
            await msg.answer("❌ Invalid. Send minutes (e.g. <code>1440</code>) or <code>perm</code>.",
                             parse_mode="HTML")
            return

    ok = wl_add(uid, "", name, msg.from_user.id, expires_at)
    await state.clear()
    if ok:
        await msg.answer(
            f"✅ <b>USER APPROVED</b>\n{LINE}\n"
            f"👤 {esc(name) or '<i>no name</i>'}\n"
            f"🆔 <code>{uid}</code>\n"
            f"⏳ Access: <b>{'permanent ♾️' if expires_at is None else fmt_remaining(expires_at)}</b>\n"
            f"👥 Whitelist size: <b>{wl_count()}</b>", parse_mode="HTML")
        try:
            await bot.send_message(
                uid,
                f"🎉 <b>ACCESS GRANTED!</b>\n{LINE}\n\n"
                f"🔓 You can now use the bot!\n"
                + ("" if expires_at is None else
                   f"⏳ Your access expires: {fmt_remaining(expires_at)}\n") +
                f"👉 Use /start to begin", parse_mode="HTML")
        except Exception:
            pass
    else:
        await msg.answer(f"⚠️ User <code>{uid}</code> is already whitelisted.")


# ================= WHITELIST — REMOVE =================
@dp.callback_query(F.data == "adm_wl_remove")
async def wl_remove_cb(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer("Admin only", show_alert=True)
        return
    await state.set_state(States.wl_remove)
    await cb.message.answer(
        f"➖ <b>REMOVE USER</b>\n{LINE}\n\n"
        f"Send the <b>user ID</b> to remove:\n\n"
        f"<i>❔ /cancel — exit · /panel — back to panel</i>",
        parse_mode="HTML")
    await cb.answer()


@dp.message(States.wl_remove)
async def wl_remove_run(msg: Message, state: FSMContext):
    if msg.from_user.id not in ADMIN_IDS:
        return
    try:
        uid = int((msg.text or "").strip())
    except ValueError:
        await msg.answer("❌ Not a valid ID. (or /cancel)")
        return
    ok = wl_remove(uid)
    await state.clear()
    if ok:
        try:
            await bot.send_message(uid, "🔒 Your access to the bot has been removed.")
        except Exception:
            pass
        await msg.answer(f"✅ User <code>{uid}</code> removed from whitelist.\n"
                         f"👥 Whitelist size: <b>{wl_count()}</b>")
    else:
        await msg.answer(f"⚠️ User <code>{uid}</code> was not in the whitelist.")


# ================= WHITELIST — LIST =================
@dp.callback_query(F.data == "adm_wl_list")
async def wl_list_cb(cb: CallbackQuery):
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer("Admin only", show_alert=True)
        return
    removed = wl_cleanup_expired()
    rows = wl_list(25)
    mode = "🔒 ON" if WHITELIST_MODE else "🌐 OFF"
    if not rows:
        text = (f"👥 <b>WHITELIST</b> ({wl_count()} users · mode {mode})\n{LINE}\n\n"
                f"📭 Empty — nobody approved yet.\n"
                f"➕ Use <b>Add User</b> to approve members.")
    else:
        lines = [f"👥 <b>WHITELIST</b> ({wl_count()} users · mode {mode})\n{LINE}", ""]
        for i, (uid, uname, fname, exp) in enumerate(rows, 1):
            nm = f"@{uname}" if uname else (fname or "—")
            lines.append(f"{i}. {esc(nm)} — <code>{uid}</code>\n"
                         f"     {fmt_remaining(exp)}")
        if removed:
            lines.append(f"\n🧹 {removed} expired entry(ies) auto-removed")
        text = "\n".join(lines)
    try:
        await cb.message.edit_text(text, parse_mode="HTML",
                                   reply_markup=admin_panel_kb(WHITELIST_MODE))
    except Exception:
        await cb.message.answer(text, parse_mode="HTML",
                                reply_markup=admin_panel_kb(WHITELIST_MODE))
    await cb.answer()


# ================= WHITELIST — TOGGLE MODE =================
@dp.callback_query(F.data == "adm_wl_mode")
async def wl_mode_cb(cb: CallbackQuery):
    global WHITELIST_MODE
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer("Admin only", show_alert=True)
        return
    WHITELIST_MODE = not WHITELIST_MODE
    state_txt = ("🔒 <b>ON</b> — only whitelisted users + admins can use the bot"
                 if WHITELIST_MODE else
                 "🌐 <b>OFF</b> — everyone can use the bot")
    try:
        await cb.message.edit_reply_markup(reply_markup=admin_panel_kb(WHITELIST_MODE))
    except Exception:
        pass
    await cb.answer(f"Whitelist mode: {'ON' if WHITELIST_MODE else 'OFF'}", show_alert=True)
    log.info(f"Whitelist mode toggled to {WHITELIST_MODE} by {cb.from_user.id}")
    await cb.message.answer(f"⚙️ <b>Whitelist mode</b>\n{LINE}\n{state_txt}",
                            parse_mode="HTML")


# ================= BAN / UNBAN =================
@dp.callback_query(F.data == "adm_ban")
async def adm_ban_cb(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer("Admin only", show_alert=True)
        return
    await state.set_state(States.ban_id)
    await cb.message.answer("🚫 <b>BAN</b> — Send the user ID:\n\n<i>/cancel — exit</i>",
                            parse_mode="HTML")
    await cb.answer()


@dp.message(States.ban_id)
async def ban_id_handler(msg: Message, state: FSMContext):
    if msg.from_user.id not in ADMIN_IDS:
        return
    try:
        target = int(msg.text.strip())
    except ValueError:
        await msg.answer("❌ Invalid ID. (or /cancel)")
        return
    await state.update_data(target=target)
    await state.set_state(States.ban_duration)
    await msg.answer(
        "⏱️ Duration (minutes):\n\n<code>60</code> = 1h\n<code>1440</code> = 1d\n<code>10080</code> = 7d",
        parse_mode="HTML")


@dp.message(States.ban_duration)
async def ban_dur_handler(msg: Message, state: FSMContext):
    if msg.from_user.id not in ADMIN_IDS:
        return
    try:
        minutes = int(msg.text.strip())
        if minutes <= 0:
            raise ValueError
    except ValueError:
        await msg.answer("❌ Invalid duration. (or /cancel)")
        return
    data = await state.get_data()
    target = data.get("target")
    until = (datetime.utcnow() + timedelta(minutes=minutes)).isoformat()
    ban_user(target, until)
    await state.clear()
    await msg.answer(f"🚫 Banned <code>{target}</code> · {minutes} min · until <code>{until[:19]}</code>",
                     parse_mode="HTML")
    try:
        await bot.send_message(target,
                                f"🚫 <b>Banned!</b> Duration: {minutes} min\n📩 {DEVELOPER}",
                                parse_mode="HTML")
    except Exception:
        pass


@dp.callback_query(F.data == "adm_unban")
async def adm_unban_cb(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer("Admin only", show_alert=True)
        return
    await state.set_state(States.unban_id)
    await cb.message.answer("✅ <b>UNBAN</b> — Send the user ID:\n\n<i>/cancel — exit</i>",
                            parse_mode="HTML")
    await cb.answer()


@dp.message(States.unban_id)
async def unban_handler(msg: Message, state: FSMContext):
    if msg.from_user.id not in ADMIN_IDS:
        return
    try:
        target = int(msg.text.strip())
    except ValueError:
        await msg.answer("❌ Invalid ID. (or /cancel)")
        return
    unban_user(target)
    await state.clear()
    await msg.answer(f"✅ User <code>{target}</code> unbanned.")
    try:
        await bot.send_message(target, "✅ You have been unbanned! Use /start")
    except Exception:
        pass


# ================= BROADCAST / CLEAR =================
@dp.callback_query(F.data == "adm_msg")
async def adm_msg_cb(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer("Admin only", show_alert=True)
        return
    await state.set_state(States.broadcast_msg)
    await cb.message.answer("📢 <b>BROADCAST</b> — Write the message:\n\n<i>/cancel — exit</i>",
                            parse_mode="HTML")
    await cb.answer()


@dp.message(States.broadcast_msg)
async def broadcast_handler(msg: Message, state: FSMContext):
    if msg.from_user.id not in ADMIN_IDS:
        return
    text = msg.text or msg.caption or ""
    if not text:
        await msg.answer("❌ Empty message.")
        return
    await state.clear()
    users = get_all_users()
    prog = await msg.answer(f"📢 Sending to {len(users)} users...")
    sent = failed = 0
    for i, (uid,) in enumerate(users):
        try:
            await bot.send_message(uid, text)
            sent += 1
        except Exception:
            failed += 1
        if i % 25 == 0 and i > 0:
            try:
                await prog.edit_text(f"📢 <b>{i}</b>/{len(users)} sent...")
            except Exception:
                pass
            await asyncio.sleep(1)
    try:
        await prog.delete()
    except Exception:
        pass
    await msg.answer(f"✅ Sent: <b>{sent}</b>\n❌ Failed: <b>{failed}</b>", parse_mode="HTML")


@dp.callback_query(F.data == "adm_clear")
async def adm_clear_cb(cb: CallbackQuery):
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer("Admin only", show_alert=True)
        return
    await cb.answer("🧹 Cleaning...")
    await asyncio.to_thread(clear_cache)
    await cb.message.answer("🧹 <b>Cache cleared + DB vacuumed</b> ✅", parse_mode="HTML")


# --------------------------- FALLBACK ---------------------------
@dp.message()
async def fallback(msg: Message):
    if not msg.text:
        return
    if await check_ban(msg):
        return
    if not await check_whitelist(msg):
        return
    emails = extract_emails(msg.text)
    if emails:
        await msg.answer(
            f"💡 <b>{len(emails)} email(s) detected!</b>\n"
            f"Use <b>🔍 NORMAL CHECK</b> or <b>📦 BULK CHECK</b>.",
            parse_mode="HTML", reply_markup=main_menu())
    else:
        await msg.answer("👇 Use the menu below", reply_markup=main_menu())


async def main():
    await asyncio.to_thread(init_db)
    removed = await asyncio.to_thread(wl_cleanup_expired)
    if removed:
        log.info(f"🧹 Removed {removed} expired whitelist entries at startup")

    await bot.delete_webhook(drop_pending_updates=True)
    me = await bot.get_me()
    log.info(f"🚀 Bot started as @{me.username}")
    log.info(f"   Admins: {ADMIN_IDS}")
    log.info(f"   Required channels: {REQUIRED_CHANNELS}")
    log.info(f"   Whitelist mode: {'ON' if WHITELIST_MODE else 'OFF'} "
             f"({wl_count()} approved users)")
    log.info(f"   Checkers: null-sender SMTP + text detection | port(s): {MX_PORTS}")

    # ⭐ notify admins that the bot is online (proves admin delivery works)
    for admin_id in ADMIN_IDS:
        try:
            await admin_bot.send_message(
                admin_id,
                f"🚀 <b>BOT ONLINE</b>\n{LINE}\n"
                f"🤖 @{me.username} is running 24/7 on this device.\n"
                f"👑 You are an admin — send /panel any time.",
                parse_mode="HTML")
        except Exception as e:
            log.warning(f"Could not notify admin {admin_id}: {e} "
                        f"(admin must send /start to the bot first)")

    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()
        await admin_bot.session.close()
        log.info("Bot stopped.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        print("Bot stopped.")
