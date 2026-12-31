#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PRABHANJAN EXPLOITS HOST BOT - Single File Edition
Telegram Bot + Web Dashboard + File Hosting + Admin Audit
Render-ready. Auto-installs missing packages on first run.
"""

import os
import sys
import subprocess
import importlib.util

# ─── AUTO-INSTALL REQUIRED PACKAGES ─────────────────────────────
_REQUIRED = {
    "aiogram":    "aiogram>=3.22.0,<4.0.0",
    "aiohttp":    "aiohttp>=3.12.15,<4.0.0",
    "psutil":     "psutil>=5.9.0",
    "dotenv":     "python-dotenv>=1.0.0",
}

def _ensure_packages():
    missing = []
    for mod, spec in _REQUIRED.items():
        if importlib.util.find_spec(mod) is None:
            missing.append(spec)
    if missing:
        print(f"[setup] Installing: {missing}", flush=True)
        for spec in missing:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", spec,
                 "--break-system-packages", "--quiet", "--disable-pip-version-check"],
                check=False,
            )

_ensure_packages()

# ─── NOW THE REAL IMPORTS ───────────────────────────────────────
import asyncio
import logging
import re
import sqlite3
import hashlib
import json
import zipfile
import shutil
import base64
import hmac
import html as html_lib
from datetime import datetime, timedelta
from pathlib import Path

import psutil
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from aiogram.fsm.storage.memory import MemoryStorage
from aiohttp import web

# ─── HARDCODED DEFAULTS (override via env vars) ─────────────────
BOT_TOKEN_DEFAULT       = "9229199849:AAG2rLkGOodCQuTXYiAx3su7D3E2OHg8IhU"
OWNER_ID_DEFAULT        = "6560264437"
ADMIN_ID_DEFAULT        = "6560264437"
ADMIN_PASSWORD_DEFAULT  = "VKS"
YOUR_USERNAME_DEFAULT   = "@VKS_HACKER_57"
UPDATE_CHANNEL_DEFAULT  = "https://t.me/+g5lsQeux_-lkNzRl"
YOUTUBE_CHANNEL_DEFAULT = ""
DEFAULT_PORT            = 5000
MAX_UPLOAD_MB           = 25

load_dotenv()

TOKEN          = os.getenv("BOT_TOKEN",       BOT_TOKEN_DEFAULT)
OWNER_ID_STR   = os.getenv("OWNER_ID",        OWNER_ID_DEFAULT)
ADMIN_ID_STR   = os.getenv("ADMIN_ID",        ADMIN_ID_DEFAULT)
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD",  ADMIN_PASSWORD_DEFAULT)
YOUR_USERNAME  = os.getenv("YOUR_USERNAME",   YOUR_USERNAME_DEFAULT)
UPDATE_CHANNEL = os.getenv("UPDATE_CHANNEL",  UPDATE_CHANNEL_DEFAULT)
YOUTUBE_CHANNEL = os.getenv("YOUTUBE_CHANNEL", YOUTUBE_CHANNEL_DEFAULT)
PORT           = int(os.getenv("PORT", DEFAULT_PORT))
PUBLIC_URL     = os.getenv("PUBLIC_URL", "")  # e.g. https://your-app.onrender.com

try:
    OWNER_ID = int(OWNER_ID_STR)
    ADMIN_ID = int(ADMIN_ID_STR)
except ValueError:
    raise SystemExit("OWNER_ID and ADMIN_ID must be integers")

if not TOKEN or ":" not in TOKEN:
    raise SystemExit("BOT_TOKEN invalid")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("host-bot")

# ─── PATHS ──────────────────────────────────────────────────────
BASE_DIR        = Path(__file__).parent.absolute()
UPLOAD_BOTS_DIR = BASE_DIR / "upload_bots"
DATA_DIR        = BASE_DIR / "inf"
DATABASE_PATH   = DATA_DIR / "bot_data.db"

UPLOAD_BOTS_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)

MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024

# ─── GLOBALS ────────────────────────────────────────────────────
bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())
BOT_START_TIME = datetime.now()

bot_scripts       = {}       # script_key -> dict
user_subscriptions = {}
user_files        = {}       # user_id -> list[(file_name, ext)]
user_favorites    = {}       # user_id -> list[file_name]
banned_users      = set()
active_users      = set()
admin_ids         = {ADMIN_ID, OWNER_ID}
bot_locked        = False
bot_stats         = {"total_uploads": 0, "total_downloads": 0, "total_runs": 0}

PHP_ASSET_EXTENSIONS = {
    ".php", ".css", ".html", ".htm", ".json", ".txt", ".js",
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp", ".xml",
}
ALLOWED_UPLOAD_EXTS = {".py", ".js", ".php", ".zip"} | PHP_ASSET_EXTENSIONS

# ─── DATABASE ───────────────────────────────────────────────────
def _db_connect():
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = _db_connect()
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS subscriptions (
        user_id INTEGER PRIMARY KEY, expiry TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS user_files (
        user_id INTEGER, file_name TEXT, file_type TEXT, upload_date TEXT,
        PRIMARY KEY (user_id, file_name))""")
    c.execute("""CREATE TABLE IF NOT EXISTS active_users (
        user_id INTEGER PRIMARY KEY, join_date TEXT, last_active TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS admins (user_id INTEGER PRIMARY KEY)""")
    c.execute("""CREATE TABLE IF NOT EXISTS banned_users (
        user_id INTEGER PRIMARY KEY, banned_date TEXT, reason TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS favorites (
        user_id INTEGER, file_name TEXT, PRIMARY KEY (user_id, file_name))""")
    c.execute("""CREATE TABLE IF NOT EXISTS bot_stats (
        stat_name TEXT PRIMARY KEY, stat_value INTEGER)""")

    c.execute("INSERT OR IGNORE INTO admins(user_id) VALUES (?)", (OWNER_ID,))
    if ADMIN_ID != OWNER_ID:
        c.execute("INSERT OR IGNORE INTO admins(user_id) VALUES (?)", (ADMIN_ID,))
    for s in ("total_uploads", "total_downloads", "total_runs"):
        c.execute("INSERT OR IGNORE INTO bot_stats(stat_name, stat_value) VALUES (?, 0)", (s,))
    conn.commit()
    conn.close()

def migrate_db():
    conn = _db_connect()
    c = conn.cursor()
    for table, cols in (
        ("user_files",    {"upload_date": "TEXT"}),
        ("active_users",  {"join_date": "TEXT", "last_active": "TEXT"}),
    ):
        c.execute(f"PRAGMA table_info({table})")
        have = {row[1] for row in c.fetchall()}
        for col, typ in cols.items():
            if col not in have:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    conn.commit()
    conn.close()

def load_data():
    conn = _db_connect()
    c = conn.cursor()
    for r in c.execute("SELECT user_id, expiry FROM subscriptions"):
        try:
            user_subscriptions[r["user_id"]] = {"expiry": datetime.fromisoformat(r["expiry"])}
        except (ValueError, TypeError):
            pass
    for r in c.execute("SELECT user_id, file_name, file_type FROM user_files"):
        user_files.setdefault(r["user_id"], []).append((r["file_name"], r["file_type"]))
    for r in c.execute("SELECT user_id FROM active_users"):
        active_users.add(r["user_id"])
    for r in c.execute("SELECT user_id FROM admins"):
        admin_ids.add(r["user_id"])
    for r in c.execute("SELECT user_id FROM banned_users"):
        banned_users.add(r["user_id"])
    for r in c.execute("SELECT user_id, file_name FROM favorites"):
        user_favorites.setdefault(r["user_id"], []).append(r["file_name"])
    for r in c.execute("SELECT stat_name, stat_value FROM bot_stats"):
        bot_stats[r["stat_name"]] = r["stat_value"]
    conn.close()
    logger.info(f"DB loaded: {len(active_users)} users, {len(admin_ids)} admins")

init_db()
migrate_db()
load_data()

# ─── AUTO DEPENDENCY INSTALLER ──────────────────────────────────
IMPORT_TO_PIP = {
    "telebot": "pyTelegramBotAPI", "telegram": "python-telegram-bot",
    "pyrogram": "pyrogram", "tgcrypto": "TgCrypto", "PIL": "Pillow",
    "cv2": "opencv-python-headless", "bs4": "beautifulsoup4",
    "yaml": "PyYAML", "dotenv": "python-dotenv", "Crypto": "pycryptodome",
    "Cryptodome": "pycryptodomex", "jwt": "PyJWT",
    "dateutil": "python-dateutil", "discord": "discord.py",
    "yt_dlp": "yt-dlp", "youtube_dl": "youtube-dl",
    "sklearn": "scikit-learn", "websocket": "websocket-client",
    "serial": "pyserial",
}

STDLIB_MODULES = set(getattr(sys, "stdlib_module_names", ())) | {
    "os", "sys", "time", "json", "re", "math", "random", "datetime",
    "collections", "itertools", "functools", "subprocess", "threading",
    "asyncio", "socket", "io", "sqlite3", "hashlib", "base64", "logging",
    "pathlib", "shutil", "zipfile", "urllib", "http", "email", "csv",
    "string", "copy", "typing", "traceback", "signal", "struct", "queue",
    "multiprocessing", "abc", "enum", "uuid", "glob",
}

def extract_imports(file_path: Path):
    mods = set()
    try:
        content = file_path.read_text(errors="ignore")
        for m in re.finditer(r"^\s*(?:import|from)\s+([a-zA-Z0-9_\.]+)", content, re.M):
            mods.add(m.group(1).split(".")[0])
    except Exception as e:
        logger.error(f"extract_imports: {e}")
    return mods

def install_missing_dependencies(file_path: Path, timeout: int = 120):
    installed, failed = [], []
    for mod in extract_imports(file_path):
        if mod in STDLIB_MODULES or mod == "__future__":
            continue
        if importlib.util.find_spec(mod) is not None:
            continue
        pip_name = IMPORT_TO_PIP.get(mod, mod)
        try:
            res = subprocess.run(
                [sys.executable, "-m", "pip", "install", pip_name,
                 "--break-system-packages", "--quiet", "--disable-pip-version-check"],
                capture_output=True, text=True, timeout=timeout,
            )
            (installed if res.returncode == 0 else failed).append(pip_name)
        except Exception as e:
            logger.error(f"pip install {pip_name}: {e}")
            failed.append(pip_name)
    return installed, failed

# ─── HELPERS ────────────────────────────────────────────────────
def get_main_keyboard(user_id: int):
    rows = [
        [InlineKeyboardButton(text="📢 Updates", url=UPDATE_CHANNEL)],
        [InlineKeyboardButton(text="📤 Upload File", callback_data="upload_file"),
         InlineKeyboardButton(text="📁 My Files", callback_data="check_files")],
        [InlineKeyboardButton(text="🔍 Search Files", callback_data="search_files"),
         InlineKeyboardButton(text="⚡ Bot Speed", callback_data="bot_speed")],
        [InlineKeyboardButton(text="📊 My Stats", callback_data="statistics"),
         InlineKeyboardButton(text="ℹ️ Help", callback_data="help_info")],
    ]
    if user_id in admin_ids:
        rows.append([InlineKeyboardButton(text="👑 Admin Panel", callback_data="admin_panel")])
    rows.append([InlineKeyboardButton(text="💬 Contact Owner",
        url=f"https://t.me/{YOUR_USERNAME.replace('@', '')}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def get_admin_panel_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏱️ Bot Uptime", callback_data="admin_bot_uptime"),
         InlineKeyboardButton(text="👥 Total Users", callback_data="admin_total_users_simple")],
        [InlineKeyboardButton(text="📁 All Files", callback_data="admin_total_files"),
         InlineKeyboardButton(text="🚀 Running Scripts", callback_data="admin_running_scripts")],
        [InlineKeyboardButton(text="📊 Analytics", callback_data="admin_analytics"),
         InlineKeyboardButton(text="⚙️ System Status", callback_data="admin_system_status")],
        [InlineKeyboardButton(text="🔒 Lock/Unlock", callback_data="lock_bot"),
         InlineKeyboardButton(text="📢 Broadcast", callback_data="broadcast")],
        [InlineKeyboardButton(text="💾 Backup DB", callback_data="admin_backup_db")],
        [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")],
    ])

def build_welcome_text(user_id: int, full_name: str) -> str:
    return f"""╔═══════════════════════╗
    🚀 <b>PRABHANJAN HOST BOT</b> 🚀
    ⚡ <i>Script Runner Bot</i>
╚═══════════════════════╝

👋 <b>Welcome, {html_lib.escape(full_name)}!</b>
🆔 <b>Your ID:</b> <code>{user_id}</code>
📦 <b>Upload Limit:</b> Unlimited ♾️

━━━━━━━━━━━━━━━━━━━━
📤 <b>Upload Files</b> — Python, JS, PHP, ZIP
📁 <b>Manage Files</b> — View, delete, run
🔍 <b>Search Files</b> — Find by name/type
▶️ <b>Run Scripts</b> — Execute Python/Node.js
📊 <b>View Stats</b> — Usage & storage
⚡ <b>Speed Test</b> — Bot response time

━━━━━━━━━━━━━━━━━━━━
📢 <b>Updates:</b> {UPDATE_CHANNEL}
⚡ <b>Developed by</b> Prabhanjan Exploits
"""

# ─── TELEGRAM HANDLERS ──────────────────────────────────────────
@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_id = message.from_user.id
    if user_id in banned_users:
        await message.answer("🚫 You are banned from this bot.")
        return
    active_users.add(user_id)
    try:
        conn = _db_connect()
        now = datetime.now().isoformat()
        conn.execute(
            "INSERT OR IGNORE INTO active_users(user_id, join_date, last_active) VALUES (?,?,?)",
            (user_id, now, now),
        )
        conn.execute("UPDATE active_users SET last_active=? WHERE user_id=?", (now, user_id))
        conn.commit(); conn.close()
    except Exception as e:
        logger.error(f"start user save: {e}")

    await message.answer(
        build_welcome_text(user_id, message.from_user.full_name),
        reply_markup=get_main_keyboard(user_id), parse_mode="HTML",
    )

@dp.callback_query(F.data == "back_to_main")
async def cb_back(callback: types.CallbackQuery):
    await callback.message.edit_text(
        build_welcome_text(callback.from_user.id, callback.from_user.full_name),
        reply_markup=get_main_keyboard(callback.from_user.id), parse_mode="HTML",
    )
    await callback.answer()

@dp.callback_query(F.data == "upload_file")
async def cb_upload(callback: types.CallbackQuery):
    if bot_locked and callback.from_user.id not in admin_ids:
        await callback.answer("🔒 Bot locked", show_alert=True); return
    text = (
        "📤 <b>UPLOAD FILES</b>\n\n"
        "Send me a .py, .js, .php, .zip or web asset file.\n"
        f"Max size: {MAX_UPLOAD_MB} MB\n\n"
        "File will be saved automatically."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
    ])
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "check_files")
async def cb_check_files(callback: types.CallbackQuery):
    uid = callback.from_user.id
    files = user_files.get(uid, [])
    if not files:
        text = "📁 <b>MY FILES</b>\n\n📭 No files found."
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📤 Upload File", callback_data="upload_file")],
            [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")],
        ])
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await callback.answer(); return

    text = f"📁 <b>MY FILES ({len(files)})</b>\n\n"
    buttons = []
    for i, (fname, ftype) in enumerate(files, 1):
        icon = "🐍" if ftype == "py" else "🟨" if ftype == "js" else "🐘" if ftype == "php" else "📦"
        text += f"{i}. {icon} <code>{fname}</code>\n"
        star = "⭐" if fname in user_favorites.get(uid, []) else "☆"
        buttons.append([
            InlineKeyboardButton(text=f"▶️ {fname[:15]}", callback_data=f"run_script:{fname}"),
            InlineKeyboardButton(text=star, callback_data=f"toggle_fav:{fname}"),
        ])
        buttons.append([
            InlineKeyboardButton(text=f"ℹ️ Info", callback_data=f"file_info:{fname}"),
            InlineKeyboardButton(text="🗑️ Delete", callback_data=f"delete_file:{fname}"),
        ])
    buttons.append([InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")])
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "search_files")
async def cb_search_info(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "🔍 Use <code>/search filename</code> to find files.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
        ]), parse_mode="HTML",
    )
    await callback.answer()

@dp.callback_query(F.data == "bot_speed")
async def cb_speed(callback: types.CallbackQuery):
    t0 = datetime.now()
    await callback.answer()
    ms = (datetime.now() - t0).total_seconds() * 1000
    text = (
        f"⚡ <b>SPEED TEST</b>\n\n"
        f"Response: {ms:.2f}ms\n"
        f"CPU: {psutil.cpu_percent()}%\n"
        f"RAM: {psutil.virtual_memory().percent}%"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Test Again", callback_data="bot_speed"),
         InlineKeyboardButton(text="🏠 Home", callback_data="back_to_main")]
    ])
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")

@dp.callback_query(F.data == "statistics")
async def cb_stats(callback: types.CallbackQuery):
    uid = callback.from_user.id
    text = (
        f"📊 <b>YOUR STATS</b>\n\n"
        f"🆔 ID: <code>{uid}</code>\n"
        f"📁 Files: {len(user_files.get(uid, []))}\n"
        f"⭐ Favorites: {len(user_favorites.get(uid, []))}\n"
        f"🚀 Running: {sum(1 for k in bot_scripts if k.startswith(f'{uid}_'))}\n\n"
        f"📤 Global Uploads: {bot_stats.get('total_uploads', 0)}\n"
        f"▶️ Global Runs: {bot_stats.get('total_runs', 0)}\n"
        f"{'✅ Bot Active' if not bot_locked else '🔒 Bot Locked'}"
    )
    await callback.message.edit_text(
        text, parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
        ]),
    )
    await callback.answer()

@dp.callback_query(F.data == "help_info")
async def cb_help(callback: types.CallbackQuery):
    text = (
        "ℹ️ <b>HELP</b>\n\n"
        "1. Upload .py/.js/.zip via chat\n"
        "2. Open <b>My Files</b>\n"
        "3. Click <b>Run</b>\n\n"
        "Commands: /start /help /search /stats"
    )
    await callback.message.edit_text(
        text, parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
        ]),
    )
    await callback.answer()

@dp.callback_query(F.data == "admin_panel")
async def cb_admin_panel(callback: types.CallbackQuery):
    if callback.from_user.id not in admin_ids:
        await callback.answer("❌ Admin only", show_alert=True); return
    await callback.message.edit_text(
        "👑 <b>ADMIN PANEL</b>",
        reply_markup=get_admin_panel_keyboard(), parse_mode="HTML",
    )
    await callback.answer()

@dp.callback_query(F.data == "admin_bot_uptime")
async def cb_uptime(callback: types.CallbackQuery):
    if callback.from_user.id not in admin_ids:
        await callback.answer("❌ Admin only", show_alert=True); return
    delta = datetime.now() - BOT_START_TIME
    h, rem = divmod(delta.seconds, 3600)
    m, s = divmod(rem, 60)
    text = f"⏱️ <b>UPTIME</b>\n\n{delta.days}d {h}h {m}m {s}s"
    await callback.message.edit_text(
        text, parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")]
        ]),
    )
    await callback.answer()

@dp.callback_query(F.data == "admin_total_users_simple")
async def cb_total_users(callback: types.CallbackQuery):
    if callback.from_user.id not in admin_ids:
        await callback.answer("❌ Admin only", show_alert=True); return
    text = (
        f"👥 <b>TOTAL USERS</b>\n\n"
        f"Users: {len(active_users)}\n"
        f"Banned: {len(banned_users)}\n"
        f"Admins: {len(admin_ids)}"
    )
    await callback.message.edit_text(
        text, parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")]
        ]),
    )
    await callback.answer()

@dp.callback_query(F.data == "admin_total_files")
async def cb_total_files(callback: types.CallbackQuery):
    if callback.from_user.id not in admin_ids:
        await callback.answer("❌ Admin only", show_alert=True); return
    total = sum(len(v) for v in user_files.values())
    py_n = sum(1 for v in user_files.values() for f in v if f[1] == "py")
    js_n = sum(1 for v in user_files.values() for f in v if f[1] == "js")
    text = f"📁 <b>FILES</b>\n\nTotal: {total}\n🐍 py: {py_n}\n🟨 js: {js_n}"
    await callback.message.edit_text(
        text, parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")]
        ]),
    )
    await callback.answer()

@dp.callback_query(F.data == "admin_running_scripts")
async def cb_running(callback: types.CallbackQuery):
    if callback.from_user.id not in admin_ids:
        await callback.answer("❌ Admin only", show_alert=True); return
    if not bot_scripts:
        text = "🚀 No scripts running"
        buttons = []
    else:
        text = f"🚀 <b>RUNNING ({len(bot_scripts)})</b>\n\n"
        buttons = []
        for key, info in bot_scripts.items():
            text += f"• <code>{info['file_name']}</code> (PID {info['process'].pid})\n"
            buttons.append([InlineKeyboardButton(
                text=f"🛑 Stop {info['file_name'][:15]}",
                callback_data=f"stop_script:{key}",
            )])
    buttons.append([InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")])
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "admin_analytics")
async def cb_analytics(callback: types.CallbackQuery):
    if callback.from_user.id not in admin_ids:
        await callback.answer("❌ Admin only", show_alert=True); return
    text = (
        f"📊 <b>ANALYTICS</b>\n\n"
        f"📤 Uploads: {bot_stats.get('total_uploads', 0)}\n"
        f"▶️ Runs: {bot_stats.get('total_runs', 0)}\n"
        f"👥 Users: {len(active_users)}\n"
        f"🚀 Active: {len(bot_scripts)}"
    )
    await callback.message.edit_text(
        text, parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")]
        ]),
    )
    await callback.answer()

@dp.callback_query(F.data == "admin_system_status")
async def cb_sys(callback: types.CallbackQuery):
    if callback.from_user.id not in admin_ids:
        await callback.answer("❌ Admin only", show_alert=True); return
    cpu = psutil.cpu_percent(interval=0.5)
    mem = psutil.virtual_memory()
    text = (
        f"⚙️ <b>SYSTEM</b>\n\n"
        f"CPU: {cpu}%\n"
        f"RAM: {mem.percent}% ({mem.available/1024**3:.1f} GB free)"
    )
    await callback.message.edit_text(
        text, parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Refresh", callback_data="admin_system_status"),
             InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")]
        ]),
    )
    await callback.answer()

@dp.callback_query(F.data == "lock_bot")
async def cb_lock(callback: types.CallbackQuery):
    global bot_locked
    if callback.from_user.id not in admin_ids:
        await callback.answer("❌ Admin only", show_alert=True); return
    bot_locked = not bot_locked
    await callback.answer("🔒 Locked" if bot_locked else "🔓 Unlocked", show_alert=True)
    await cb_admin_panel(callback)

@dp.callback_query(F.data == "broadcast")
async def cb_broadcast(callback: types.CallbackQuery):
    if callback.from_user.id not in admin_ids:
        await callback.answer("❌ Admin only", show_alert=True); return
    text = "📢 Use <code>/broadcast your message</code>"
    await callback.message.edit_text(
        text, parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")]
        ]),
    )
    await callback.answer()

@dp.callback_query(F.data == "admin_backup_db")
async def cb_backup(callback: types.CallbackQuery):
    if callback.from_user.id not in admin_ids:
        await callback.answer("❌ Admin only", show_alert=True); return
    try:
        backup_path = DATA_DIR / f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        src = sqlite3.connect(DATABASE_PATH)
        dst = sqlite3.connect(backup_path)
        src.backup(dst); dst.close(); src.close()
        await callback.message.answer_document(
            FSInputFile(backup_path),
            caption="💾 DB Backup",
        )
        backup_path.unlink()
        await callback.answer("✅ Backup sent")
    except Exception as e:
        await callback.answer(f"❌ {e}", show_alert=True)

@dp.callback_query(F.data.startswith("toggle_fav:"))
async def cb_toggle_fav(callback: types.CallbackQuery):
    uid = callback.from_user.id
    fname = callback.data.split(":", 1)[1]
    favs = user_favorites.setdefault(uid, [])
    conn = _db_connect()
    if fname in favs:
        favs.remove(fname)
        conn.execute("DELETE FROM favorites WHERE user_id=? AND file_name=?", (uid, fname))
        msg = "Removed from favorites"
    else:
        favs.append(fname)
        conn.execute("INSERT OR IGNORE INTO favorites(user_id, file_name) VALUES (?,?)", (uid, fname))
        msg = "Added to favorites"
    conn.commit(); conn.close()
    await callback.answer(msg, show_alert=True)
    await cb_check_files(callback)

@dp.callback_query(F.data.startswith("file_info:"))
async def cb_file_info(callback: types.CallbackQuery):
    uid = callback.from_user.id
    fname = callback.data.split(":", 1)[1]
    fpath = UPLOAD_BOTS_DIR / str(uid) / fname
    if not fpath.exists():
        await callback.answer("❌ File not found", show_alert=True); return
    size = fpath.stat().st_size
    md5 = hashlib.md5(fpath.read_bytes()).hexdigest()[:16]
    text = (
        f"ℹ️ <b>FILE INFO</b>\n\n"
        f"📄 {fname}\n"
        f"💾 {size/1024:.2f} KB\n"
        f"🔐 MD5: <code>{md5}...</code>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="▶️ Run", callback_data=f"run_script:{fname}"),
         InlineKeyboardButton(text="🗑️ Delete", callback_data=f"delete_file:{fname}")],
        [InlineKeyboardButton(text="📁 My Files", callback_data="check_files"),
         InlineKeyboardButton(text="🏠 Home", callback_data="back_to_main")],
    ])
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await callback.answer()

@dp.message(F.document)
async def handle_document(message: types.Message):
    uid = message.from_user.id
    if uid in banned_users:
        await message.answer("🚫 You are banned."); return
    if bot_locked and uid not in admin_ids:
        await message.answer("🔒 Bot locked"); return

    doc = message.document
    fname = Path(doc.file_name or "upload.bin").name
    ext = Path(fname).suffix.lower()

    if not fname or fname in {".", ".."} or len(fname) > 180:
        await message.answer("❌ Invalid filename"); return
    if ext not in ALLOWED_UPLOAD_EXTS:
        await message.answer(f"❌ Unsupported type {ext}"); return
    if doc.file_size and doc.file_size > MAX_UPLOAD_BYTES:
        await message.answer(f"❌ Max {MAX_UPLOAD_MB} MB"); return

    user_folder = UPLOAD_BOTS_DIR / str(uid)
    user_folder.mkdir(parents=True, exist_ok=True)
    fpath = user_folder / fname

    status = await message.answer(f"📤 Uploading <code>{fname}</code>...", parse_mode="HTML")
    try:
        await bot.download(doc, destination=fpath)
        # Save PHP assets into php_project/ too
        if ext in PHP_ASSET_EXTENSIONS:
            php_dir = user_folder / "php_project"
            php_dir.mkdir(exist_ok=True)
            shutil.copy2(fpath, php_dir / fname)

        user_files.setdefault(uid, []).append((fname, ext[1:]))
        conn = _db_connect()
        conn.execute(
            "INSERT OR REPLACE INTO user_files(user_id, file_name, file_type, upload_date) VALUES (?,?,?,?)",
            (uid, fname, ext[1:], datetime.now().isoformat()),
        )
        conn.execute("UPDATE bot_stats SET stat_value=stat_value+1 WHERE stat_name='total_uploads'")
        conn.commit(); conn.close()
        bot_stats["total_uploads"] = bot_stats.get("total_uploads", 0) + 1

        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="▶️ Run", callback_data=f"run_script:{fname}"),
             InlineKeyboardButton(text="ℹ️ Info", callback_data=f"file_info:{fname}")],
            [InlineKeyboardButton(text="📁 My Files", callback_data="check_files"),
             InlineKeyboardButton(text="🏠 Home", callback_data="back_to_main")],
        ])
        await status.edit_text(
            f"✅ <b>Uploaded</b>\n\n📄 <code>{fname}</code>\n💾 {doc.file_size/1024:.2f} KB",
            reply_markup=kb, parse_mode="HTML",
        )
    except Exception as e:
        logger.error(f"upload error: {e}")
        await status.edit_text(f"❌ Upload failed: {e}")

@dp.callback_query(F.data.startswith("run_script:"))
async def cb_run_script(callback: types.CallbackQuery):
    uid = callback.from_user.id
    fname = callback.data.split(":", 1)[1]
    user_folder = UPLOAD_BOTS_DIR / str(uid)
    fpath = user_folder / fname

    if not fpath.exists():
        await callback.answer("❌ File not found", show_alert=True); return

    key = f"{uid}_{fname}"
    if key in bot_scripts:
        await callback.answer("⚠️ Already running", show_alert=True); return

    ext = fpath.suffix.lower()
    if ext in PHP_ASSET_EXTENSIONS and ext != ".js":
        await callback.answer("PHP files cannot be 'run' here", show_alert=True); return

    try:
        log_path = user_folder / f"{fpath.stem}.log"
        log_file = open(log_path, "w")

        if ext == ".py":
            status = await callback.message.answer("📦 Installing dependencies...")
            installed, failed = install_missing_dependencies(fpath)
            log_file.write(f"[installer] installed: {installed}\n")
            log_file.write(f"[installer] failed: {failed}\n")
            log_file.flush()
            try:
                await status.delete()
            except Exception:
                pass
            proc = subprocess.Popen(
                [sys.executable, str(fpath)],
                cwd=str(user_folder), stdout=log_file, stderr=log_file,
            )
        elif ext == ".js":
            proc = subprocess.Popen(
                ["node", str(fpath)],
                cwd=str(user_folder), stdout=log_file, stderr=log_file,
            )
        else:
            log_file.close()
            await callback.answer("❌ Cannot run this file", show_alert=True); return

        bot_scripts[key] = {
            "process": proc, "file_name": fname, "script_owner_id": uid,
            "start_time": datetime.now(), "user_folder": str(user_folder),
            "type": ext[1:], "log_file": log_file,
        }
        conn = _db_connect()
        conn.execute("UPDATE bot_stats SET stat_value=stat_value+1 WHERE stat_name='total_runs'")
        conn.commit(); conn.close()
        bot_stats["total_runs"] = bot_stats.get("total_runs", 0) + 1

        await callback.answer(f"✅ Started (PID {proc.pid})", show_alert=True)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🛑 Stop", callback_data=f"stop_script:{key}")],
            [InlineKeyboardButton(text="📋 Output", callback_data=f"view_log:{fname}")],
            [InlineKeyboardButton(text="📁 My Files", callback_data="check_files")],
        ])
        await callback.message.edit_reply_markup(reply_markup=kb)
    except Exception as e:
        logger.error(f"run_script: {e}")
        await callback.answer(f"❌ {e}", show_alert=True)

@dp.callback_query(F.data.startswith("view_log:"))
async def cb_view_log(callback: types.CallbackQuery):
    uid = callback.from_user.id
    fname = callback.data.split(":", 1)[1]
    log_path = UPLOAD_BOTS_DIR / str(uid) / f"{Path(fname).stem}.log"
    if not log_path.exists():
        await callback.answer("No log yet", show_alert=True); return
    content = log_path.read_text(errors="replace").strip()
    if not content:
        content = "(no output yet)"
    elif len(content) > 3500:
        content = "..." + content[-3500:]
    text = f"📋 <b>{fname}</b>\n\n<pre>{html_lib.escape(content)}</pre>"
    await callback.message.answer(text, parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data.startswith("stop_script:"))
async def cb_stop_script(callback: types.CallbackQuery):
    key = callback.data.split(":", 1)[1]
    info = bot_scripts.get(key)
    if not info:
        await callback.answer("❌ Not found", show_alert=True); return
    try:
        lf = info.get("log_file")
        if lf and not lf.closed:
            lf.close()
        parent = psutil.Process(info["process"].pid)
        for ch in parent.children(recursive=True):
            try: ch.terminate()
            except Exception: pass
        parent.terminate()
    except Exception:
        pass
    bot_scripts.pop(key, None)
    await callback.answer("✅ Stopped", show_alert=True)
    await cb_back_to_main(callback)

@dp.callback_query(F.data.startswith("delete_file:"))
async def cb_delete(callback: types.CallbackQuery):
    uid = callback.from_user.id
    fname = callback.data.split(":", 1)[1]
    fpath = UPLOAD_BOTS_DIR / str(uid) / fname
    try:
        if fpath.exists():
            fpath.unlink()
        if uid in user_files:
            user_files[uid] = [f for f in user_files[uid] if f[0] != fname]
        if fname in user_favorites.get(uid, []):
            user_favorites[uid].remove(fname)
        conn = _db_connect()
        conn.execute("DELETE FROM user_files WHERE user_id=? AND file_name=?", (uid, fname))
        conn.execute("DELETE FROM favorites WHERE user_id=? AND file_name=?", (uid, fname))
        conn.commit(); conn.close()
        await callback.answer("✅ Deleted", show_alert=True)
        await cb_check_files(callback)
    except Exception as e:
        await callback.answer(f"❌ {e}", show_alert=True)

@dp.message(Command("search"))
async def cmd_search(message: types.Message):
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer("Usage: /search filename"); return
    term = args[1].lower()
    matches = [f for f in user_files.get(message.from_user.id, []) if term in f[0].lower()]
    if not matches:
        await message.answer(f"🔍 No files matching <code>{term}</code>", parse_mode="HTML"); return
    text = "🔍 <b>Results</b>\n\n" + "\n".join(f"• <code>{f[0]}</code>" for f in matches)
    await message.answer(text, parse_mode="HTML")

@dp.message(Command("help"))
async def cmd_help(message: types.Message):
    await message.answer(
        "ℹ️ <b>Help</b>\n\n"
        "1. Upload .py/.js/.zip\n"
        "2. Open My Files\n"
        "3. Click Run\n\n"
        "/start /help /search /stats",
        parse_mode="HTML",
    )

@dp.message(Command("stats"))
async def cmd_stats(message: types.Message):
    uid = message.from_user.id
    text = (
        f"📊 <b>STATS</b>\n\n"
        f"🆔 {uid}\n"
        f"📁 Files: {len(user_files.get(uid, []))}\n"
        f"🚀 Running: {sum(1 for k in bot_scripts if k.startswith(f'{uid}_'))}"
    )
    await message.answer(text, parse_mode="HTML")

@dp.message(Command("addadmin"))
async def cmd_add_admin(message: types.Message):
    if message.from_user.id not in admin_ids:
        await message.answer("❌ Permission denied"); return
    args = message.text.split()
    if len(args) != 2:
        await message.answer("Usage: /addadmin USER_ID"); return
    try:
        new_id = int(args[1])
        admin_ids.add(new_id)
        conn = _db_connect()
        conn.execute("INSERT OR IGNORE INTO admins(user_id) VALUES (?)", (new_id,))
        conn.commit(); conn.close()
        await message.answer(f"✅ Added admin <code>{new_id}</code>", parse_mode="HTML")
    except ValueError:
        await message.answer("❌ Invalid USER_ID")

@dp.message(Command("removeadmin"))
async def cmd_remove_admin(message: types.Message):
    if message.from_user.id != OWNER_ID:
        await message.answer("❌ Owner only"); return
    args = message.text.split()
    if len(args) != 2:
        await message.answer("Usage: /removeadmin USER_ID"); return
    try:
        rid = int(args[1])
        if rid == OWNER_ID:
            await message.answer("❌ Cannot remove owner"); return
        admin_ids.discard(rid)
        conn = _db_connect()
        conn.execute("DELETE FROM admins WHERE user_id=?", (rid,))
        conn.commit(); conn.close()
        await message.answer(f"✅ Removed admin <code>{rid}</code>", parse_mode="HTML")
    except ValueError:
        await message.answer("❌ Invalid USER_ID")

@dp.message(Command("ban"))
async def cmd_ban(message: types.Message):
    if message.from_user.id not in admin_ids:
        await message.answer("❌ Permission denied"); return
    args = message.text.split(maxsplit=2)
    if len(args) < 2:
        await message.answer("Usage: /ban USER_ID [REASON]"); return
    try:
        bid = int(args[1])
        if bid in admin_ids:
            await message.answer("❌ Cannot ban admin"); return
        reason = args[2] if len(args) > 2 else "No reason"
        banned_users.add(bid)
        conn = _db_connect()
        conn.execute(
            "INSERT OR REPLACE INTO banned_users(user_id, banned_date, reason) VALUES (?,?,?)",
            (bid, datetime.now().isoformat(), reason),
        )
        conn.commit(); conn.close()
        await message.answer(f"🚫 Banned <code>{bid}</code>\n{reason}", parse_mode="HTML")
    except ValueError:
        await message.answer("❌ Invalid USER_ID")

@dp.message(Command("unban"))
async def cmd_unban(message: types.Message):
    if message.from_user.id not in admin_ids:
        await message.answer("❌ Permission denied"); return
    args = message.text.split()
    if len(args) != 2:
        await message.answer("Usage: /unban USER_ID"); return
    try:
        bid = int(args[1])
        banned_users.discard(bid)
        conn = _db_connect()
        conn.execute("DELETE FROM banned_users WHERE user_id=?", (bid,))
        conn.commit(); conn.close()
        await message.answer(f"✅ Unbanned <code>{bid}</code>", parse_mode="HTML")
    except ValueError:
        await message.answer("❌ Invalid USER_ID")

@dp.message(Command("broadcast"))
async def cmd_broadcast(message: types.Message):
    if message.from_user.id not in admin_ids:
        await message.answer("❌ Permission denied"); return
    text = message.text.replace("/broadcast", "", 1).strip()
    if not text:
        await message.answer("Usage: /broadcast message"); return
    sent, failed = 0, 0
    status = await message.answer(f"📢 Broadcasting to {len(active_users)} users...")
    for uid in list(active_users):
        if uid in banned_users:
            continue
        try:
            await bot.send_message(uid, f"📢 <b>Announcement</b>\n\n{text}", parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)
    await status.edit_text(f"✅ Sent: {sent} | ❌ Failed: {failed}")

# ─── WEB: AUTH + API ────────────────────────────────────────────
def _auth_ok(request: web.Request) -> bool:
    if not ADMIN_PASSWORD:
        return True
    h = request.headers.get("Authorization", "")
    if not h.startswith("Basic "):
        return False
    try:
        decoded = base64.b64decode(h[6:]).decode("utf-8")
        pwd = decoded.partition(":")[2]
    except Exception:
        return False
    return hmac.compare_digest(pwd.encode(), ADMIN_PASSWORD.encode())

def _deny_auth():
    return web.Response(status=401,
        headers={"WWW-Authenticate": 'Basic realm="Admin"'},
        text="Login required")

def _running_list():
    out = []
    for key, info in list(bot_scripts.items()):
        try:
            if info["process"].poll() is None:
                out.append({
                    "key": key,
                    "owner": info["script_owner_id"],
                    "file": info["file_name"],
                    "type": info["type"],
                    "since": info["start_time"].strftime("%d %b %H:%M"),
                })
        except Exception:
            pass
    return out

def _collect_dashboard():
    now = datetime.now()
    running = _running_list()
    users = []
    try:
        conn = _db_connect()
        for row in conn.execute(
            "SELECT user_id, join_date, last_active FROM active_users "
            "ORDER BY COALESCE(last_active, join_date) DESC LIMIT 300"
        ):
            uid = row["user_id"]
            users.append({
                "id": uid,
                "joined": (row["join_date"] or "-")[:16].replace("T", " "),
                "last":   (row["last_active"] or "-")[:16].replace("T", " "),
                "files":  len(user_files.get(uid, [])),
                "banned": uid in banned_users,
                "admin":  uid in admin_ids,
                "running": sum(1 for r in running if r["owner"] == uid),
            })
        conn.close()
    except Exception as e:
        logger.error(f"collect users: {e}")

    files_list = []
    for uid, fl in user_files.items():
        for fname, ftype in fl:
            key = f"{uid}_{fname}"
            is_on = key in bot_scripts and bot_scripts[key]["process"].poll() is None
            files_list.append({"owner": uid, "name": fname, "type": ftype, "on": is_on})

    types_count = {}
    for fl in user_files.values():
        for _, t in fl:
            types_count[t] = types_count.get(t, 0) + 1

    try:
        ram = round(psutil.Process().memory_info().rss / 1024 / 1024, 1)
    except Exception:
        ram = 0

    up = now - BOT_START_TIME
    return {
        "total_users": len(active_users),
        "banned": len(banned_users),
        "admins": len(admin_ids),
        "total_files": sum(len(f) for f in user_files.values()),
        "running_now": len(running),
        "uploads": bot_stats.get("total_uploads", 0),
        "runs": bot_stats.get("total_runs", 0),
        "locked": bot_locked,
        "uptime": f"{up.days}d {up.seconds // 3600}h {(up.seconds % 3600) // 60}m",
        "ram_mb": ram,
        "cpu": psutil.cpu_percent(interval=None),
        "running": running,
        "users": users,
        "files_list": files_list[:500],
        "types": types_count,
    }

def _stop_script(key: str) -> bool:
    info = bot_scripts.get(key)
    if not info:
        return False
    try:
        lf = info.get("log_file")
        if lf and not lf.closed:
            lf.close()
        parent = psutil.Process(info["process"].pid)
        for ch in parent.children(recursive=True):
            try: ch.terminate()
            except Exception: pass
        parent.terminate()
    except Exception:
        pass
    bot_scripts.pop(key, None)
    return True

async def panel_api(request: web.Request):
    if not _auth_ok(request):
        return _deny_auth()
    return web.json_response(_collect_dashboard())

async def panel_action(request: web.Request):
    global bot_locked
    if not _auth_ok(request):
        return _deny_auth()
    try:
        data = await request.json()
        act = data.get("action")
        uid = int(data["user_id"]) if data.get("user_id") not in (None, "") else None
    except Exception:
        return web.json_response({"ok": False, "msg": "Invalid data"}, status=400)

    if act == "ban":
        if uid in admin_ids:
            return web.json_response({"ok": False, "msg": "Cannot ban admin"})
        banned_users.add(uid)
        conn = _db_connect()
        conn.execute(
            "INSERT OR REPLACE INTO banned_users(user_id, banned_date, reason) VALUES (?,?,?)",
            (uid, datetime.now().isoformat(), "Banned from web panel"),
        )
        conn.commit(); conn.close()
        for r in _running_list():
            if r["owner"] == uid:
                _stop_script(r["key"])
        return web.json_response({"ok": True, "msg": f"{uid} banned"})

    if act == "unban":
        banned_users.discard(uid)
        conn = _db_connect()
        conn.execute("DELETE FROM banned_users WHERE user_id=?", (uid,))
        conn.commit(); conn.close()
        return web.json_response({"ok": True, "msg": f"{uid} unbanned"})

    if act == "stop_script":
        return web.json_response({"ok": _stop_script(data.get("key")), "msg": "Script stopped"})

    if act == "stop_all":
        n = sum(1 for r in _running_list() if _stop_script(r["key"]))
        return web.json_response({"ok": True, "msg": f"{n} stopped"})

    if act == "lock":
        bot_locked = not bot_locked
        return web.json_response({"ok": True, "msg": "LOCKED" if bot_locked else "UNLOCKED"})

    if act == "broadcast":
        text = (data.get("text") or "").strip()
        if not text or len(text) > 3500:
            return web.json_response({"ok": False, "msg": "Invalid message"})
        asyncio.create_task(_do_broadcast(text))
        return web.json_response({"ok": True, "msg": f"Broadcasting to {len(active_users)} users"})

    return web.json_response({"ok": False, "msg": "Unknown action"})

async def _do_broadcast(text: str):
    sent = 0
    for uid in list(active_users):
        if uid in banned_users:
            continue
        try:
            await bot.send_message(uid, f"📢 <b>Announcement</b>\n\n{text}", parse_mode="HTML")
            sent += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    logger.info(f"Broadcast done: {sent}")

async def download_file(request: web.Request):
    if not _auth_ok(request):
        return _deny_auth()
    uid = request.match_info["uid"]
    fname = request.match_info["fname"]
    fpath = UPLOAD_BOTS_DIR / uid / fname
    if not fpath.exists() or not fpath.is_file():
        return web.Response(status=404, text="File not found")
    # Only allow files under upload dir
    try:
        fpath.resolve().relative_to(UPLOAD_BOTS_DIR.resolve())
    except ValueError:
        return web.Response(status=403, text="Forbidden")
    return web.FileResponse(fpath, headers={
        "Content-Disposition": f'attachment; filename="{fname}"',
    })

# ─── HTML DASHBOARD ─────────────────────────────────────────────
ADMIN_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Host Bot - Dashboard</title>
<style>
*{box-sizing:border-box}body{margin:0;font-family:system-ui,sans-serif;background:#0b0f17;color:#e6edf3;display:flex;min-height:100vh}
#side{width:220px;background:#111826;border-right:1px solid #1f2a3d;padding:16px 10px;position:fixed;top:0;bottom:0;left:0;z-index:20;transition:.2s}
.logo{font-weight:800;font-size:17px;padding:4px 10px 16px}.logo span{color:#58a6ff}
.nav{display:block;width:100%;text-align:left;background:none;border:0;color:#9aa7b5;padding:11px 12px;border-radius:8px;font-size:14px;cursor:pointer;margin-bottom:3px}
.nav:hover{background:#1a2438}.nav.on{background:#1f6feb;color:#fff}
#main{margin-left:220px;flex:1;padding:18px;min-width:0}
#top{display:none;align-items:center;gap:10px;margin-bottom:12px}
h2{margin:0 0 4px;font-size:20px}.sub{color:#8b949e;font-size:12px;margin-bottom:16px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:10px;margin-bottom:18px}
.card{background:#111826;border:1px solid #1f2a3d;border-radius:12px;padding:14px}.n{font-size:22px;font-weight:700}.l{font-size:12px;color:#8b949e;margin-top:3px}
.box{background:#111826;border:1px solid #1f2a3d;border-radius:12px;padding:14px;margin-bottom:14px}
.wrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:8px;border-bottom:1px solid #1f2a3d;white-space:nowrap}th{color:#8b949e}
button.a{background:#21262d;color:#e6edf3;border:1px solid #30363d;border-radius:6px;padding:6px 10px;font-size:12px;cursor:pointer}
.r{background:#da3633!important;border-color:#da3633!important}.b{background:#1f6feb!important;border-color:#1f6feb!important}
input,textarea{background:#0b0f17;color:#e6edf3;border:1px solid #30363d;border-radius:8px;padding:9px;font-size:13px;width:100%}
#toast{position:fixed;bottom:16px;left:50%;transform:translateX(-50%);padding:10px 18px;border-radius:8px;display:none;font-size:13px;z-index:99}
@media(max-width:760px){#side{left:-230px}#side.open{left:0}#main{margin-left:0}#top{display:flex}}
</style></head><body>
<div id="side"><div class="logo">🚀 <span>Host Bot</span></div>
<button class="nav on" data-p="over">📊 Overview</button>
<button class="nav" data-p="bots">🤖 Running</button>
<button class="nav" data-p="files">📁 Files</button>
<button class="nav" data-p="users">👥 Users</button>
<button class="nav" data-p="cast">📢 Broadcast</button>
<button class="nav" data-p="set">⚙️ Settings</button>
</div>
<div id="main"><div id="top"><button class="a b" onclick="$('side').classList.toggle('open')">☰</button><b>Host Bot</b></div>
<h2 id="ttl"></h2><div class="sub" id="st"></div><div id="view"></div></div>
<div id="toast"></div>
<script>
const $=id=>document.getElementById(id);let D=null,P='over',Q='';
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function toast(m,ok=true){const t=$('toast');t.textContent=m;t.style.background=ok?'#238636':'#da3633';t.style.display='block';setTimeout(()=>t.style.display='none',2600)}
async function act(b){const r=await fetch('/admin/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});const j=await r.json();toast(j.msg||'Done',j.ok);load()}
document.querySelectorAll('button.nav').forEach(b=>b.onclick=()=>{P=b.dataset.p;document.querySelectorAll('button.nav').forEach(x=>x.classList.toggle('on',x==b));$('side').classList.remove('open');render()});
const card=(l,n)=>`<div class="card"><div class="n">${esc(n)}</div><div class="l">${l}</div></div>`;
function bots(){return `<div class="box wrap"><table><tr><th>User</th><th>File</th><th>Type</th><th>Since</th><th></th></tr>`+(D.running.map(r=>`<tr><td>${r.owner}</td><td>${esc(r.file)}</td><td>${esc(r.type)}</td><td>${esc(r.since)}</td><td><button class="a r" onclick='act({action:"stop_script",key:${JSON.stringify(r.key)}})'>Stop</button></td></tr>`).join('')||'<tr><td colspan=5>No scripts running</td></tr>')+`</table></div>`}
function render(){if(!D)return;const T={over:'Overview',bots:'Running',files:'Files',users:'Users',cast:'Broadcast',set:'Settings'};$('ttl').textContent=T[P];
$('st').textContent=(D.locked?'🔒 Locked':'✅ Active')+' • uptime '+D.uptime;let h='';
if(P=='over'){h=`<div class="grid">${card('Users',D.total_users)}${card('Running',D.running_now)}${card('Files',D.total_files)}${card('Banned',D.banned)}${card('Uploads',D.uploads)}${card('Runs',D.runs)}${card('RAM MB',D.ram_mb)}${card('CPU %',D.cpu)}</div>`+bots()}
if(P=='bots')h=bots();
if(P=='files')h=`<input placeholder="Search..." value="${esc(Q)}" oninput="Q=this.value;render()" style="margin-bottom:10px"><div class="box wrap"><table><tr><th>User</th><th>File</th><th>Type</th><th>Status</th><th></th></tr>`+(D.files_list.filter(f=>(f.name+f.owner).toLowerCase().includes(Q.toLowerCase())).map(f=>`<tr><td>${f.owner}</td><td>${esc(f.name)}</td><td>${esc(f.type)}</td><td>${f.on?'🟢':'⚪'}</td><td><a class="a" href="/admin/download/${f.owner}/${encodeURIComponent(f.name)}">⬇️</a></td></tr>`).join('')||'<tr><td colspan=5>No files</td></tr>')+`</table></div>`;
if(P=='users')h=`<input placeholder="User ID..." value="${esc(Q)}" oninput="Q=this.value;render()" style="margin-bottom:10px"><div class="box wrap"><table><tr><th>ID</th><th>Joined</th><th>Last</th><th>Files</th><th>Run</th><th></th></tr>`+(D.users.filter(u=>String(u.id).includes(Q)).map(u=>`<tr><td>${u.id}</td><td>${esc(u.joined)}</td><td>${esc(u.last)}</td><td>${u.files}</td><td>${u.running}</td><td>${u.banned?`<button class="a" onclick="act({action:'unban',user_id:${u.id}})">Unban</button>`:`<button class="a r" onclick="act({action:'ban',user_id:${u.id}})">Ban</button>`}</td></tr>`).join('')||'<tr><td colspan=6>No users</td></tr>')+`</table></div>`;
if(P=='cast')h=`<div class="box"><b>Broadcast</b><textarea id="bc" rows="5" style="margin:10px 0"></textarea><button class="a b" onclick="cast()">Send to All</button></div>`;
if(P=='set')h=`<div class="box"><button class="a b" onclick="act({action:'lock'})">🔒 Lock/Unlock</button> <button class="a r" onclick="if(confirm('Stop all?'))act({action:'stop_all'})">🛑 Stop All</button></div>`;
$('view').innerHTML=h}
function cast(){const t=$('bc').value.trim();if(!t)return;if(confirm('Send to all?')){act({action:'broadcast',text:t});$('bc').value=''}}
async function load(){try{D=await (await fetch('/admin/api')).json();render()}catch(e){$('st').textContent='Load error'}}
load();setInterval(load,15000);
</script></body></html>"""

LANDING_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Bot Host - Free Hosting</title>
<style>body{margin:0;font-family:system-ui,sans-serif;background:#070b12;color:#e6edf3;text-align:center;padding:60px 20px}
h1{font-size:36px;margin:0 0 12px}h1 span{color:#58a6ff}p{color:#9aa7b5;max-width:500px;margin:0 auto 24px}
a.btn{display:inline-block;background:#1f6feb;color:#fff;text-decoration:none;padding:14px 28px;border-radius:10px;font-weight:600;margin:5px}
a.s{background:#21262d;border:1px solid #30363d}</style></head><body>
<h1>🚀 Bot <span>Hosting</span></h1>
<p>Upload Python/JS/PHP/ZIP files. Run bots from Telegram. Free & unlimited.</p>
<a class="btn" href="https://t.me/""" + YOUR_USERNAME.replace("@", "") + """">Open Bot</a>
<a class="btn s" href="/admin">Admin Panel</a>
</body></html>"""

async def admin_page(request):
    if not _auth_ok(request):
        return _deny_auth()
    return web.Response(text=ADMIN_HTML, content_type="text/html")

async def landing_page(request):
    return web.Response(text=LANDING_HTML, content_type="text/html")

# ─── START WEB SERVER + BOT ─────────────────────────────────────
async def _start_web():
    app = web.Application(client_max_size=MAX_UPLOAD_BYTES)
    app.router.add_get("/", landing_page)
    app.router.add_get("/admin", admin_page)
    app.router.add_get("/admin/api", panel_api)
    app.router.add_post("/admin/action", panel_action)
    app.router.add_get("/admin/download/{uid}/{fname}", download_file)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logger.info(f"Web server on :{PORT}")

async def main():
    await _start_web()
    logger.info(f"Starting bot... admin={OWNER_ID}")
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Shutting down")