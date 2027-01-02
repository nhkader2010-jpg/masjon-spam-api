# ═══════════════════════════════════════════════════════════════
# main.py — MASJON TCP  |  TCP BOT
# © 2026 MASJON — All rights reserved
# ═══════════════════════════════════════════════════════════════

import asyncio
import datetime as _dt
import time
import sys
import os
import json
from cfonts import render
import signal
import builtins as _builtins

# خلي مخرجات الكونسول UTF-8 على ويندوز باش العربية والإيموجي يظهروا بلا أخطاء ترميز
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ── Quiet console: after the banner only important lines are shown ──
_raw_print = _builtins.print
_QUIET = False
_KEEP_PREFIXES = ("✅ ONLINE connected", "✅ CHAT connected", "✅ AuthClan", "[CLAN]", "❌", "⚠")


def _quiet_print(*args, **kwargs):
    if not _QUIET:
        return _raw_print(*args, **kwargs)
    text = " ".join(str(a) for a in args).lstrip()
    if text.startswith(_KEEP_PREFIXES):
        return _raw_print(*args, **kwargs)


_builtins.print = _quiet_print

import MASJON_core as login_engine
import random


# ═══════════════════════════════════════════════════════════════
#   ★ BOT CORE (moved from bot_core.py — all logic lives here) ★
# ═══════════════════════════════════════════════════════════════

# ═══════════════════════════════════════════════════════════════
# bot_core.py (1/3) — MASJON-Tᴄᴩ SUPER BOT
# © 2025 MASJON-Tᴄᴩ — All rights reserved
# ═══════════════════════════════════════════════════════════════

import asyncio, random, json, os, time, math, pickle
import aiohttp
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

from MASJON_xC4 import *
from MASJON_xP import JoinSq, OpenCh, MsqSq, ExitSq, PrOtO
from MASJON_byte import Encrypt_ID, encrypt_api
from Pb2 import DEcwHisPErMsG_pb2, sQ_pb2
import MASJON_music   # music / mic (voice) system
import MASJON_friends  # إضافة/حذف الأصدقاء من داخل اللعبة (للمالك فقط)
import MASJON_lag      # لاغ السكواد (حسابات لاغ تدخل وتخرج)
import MASJON_spamc    # أوامر السبام (صداقة + دعوات سكواد) عبر API خارجي
import MASJON_theme as TH

def _chat_log(msg):
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "MASJON_chat_log.txt"), "a", encoding="utf-8") as _f:
            _f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
    except Exception:
        pass


import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def get_random_color():
    return random.choice([
        "[FF0000]", "[00FF00]", "[0000FF]", "[FFFF00]",
        "[FF00FF]", "[00FFFF]", "[FF66CC]", "[FFD700]", "[FFFFFF]",
        "[FFA500]", "[800080]", "[00FF7F]", "[FF1493]",
        "[1E90FF]", "[ADFF2F]", "[DC143C]", "[4B0082]",
        "[7FFF00]", "[FF4500]", "[2E8B57]", "[00BFFF]",
        "[BA55D3]", "[FF69B4]", "[40E0D0]", "[7B68EE]",
        "[8B0000]", "[006400]", "[00008B]", "[2F4F4F]",
        "[191970]", "[800000]", "[008080]", "[ADD8E6]",
        "[90EE90]", "[FFB6C1]", "[E6E6FA]", "[FFFACD]",
        "[F0FFF0]", "[FFE4E1]", "[D8BFD8]", "[39FF14]",
        "[FE019A]", "[00F5FF]", "[BF00FF]", "[FF3131]",
        "[CCFF00]", "[FF10F0]", "[00FFEF]", "[C71585]",
        "[E0115F]", "[B57EDC]", "[FFBF00]", "[DE3163]",
        "[9FE2BF]", "[6495ED]", "[CCCCFF]", "[F4A460]",
        "[FA8072]", "[20B2AA]", "[87CEEB]", "[9370DB]",
        "[FF7F50]", "[6A5ACD]", "[3CB371]", "[A52A2A]",
        "[5F9EA0]", "[D2691E]", "[FF8C00]", "[9932CC]",
        "[8FBC8F]", "[E9967A]", "[00CED1]", "[9400D3]",
        "[FF00FF]", "[66CDAA]", "[000080]", "[BDB76B]",
        "[FFDEAD]", "[FAFAD2]", "[E0FFFF]", "[F5F5DC]",
        "[FF6347]", "[4682B4]", "[EE82EE]", "[9ACD32]",
        "[FFCC00]", "[FF3399]", "[33CCFF]", "[66FF66]",
        "[CC33FF]", "[FF6666]", "[00CC99]", "[3399FF]"
    ])


h1_color = get_random_color()
h2_color = get_random_color()
h3_color = get_random_color()
h4_color = get_random_color()


# ═══════════════════════════════════════════════════════════════
# GLOBALS
# ═══════════════════════════════════════════════════════════════

online_writer = None
whisper_writer = None
OWNER_UID = "8072464210"          # المالك الوحيد للأوامر الحساسة (/on /off /lag /spam ...)
BOT_BIO_TEXT = "[FFD166]Instagram : [22D3EE]@g10_.4"   # البايو تاع حساب البوت في اللعبة (بالألوان)
_last_online_err = None   # (كود الخطأ، وقت الاستلام) — آخر خطأ في ردود أونلاين 05
_last_squad_accept = (None, None, 0.0)   # آخر دعوة سكواد قبلناها (owner, code, وقت) — منع تكرارها
_TEAM_LOCK = None                        # قفل باش ما يتخلطوش سكواد 5 و/6 في نفس الوقت
spam_running = False
bot_uid = None
ToKen = None
region = None
# ═══════════════════════════════════════════════════════════════
# ADMIN CONFIG — set 2-3 admin UIDs + gender here
# gender "male" -> bot says "Sir", "female" -> bot says "Madam"
# empty ("") slots are ignored; fill in a UID when needed
# ═══════════════════════════════════════════════════════════════
ADMIN_LIST = [
    ("8072464210", "male"),    # ⚠️ المالك (الأدمنز الآخرين كيتزادو بـ/addadmin)
]
ADMIN_UIDS = {u: g for u, g in ADMIN_LIST if u}

admin_uid = next(iter(ADMIN_UIDS), "8072464210")   # main admin/owner (for legacy code)


def is_admin_uid(check_uid):
    # كل الأدمنز (المالك + اللي مضافين بـ/addadmin) من نفس القائمة باش الحذف يخدم 100%
    return is_bot_admin(check_uid)


def admin_honorific(check_uid):
    gender = ADMIN_UIDS.get(str(check_uid).strip(), "male")
    return "أستاذتي" if gender == "female" else "أستاذي"


# ── أدمنز البوت (يضيفهم المالك بأمر /addadmin) — يستعملون السبام واللاغ فقط ──
BOT_ADMIN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "MASJON_admins.json")


def _load_bot_admins():
    out = set()
    had_file = os.path.exists(BOT_ADMIN_FILE)
    try:
        if had_file:
            with open(BOT_ADMIN_FILE, "r", encoding="utf-8") as _f:
                data = json.load(_f)
            items = data.get("admins") if isinstance(data, dict) else data
            if isinstance(items, list):
                for it in items:
                    u = str(it.get("uid") if isinstance(it, dict) else it).strip()
                    if u.isdigit() and u != OWNER_UID:
                        out.add(u)
    except Exception as e:
        _chat_log(f"admins load error: {e!r}")
    # بذرة اختيارية من متغير البيئة غير إلا ما كان الملف ما زال ما تخلقش (باش الحذف يبقى دائم)
    if not had_file:
        env_raw = os.environ.get("MASJON_BOT_ADMINS") or os.environ.get("BOT_ADMIN_UIDS") or ""
        for part in env_raw.replace(";", ",").replace(" ", ",").split(","):
            u = part.strip()
            if u.isdigit() and u != OWNER_UID:
                out.add(u)
    return out


BOT_ADMINS = _load_bot_admins()


def _save_bot_admins():
    path = BOT_ADMIN_FILE + ".tmp"
    with open(path, "w", encoding="utf-8") as _f:
        json.dump({"admins": sorted(BOT_ADMINS)}, _f, ensure_ascii=False, indent=2)
        _f.flush()
        try:
            os.fsync(_f.fileno())
        except Exception:
            pass
    os.replace(path, BOT_ADMIN_FILE)


def is_owner_uid(check_uid):
    return str(check_uid).strip() == OWNER_UID


def is_bot_admin(check_uid):
    u = str(check_uid).strip()
    return u == OWNER_UID or u in BOT_ADMINS

pending_ghost_future = None
ghost_team_id = None
ghost_squad_code = None

ban_task = None
ban_running = False
ban_targets = set()
freeze_running = False
freeze_task = None
fast_spam_running = False
fast_spam_task = None
custom_spam_running = False
custom_spam_task = None
msg_spam_running = False
msg_spam_task = None
mg_spam_task = None
reject_spam_running = False
reject_spam_task = None
bot_enabled = True

# ═══════════════════════════════════════════════════════════════
# اللغة: البوت يرد دائماً بالعربية
# ═══════════════════════════════════════════════════════════════
BOT_LANG = "ar"


def set_bot_lang(region):
    global BOT_LANG
    BOT_LANG = "ar"  # البوت يرد دائماً بالعربية


def L(bn_text, en_text):
    """يرجع النص العربي (البوت عربي دائماً)."""
    return bn_text


BOT_UID_FOR_HI = None
BOT_PW_FOR_HI  = None

CACHE_FILE      = "status_cache.pkl"
CACHE_TIMEOUT   = 30
_private_cooldown = {}   # cooldown رد تلقائي على الرسائل الخاصة (uid -> آخر وقت)
_private_echo_waiters = {}   # انتظار صدى الرسائل الخاصة من الخادم (uid -> [Event,...])
_private_format = {}         # أي صيغة قبلها الخادم لكل لاعب: 'jxe' ولا 'legacy'
_squad_chat_room = None      # آخر غرفة شات سكواد دخلها البوت
_squad_chat_owner = None     # uid قائد السكواد الحالي (chat_id تاع غرفة الشات)
_bot_echo_ts = {}            # وقت آخر صدى لرسالة البوت حسب chat_id (باش نتحققو من التسليم)
_chat_last_activity_ts = 0.0 # وقت آخر نشاط شات حقيقي (0x12) — لإعادة الاتصال وقت الخمول
_chat_last_connect_ts = 0.0  # وقت آخر اتصال ناجح بسيرفر الشات
_chat_conn_gen = 0           # رقم جيل اتصال الشات (يزيد عند كل اتصال جديد)
_chat_refresh_task = None    # مهمة إعادة التوصيل الدورية لسوكيت الشات
CHAT_REFRESH_INTERVAL = 300.0   # نعاودو نفتحو سوكيت الشات كل 5 دقائق وقت الخمول (يمنع تعطّل الاستقبال)
CHAT_REFRESH_IDLE_GAP = 12.0    # ما نعاودوش الاتصال إلا إذا كان الشات خامل منذ 12 ثانية

_clan_msg_key = None
_clan_msg_iv = None
_clan_msg_bot_uid = None
_clan_msg_clan_id = None
_clan_message_task = None

BADGE_VALUES = {
    "s1": 1048576,
    "s2": 32768,
    "s3": 2048,
    "s4": 64,
    "s5": 262144
}
BADGE_REQUESTS = 5
PACKET_DELAY_ULTRA_FAST = 0.1


# ═══════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════

def get_random_avatar():
    avatar_list = [
        902050001, 902050002, 902050003, 902039016, 902050004,
        902047011, 902047010, 902049015, 902050006, 902049020
    ]
    return random.choice(avatar_list)


def get_random_sticker():
    sticker_packs = [
        ("1200000001", 1, 24),
        ("1200000004", 1, 15),
        ("1200000002", 1, 13),
    ]
    pack_id, start, end = random.choice(sticker_packs)
    sticker_no = random.randint(start, end)
    return f"[1={pack_id}-{sticker_no}]"


async def encrypt_packet(packet_hex, key, iv):
    cipher = AES.new(key, AES.MODE_CBC, iv)
    packet_bytes = bytes.fromhex(packet_hex)
    padded_packet = pad(packet_bytes, AES.block_size)
    return cipher.encrypt(padded_packet).hex()


# ═══════════════════════════════════════════════════════════════
# AUTH TOKEN BUILDERS
# ═══════════════════════════════════════════════════════════════

def _ob56_suffix(region):
    reg = str(region or 'BD').upper()
    return '19' if reg in ('ID', 'BD') else '14' if reg == 'IND' else '15'


def _to_bytes_key(v):
    if isinstance(v, str):
        try:
            return bytes.fromhex(v)
        except Exception:
            return v.encode()
    return v


def build_ob55_online_auth(account_uid, token, kts, key, iv, region='BD'):
    """OB56 online-server login packet (73xx + uid + ts + 0000 + ts + len + enc)."""
    K, V = _to_bytes_key(key), _to_bytes_key(iv)
    enc_token = AES.new(K, AES.MODE_CBC, V).encrypt(pad(token.encode("utf-8"), 16))
    uid_hex = f"{int(account_uid):016x}"
    ts_hex = f"{int(kts):08x}"
    enc_len = f"{len(enc_token):08x}"
    pkt = bytes.fromhex(f"73{_ob56_suffix(region)}{uid_hex}{ts_hex}00000000{ts_hex}{enc_len}{enc_token.hex()}")
    return pkt, enc_token


def create_auth_token_chat(account_id, jwt_token, timestamp, key, iv, region='BD'):
    """OB56 chat-server login packet (92xx + uid + ts + len + enc), returns a hex string."""
    try:
        K, V = _to_bytes_key(key), _to_bytes_key(iv)
        ct = AES.new(K, AES.MODE_CBC, V).encrypt(pad(jwt_token.encode('utf-8'), AES.block_size))
        uid_hex = f"{int(account_id):016x}"
        ts_hex = f"{int(timestamp):08x}"
        len_hex = f"{len(ct):08x}"
        return f"92{_ob56_suffix(region)}{uid_hex}{ts_hex}{len_hex}{ct.hex()}"
    except Exception as e:
        print(f"[AUTH TOKEN ERROR] {e}")
        return None


async def _keepalive_loop(writer, reg, interval):
    """Regular 'I am alive' signal — without it the server drops the connection (the bot goes offline)."""
    ka = bytes.fromhex('02' + _ob56_suffix(reg))
    try:
        while True:
            if writer is None or writer.is_closing():
                return
            writer.write(ka)
            await writer.drain()
            await asyncio.sleep(interval)
    except asyncio.CancelledError:
        return
    except Exception:
        return


async def cHTypE(H):
    if not H:
        return 'Squid'
    elif H == 1:
        return 'CLan'
    elif H == 2:
        return 'PrivaTe'


async def DecodeWhisperMessage(hex_packet):
    packet = bytes.fromhex(hex_packet)
    proto = DEcwHisPErMsG_pb2.DecodeWhisper()
    proto.ParseFromString(packet)
    return proto


async def GeTSQDaTa(D):
    try:
        return D['5']['data']['1']['data'], D['5']['data']['17']['data'], D['5']['data']['31']['data']
    except KeyError:
        return None, None, None


# ═══════════════════════════════════════════════════════════════
# PACKET BUILDERS
# ═══════════════════════════════════════════════════════════════

async def NewClanChatPacket(message_text, key, iv, clan_id=3102281341):
    fields = {
        1: 16801068917, 2: 18, 4: 1,
        5: {
            1: 16801068917, 2: clan_id, 3: 1, 4: 'MASJON-Tᴄᴩ',
            5: 1785944381, 7: 6,
            9: {
                1: message_text, 4: 301, 8: '♧MASJON-Tᴄᴩ♧', 13: '',
                14: {1: 16801068917},
                18: {1: 16801068917, 3: 1, 4: ''}
            },
            10: 'ar', 13: {2: 1, 3: 1}, 14: '',
            16: int(time.time() * 1000)
        }
    }
    return await GeneRaTePk((await CrEaTe_ProTo(fields)).hex(), '0515', key, iv)


async def AuthClan(clan_id, clan_compiled_data, key, iv):
    if isinstance(clan_compiled_data, str):
        try:
            clan_compiled_data = clan_compiled_data.encode(
                'latin-1', errors='surrogateescape'
            )
        except Exception:
            clan_compiled_data = clan_compiled_data.encode(
                'utf-8', errors='surrogateescape'
            )
    fields = {1: 3, 2: {1: int(clan_id), 2: 1, 4: clan_compiled_data}}
    return await GeneRaTePk((await CrEaTe_ProTo(fields)).hex(), '1201', key, iv)


async def SEndMsG(H, message, Uid, chat_id, key, iv):
    TypE = await cHTypE(H)
    if TypE == 'Squid':
        return await xSEndMsgsQ(message, chat_id, key, iv, region or "BD")
    elif TypE == 'CLan':
        try:
            return await xSEndMsg(message, 1, chat_id, chat_id, key, iv)
        except Exception as e:
            print(f"Guild old packet error, fallback: {e}")
            return await NewClanChatPacket(message, key, iv, chat_id)
    elif TypE == 'PrivaTe':
        return await xSEndPrivate(message, Uid, key, iv, region or "BD")


async def SEndPacKeT(OnLinE, ChaT, TypE, PacKeT):
    global _chat_last_activity_ts
    if TypE == 'ChaT' and ChaT:
        if whisper_writer is None or not PacKeT:
            return
        whisper_writer.write(PacKeT); await whisper_writer.drain()
        _chat_last_activity_ts = time.time()
    elif TypE == 'OnLine':
        if online_writer is None or not PacKeT:
            return
        online_writer.write(PacKeT); await online_writer.drain()


# أقصى حجم لرسالة واحدة في شات Free Fire (بالبايت UTF-8). اللي أطول من هذا اللعبة ترفضه
# وما يبانش في الشات (لهذا كانت قائمة /music والترحيب ما يظهروش).
CHAT_MAX_BYTES = 480
CHAT_CHUNK_DELAY = 0.20


def _split_chat_message(text, max_bytes=None):
    """نقسّمو رسالة طويلة لعدة رسائل قصيرة (سطر سطر) باش اللعبة ما ترفضهاش."""
    limit = max_bytes or CHAT_MAX_BYTES
    text = str(text or "")
    if len(text.encode("utf-8")) <= limit:
        return [text]
    chunks, cur = [], ""

    def _flush():
        nonlocal cur
        if cur:
            chunks.append(cur)
            cur = ""

    for line in text.split("\n"):
        if len(line.encode("utf-8")) > limit:
            _flush()
            part = ""
            for ch in line:
                if part and len((part + ch).encode("utf-8")) > limit:
                    chunks.append(part)
                    part = ""
                part += ch
            if part:
                cur = part
            continue
        cand = f"{cur}\n{line}" if cur else line
        if len(cand.encode("utf-8")) > limit:
            _flush()
            cur = line
        else:
            cur = cand
    _flush()
    return [c for c in chunks if c.strip()] or [text[:limit]]


async def safe_send_message(chat_type, message, uid, chat_id, key, iv, max_retries=3):
    chunks = _split_chat_message(message)
    ok_all = True
    for idx, chunk in enumerate(chunks):
        sent = False
        for attempt in range(max_retries):
            try:
                if str(chat_type) == '2' and str(uid) != str(bot_uid):
                    target = str(uid)
                    fmt = _private_format.get(target, 'jxe')
                    if fmt == 'legacy':
                        packet = await xSEndPrivateLegacy(chunk, uid, key, iv, region or 'BD')
                        if packet:
                            await SEndPacKeT(whisper_writer, online_writer, 'ChaT', packet)
                            sent = True
                            break
                    else:
                        ev = asyncio.Event()
                        _private_echo_waiters.setdefault(target, []).append(ev)
                        packet = await SEndMsG(chat_type, chunk, uid, chat_id, key, iv)
                        if packet:
                            await SEndPacKeT(whisper_writer, online_writer, 'ChaT', packet)
                            try:
                                await asyncio.wait_for(ev.wait(), timeout=0.8)
                                sent = True
                                break
                            except asyncio.TimeoutError:
                                try:
                                    _private_echo_waiters.get(target, []).remove(ev)
                                except Exception:
                                    pass
                                _chat_log(f"private no echo (jxe) -> legacy fallback target={uid}")
                                _private_format[target] = 'legacy'
                                packet = await xSEndPrivateLegacy(chunk, uid, key, iv, region or 'BD')
                                if packet:
                                    await SEndPacKeT(whisper_writer, online_writer, 'ChaT', packet)
                                    sent = True
                                    break
                        else:
                            try:
                                _private_echo_waiters.get(target, []).remove(ev)
                            except Exception:
                                pass
                else:
                    packet = await SEndMsG(chat_type, chunk, uid, chat_id, key, iv)
                    if packet:
                        await SEndPacKeT(whisper_writer, online_writer, 'ChaT', packet)
                        sent = True
                        break
            except Exception as e:
                print(f"❌ Send fail (attempt {attempt+1}): {e}")
            if attempt < max_retries - 1:
                await asyncio.sleep(0.25)
        if not sent:
            ok_all = False
        if idx < len(chunks) - 1:
            await asyncio.sleep(CHAT_CHUNK_DELAY)
    return ok_all


# ═══════════════════════════════════════════════════════════════
# WELCOME (Fixed Boxes)
# ═══════════════════════════════════════════════════════════════

HELP_DELAY = 0.05
WELCOME_DELAY = 0.4
WELCOME_COOLDOWN = 1800

WELCOME_TEXT = TH.msg(
    TH.title("MASJON", icon="👑"),
    TH.section("مرحباً بيك", icon="✨", color=TH.CYAN),
    TH.ok("أهلاً وسهلاً بيك في بوت MASJON!"),
    "",
    TH.section("المميزات", icon="⭐", color=TH.VIOLET),
    TH.bullet("الذكاء الاصطناعي 🤖"),
    TH.bullet("أوامر التسلية والمرح 🎭"),
    TH.bullet("تحميل وتشغيل الأغاني 🎵"),
    TH.bullet("رد سريع ⚡"),
    "",
    TH.item("/help", "باش تشوف كامل الأوامر"),
    "",
    TH.section("التواصل معايا", icon="📞", color=TH.PINK),
    TH.bullet(f"إنستغرام: [22D3EE]@g10_.4", mark="◆", mark_color=TH.PINK),
    TH.bullet(f"تيك توك: [22D3EE]@g10_.4f", mark="◆", mark_color=TH.PINK),
    TH.bullet(f"تيليغرام: [22D3EE]@l2_dc", mark="◆", mark_color=TH.PINK),
    TH.footer(TH.CYAN, 18),
    f"[B][C]{TH.GOLD}★ [F8FAFC]MASJON-TCP [FFD166]★",
    f"[B][C]{TH.MUTED}سريع • آمن • ذكي",
    TH.footer(TH.CYAN, 18),
)

CLAN_WELCOME_TEXT = TH.msg(
    TH.title("MASJON-TCP", icon="👑"),
    TH.section("مرحباً بيك", icon="✨", color=TH.CYAN),
    TH.ok("أهلاً وسهلاً بيك في بوت MASJON!"),
    "",
    TH.section("المميزات", icon="⭐", color=TH.VIOLET),
    TH.bullet("أوامر التسلية والمرح 🎭"),
    TH.bullet("أدوات مفيدة 🛠️"),
    TH.bullet("تشغيل الأغاني 🎵"),
    TH.bullet("رد سريع ⚡"),
    "",
    TH.item("/help", "باش تشوف كامل الأوامر"),
    "",
    TH.footer(TH.CYAN, 18),
    f"[B][C]{TH.GOLD}★ [F8FAFC]MASJON-TCP [FFD166]★",
    f"[B][C]{TH.MUTED}سريع • آمن • ذكي",
    TH.footer(TH.CYAN, 18),
)
WELCOMED = {}


async def send_welcome(chat_code, key, iv, delay=None, dedup_key=None):
    now = time.time()
    dk = dedup_key if dedup_key is not None else chat_code
    last = WELCOMED.get(dk)
    if last and now - last < WELCOME_COOLDOWN:
        return
    WELCOMED[dk] = now
    await asyncio.sleep(WELCOME_DELAY if delay is None else delay)
    await safe_send_message(0, WELCOME_TEXT, None, chat_code, key, iv)


def _force_chat_reconnect(reason=""):
    """نغلق سوكيت الشات الحالي؛ TcPChaT يعاود يتصل ويتصلح الاستقبال تلقائياً."""
    w = whisper_writer
    if w is not None:
        try:
            _chat_log(f"chat reconnect requested: {reason}")
            w.close()
        except Exception:
            pass


async def _squad_chat_reauth(owner_uid, chat_code, key, iv, reason="", tries=3):
    """إعادة auth غرفة السكواد الحالية بعد إعادة اتصال الشات (بلا ترحيب جديد)."""
    await asyncio.sleep(0.3)
    for _att in range(1, tries + 1):
        if str(_squad_chat_room) != str(chat_code):
            return
        try:
            INV = await AutH_Chat(3, owner_uid, chat_code, key, iv)
            await SEndPacKeT(whisper_writer, online_writer, 'ChaT', INV)
            _chat_log(f"squad chat re-auth sent chat_id={owner_uid} room={chat_code} try={_att} ({reason})")
        except Exception as _ae:
            _chat_log(f"squad chat re-auth error try={_att}: {_ae!r}")
            return
        await asyncio.sleep(0.45)


async def _chat_refresh_loop():
    """إعادة توصيل دورية لسوكيت الشات وقت الخمول: السيرفر كيوقف توزيع رسائل الغرفة
    على اتصال طويل العمر (كيبقى يبعث ACK بلا ما توصل الرسائل). Refresh كل 5 دقائق يمنعها."""
    while True:
        await asyncio.sleep(20)
        try:
            w = whisper_writer
            if w is None or w.is_closing():
                continue
            now = time.time()
            if (now - _chat_last_connect_ts) < CHAT_REFRESH_INTERVAL:
                continue
            if (now - _chat_last_activity_ts) < CHAT_REFRESH_IDLE_GAP:
                continue
            _force_chat_reconnect(f"periodic refresh age={int(now - _chat_last_connect_ts)}s")
            # نستنى باش TcPChaT يعاود يتصل ويعاود auth الغرفة الحالية
            await asyncio.sleep(4.0)
        except asyncio.CancelledError:
            return
        except Exception as _e:
            try:
                _chat_log(f"chat refresh loop err: {_e!r}")
            except Exception:
                pass


async def _squad_welcome_verify(owner_uid, chat_code, key, iv, t0, _round=0):
    """إذا الترحيب ما رجعش صدى: نعاودو اتصال الشات + auth + نبعثو الترحيب مرة أخرى."""
    try:
        await asyncio.sleep(2.4)
        if str(_squad_chat_room) != str(chat_code):
            return
        if _bot_echo_ts.get(str(chat_code), 0.0) >= t0:
            return
        if _round >= 2:
            _chat_log(f"squad welcome echo still missing room={chat_code} after {_round} retries")
            return
        _chat_log(f"squad welcome echo missing room={chat_code} -> reconnect chat & resend (round {_round + 1})")
        _gen0 = _chat_conn_gen
        _force_chat_reconnect(f"no welcome echo room={chat_code}")
        _t_wait = time.time()
        while time.time() - _t_wait < 4.0 and _chat_conn_gen == _gen0:
            await asyncio.sleep(0.1)
        await asyncio.sleep(1.0)
        if str(_squad_chat_room) != str(chat_code):
            return
        try:
            inv = await AutH_Chat(3, owner_uid, chat_code, key, iv)
            await SEndPacKeT(whisper_writer, online_writer, 'ChaT', inv)
            _chat_log(f"squad chat auth retry room={chat_code}")
        except Exception as _e:
            _chat_log(f"squad chat auth retry err: {_e!r}")
        await asyncio.sleep(0.5)
        _t1 = time.time()
        WELCOMED.pop(chat_code, None)
        await send_welcome(owner_uid, key, iv, delay=0.0, dedup_key=chat_code)
        asyncio.create_task(_squad_welcome_verify(owner_uid, chat_code, key, iv, _t1, _round + 1))
    except Exception as _e:
        _chat_log(f"squad welcome verify err: {_e!r}")


async def _squad_chat_join(owner_uid, chat_code, key, iv, old_room=None):
    """دخول شات السكواد: خروج من الغرفة القديمة + auth متكرر + ترحيب مع تحقق."""
    global _squad_chat_room, _squad_chat_owner
    _squad_chat_room = chat_code
    _squad_chat_owner = owner_uid
    if old_room and str(old_room) != str(chat_code):
        try:
            lv = await leave_channel_req(old_room, 3, key, iv)
            await SEndPacKeT(whisper_writer, online_writer, 'ChaT', lv)
            _chat_log(f"squad chat left old room={old_room}")
        except Exception as _e:
            _chat_log(f"squad chat leave old err: {_e!r}")
    for _att in (1, 2, 3):
        await asyncio.sleep(0.35 if _att == 1 else 0.45)
        try:
            INV_JOIN = await AutH_Chat(3, owner_uid, chat_code, key, iv)
            await SEndPacKeT(whisper_writer, online_writer, 'ChaT', INV_JOIN)
            _chat_log(f"squad chat auth sent chat_id={owner_uid} room={chat_code} try={_att} len={len(INV_JOIN) if INV_JOIN else 0}")
        except Exception as _ae:
            _chat_log(f"squad chat auth error try={_att}: {_ae!r}")
    await asyncio.sleep(0.25)
    _t0 = time.time()
    asyncio.create_task(send_welcome(owner_uid, key, iv, dedup_key=chat_code))
    asyncio.create_task(_squad_welcome_verify(owner_uid, chat_code, key, iv, _t0))


# ═══════════════════════════════════════════════════════════════
# ⭐ CLAN AUTO MESSAGE ⭐
# ═══════════════════════════════════════════════════════════════

async def clan_message_loop():
    global _clan_msg_key, _clan_msg_iv, _clan_msg_bot_uid, _clan_msg_clan_id
    try:
        await asyncio.sleep(5)
        if _clan_msg_clan_id and _clan_msg_clan_id > 0 and _clan_msg_key and _clan_msg_iv:
            clan_msg = CLAN_WELCOME_TEXT
            await safe_send_message(1, clan_msg, _clan_msg_bot_uid, _clan_msg_clan_id, _clan_msg_key, _clan_msg_iv)
            print(f"[CLAN] Startup message sent to clan {_clan_msg_clan_id}")

        while True:
            await asyncio.sleep(18000)  # 5 hours
            if _clan_msg_clan_id and _clan_msg_clan_id > 0 and _clan_msg_key and _clan_msg_iv:
                clan_msg = CLAN_WELCOME_TEXT
                await safe_send_message(1, clan_msg, _clan_msg_bot_uid, _clan_msg_clan_id, _clan_msg_key, _clan_msg_iv)
                print(f"[CLAN] 5-hour message sent to clan {_clan_msg_clan_id}")
    except asyncio.CancelledError:
        print("[CLAN] Message loop cancelled")
    except Exception as e:
        print(f"[CLAN] Message loop error: {e}")


# ═══════════════════════════════════════════════════════════════
# BANNER FUNCTIONS
# ═══════════════════════════════════════════════════════════════


async def DEVIL(client_id, key, iv):
    banner_text = f"""   
.
.
.
[B][C][FFD166]★ بوت M A S J O N ★
[B][C][A78BFA]━━━━━━━━━━━━━━━━━━━━━━━━━━
[B][C][F8FAFC]مرحباً بيك في
[B][C][FFD166]عالم M A S J O N
[B][C][A78BFA]━━━━━━━━━━━━━━━━━━━━━━━━━━
[B][C][F8FAFC]نتمناو ليك وقت زين
[B][C][A78BFA]━━━━━━━━━━━━━━━━━━━━━━━━━━
[B][C][38BDF8]من صنع M A S J O N
[B][C][A78BFA]━━━━━━━━━━━━━━━━━━━━━━━━━━
[B][C][F8FAFC]تابعنا على تيك توك
[B][C][22D3EE]@g10_.4f
[B][C][A78BFA]━━━━━━━━━━━━━━━━━━━━━━━━━━
[B][C][FBBF24]بقى معانا واستمتع
[B][C][FFD166]مع عائلة M A S J O N
        """
    fields = {
        1: 5,
        2: {1: int(client_id), 2: 1, 3: int(client_id), 4: banner_text}
    }
    packet = await CrEaTe_ProTo(fields)
    packet_hex = packet.hex()
    encrypted_packet = await EnC_PacKeT(packet_hex, key, iv)
    header_length = len(encrypted_packet) // 2
    header_length_final = await DecodE_HeX(header_length)
    if len(header_length_final) == 2:
        final_packet = "0515000000" + header_length_final + encrypted_packet
    elif len(header_length_final) == 3:
        final_packet = "051500000" + header_length_final + encrypted_packet
    elif len(header_length_final) == 4:
        final_packet = "05150000" + header_length_final + encrypted_packet
    elif len(header_length_final) == 5:
        final_packet = "0515000" + header_length_final + encrypted_packet
    else:
        final_packet = "0515000000" + header_length_final + encrypted_packet
    return bytes.fromhex(final_packet)


async def DEVIL1(client_id, key, iv):
    gay_text = f"""   
.
.
.
[B][C][FFD166]★ بوت M A S J O N ★
[B][C][A78BFA]━━━━━━━━━━━━━━━━━━━━━━━━━━
[B][C][F8FAFC]مرحباً بيك في
[B][C][FFD166]عالم M A S J O N
[B][C][A78BFA]━━━━━━━━━━━━━━━━━━━━━━━━━━
[B][C][F8FAFC]نتمناو ليك وقت زين
[B][C][A78BFA]━━━━━━━━━━━━━━━━━━━━━━━━━━
[B][C][38BDF8]من صنع M A S J O N
[B][C][A78BFA]━━━━━━━━━━━━━━━━━━━━━━━━━━
[B][C][F8FAFC]تابعنا على تيك توك
[B][C][22D3EE]@g10_.4f
[B][C][A78BFA]━━━━━━━━━━━━━━━━━━━━━━━━━━
[B][C][FBBF24]بقى معانا واستمتع
[B][C][FFD166]مع عائلة M A S J O N
        """
    fields = {1: int(client_id), 2: 5, 4: 50, 5: {1: int(client_id), 2: gay_text}}
    packet = await CrEaTe_ProTo(fields)
    packet_hex = packet.hex()
    encrypted_packet = await EnC_PacKeT(packet_hex, key, iv)
    header_length = len(encrypted_packet) // 2
    header_length_final = await DecodE_HeX(header_length)
    if len(header_length_final) == 2:
        final_packet = "0515000000" + header_length_final + encrypted_packet
    elif len(header_length_final) == 3:
        final_packet = "051500000" + header_length_final + encrypted_packet
    elif len(header_length_final) == 4:
        final_packet = "05150000" + header_length_final + encrypted_packet
    elif len(header_length_final) == 5:
        final_packet = "0515000" + header_length_final + encrypted_packet
    else:
        final_packet = "0515000000" + header_length_final + encrypted_packet
    return bytes.fromhex(final_packet)


# ═══════════════════════════════════════════════════════════════
# bot_core.py (2/3) — MASJON-Tᴄᴩ SUPER BOT
# © 2025 MASJON-Tᴄᴩ — All rights reserved
# ═══════════════════════════════════════════════════════════════

# ═══════════════════════════════════════════════════════════════
# BADGE COMMAND FUNCTIONS
# ═══════════════════════════════════════════════════════════════

async def request_join_with_badge(target_uid, badge_value, key, iv, region):
    fields = {
        1: 33,
        2: {
            1: int(target_uid),
            2: region.upper(),
            3: 1,
            4: 1,
            5: bytes([1, 7, 9, 10, 11, 18, 25, 26, 32]),
            6: "iG:[C][B][FFD166] MASJON-Tᴄᴩ",
            7: 330,
            8: 1000,
            10: region.upper(),
            11: bytes([49, 97, 99, 52, 98, 56, 48, 101, 99, 102, 48, 52, 55, 56, 97, 52, 52, 50, 48, 51, 98, 102, 56, 102, 97, 99, 54, 49, 50, 48, 102, 53]),
            12: 1,
            13: int(target_uid),
            14: {
                1: 2203434355,
                2: 8,
                3: "\u0010\u0015\b\n\u000b\u0013\f\u000f\u0011\u0004\u0007\u0002\u0003\r\u000e\u0012\u0001\u0005\u0006"
            },
            16: 1,
            17: 1,
            18: 312,
            19: 46,
            23: bytes([16, 1, 24, 1]),
            24: int(get_random_avatar()),
            26: "",
            28: "",
            31: {
                1: 1,
                2: int(badge_value)
            },
            32: int(badge_value),
            34: {
                1: int(target_uid),
                2: 8,
                3: bytes([15, 6, 21, 8, 10, 11, 19, 12, 17, 4, 14, 20, 7, 2, 1, 5, 16, 3, 13, 18])
            }
        },
        10: "en",
        13: {
            2: 1,
            3: 1
        }
    }
    packet = (await CrEaTe_ProTo(fields)).hex()
    packet_type = "05" + region_suffix(region)
    return await GeneRaTePk(packet, packet_type, key, iv)


# ═══════════════════════════════════════════════════════════════
# FULL PACKET BUILDERS
# ═══════════════════════════════════════════════════════════════


async def SKANHAIYAAccepted(uid, code, K, V, region):
    fields = {
        1: 4,
        2: {
            1: int(uid), 3: int(uid),
            4: "rYUW\u0017\t\u0007NR\u000f\u0005\u0004\\W\u0002\u000fV\u0004TPQ\u0003\u000f\u0005\u0004]\u0005\u000b\u0000\u0002W\u0005\r\nVY\u0004\u0007\u0007\u0007\u0017\u0001\bNQ\fS\u0005\u000e\u0006\f\u0005\rT\u0002\r\u0000TS\u0007U\u0004X\u0006RY\u0005\u0003\u0003SW\u0000\u000eQ\u0000^\u0014\u0003\u0004JXS\u000f\u0000g{gqfePblEZJp{_xU\bmQW\f\u0007\u000f\u0015\u0007H\\U^CHXh@Ax`\u000f~\rPN~Nz\\\u001fr_ckPU\u000b\u0015\u0005\u0003Ekfp\u007fcY\u0001nWV\u0002\u0005azE~N\u0007HTg\u0007w}@\u0002{\t\u0013\u0001NeNP]DUf|]ugINs{\u0001\\rAgB_\u0004fA]\u0004\r\u001a\u0000HpOv\\\u0005|gS\u0019\\A\u007fWW\u0003\u007fTqFGi\u0004Qr\u0019dW\u0004\u0011\rD\u0002yeZ]A\u0016a\u0007Ungeg\u0007E\\P\u001b\u000b\u0004\u0005dd\ff\r\u000f\u0017\t\u000fNRyZd\u0012tZ\fe\u0007AGv\u007fw]{P\u001c\u007f\u000ff\u0005ZJK\u0004\u0005\u0014\u0001Jgq\u001frymsB\u0001\u000fd`\u001bj~[}\u0004SDZ|IxKB\u0000\n\u0011\u0002J^`tjYN\u0007WQdE[PQ\u0002_{VP`S\t\u007f\u001dP\n\u000f\u000f\u0015\u0004\u0004L{V\u0003@yP[rgJ{Hpk\u0001\u000bw\u0001Agt_\u0003HxPc\u000b\u0017\u0005E`y\ngWoy\u0006S{A\u001b``Y\u0002Xzw}dDWOKsg\t\u0013\u000eNf\u000e\\`\u0005AwJc\u0003BM\u0001^\u0000R\u0002Qoh]tbS~`G\r\u001a\u0004HibAQ\u000f^XNt~kDUWaeaNqcLQ]Py[G\u0004",
            8: 1,
            9: {
                1: "08FBA33CFF105FDD02030A01111100000003000100020000B687046B0D6D2083467625141101030175a63c900e748c3f6a311e04000000ff00040202cacfa16d",
                2: 197,
                3: "735154531406054a035305025a0e50560f5100040250020f5e0401520653000303505e0d520302501500064d705548424e1f051a001e12040a441d45677f5a56477574565e4f6274451d585849005a4f456d5b64670c1400496d017842740c670100040069536e72586c02016e657e566b524403081500044d0d515b637f757c19095c7c510b00417f565e5e066f5b584d6e02400a160e4d58496d0177400e750763605c575d0f7d5f475e5f4c407f4b60534b0b140549751e66407a4860726e44400e6103557e515c646f43577106077b60051b0f4b4e474e58457e4f615c01406000051e0361516e7b67614e040102540c1609004a0e40730f62517f446a135179507e706850547f7e7a67795553597c0a1206445b456640046265725c4d505d446d50737b7c42035970486370645e0b12034d506f5c7a1c554f574b0e765a0f0a7364505203477569456c6c420f0a1604014b647149136c186f795f5d78755e550e7842545e53747b08705f7f5d0a14004a08666b5a5b5f00045c7f5e584d72584262705f56055c61475564790515004b76514178587f52797a0f077a070953507d7f4d784f794f667b4256081b0e4a75627d4778417a06717574747c4c78557b4b7a0a697f0e714573600a",
                4: "{Y_R", 6: 13, 7: "1c6f017306741513", 8: "2.126.22", 9: 2, 10: 1,
                11: "036262535136784d584e38742b416456324b796f566c6537392f763672324d4773683377706379634f6b6b6f7447397934523930517432797246474c464c624c777a7747344d4d5257623146756d2b6556777a62597736743973492b787059612f55596e43465a59485235713348705830306c485a6f3632565145574e7145705866414c38734a754646575247386d376f5444566a4c484c576e714c52576f4e653236437a734c346a4144482b71694b55384d71476c5936546669544863716c487a345568463869396a365233366d49774b71746c36714f797568513854367945714b69742f45466d2b3636634b787649304f384d6c41385166454b6253467366477a2f30684e6a543873305369722f3962635a2f4679376c752f61632f366765704d415734566b442b36374f535756473665377a775a79312b797a42334b70632b7571782b577437414d39727761644439575765704570567849526d66654f5847627775787a68574b5664344c49586f415a364b387063647450627953575857455135706a542b653669365a2f6177444a3179356f774d5a534f64487262392b7877424a4d444f7848565a7a483372547a30314a316738517675466b656c3042433746473630683456427041494457487956684e794b4f5145507139467a4a6272686b316146306768766578512f6a2f484767426a5268675134645243372b477a5a687a2b77505967376454746f2b494d56363774642b54435653314234346b4148395a6d415872763758615941626477644e664f533170484875736b7336346f72463452534d3772656345417661484e61484854314c5545686e786a5a616d4d4f303d"
            },
            10: str(code),
            11: {1: "IDC3", 2: 84, 3: "BD"},
            13: "en", 16: "374f5219",
            20: {1: 21}, 23: "a_1477547277882450725", 27: {1: 2, 2: 8}
        }
    }
    return await GeneRaTePk((await CrEaTe_ProTo(fields)).hex(), '0515', K, V)


async def leave_channel_req(channel_id, channel_type, key, iv):
    fields = {1: 4, 2: {1: int(channel_id), 2: int(channel_type), 3: "en"}}
    return await GeneRaTePk((await CrEaTe_ProTo(fields)).hex(), '1215', key, iv)


async def send_sticker_packet(target_uid, chat_id, key, iv, nickname="MASJON-Tᴄᴩ"):
    try:
        sticker_value = get_random_sticker()
        fields = {
            1: 1,
            2: {
                1: int(target_uid), 2: int(chat_id),
                5: int(time.time()),
                8: f'{{"StickerStr" : "{sticker_value}", "type":"Sticker"}}',
                9: {
                    1: f"[C][B][FF0000]{nickname}", 2: get_random_avatar(), 4: 330, 5: 827001007,
                    8: "MASJON-Tᴄᴩ TEAM", 10: 1, 11: 66, 12: 66, 13: {1: 2},
                    14: {1: 1158053040, 2: 8, 3: b"\x10\x15\x08\x0a\x0b\x15\x0c\x0f\x11\x04\x07\x02\x03\x0d\x0e\x12\x01\x05\x06"}
                },
                10: "en", 13: {2: 2, 3: 1}, 14: {}
            }
        }
        packet_hex = (await CrEaTe_ProTo(fields)).hex()
        encrypted = await encrypt_packet(packet_hex, key, iv)
        pl = len(encrypted) // 2
        hl = f"{pl:04x}"
        prefix = "121500" + ("0" * (6 - len(hl)))
        return bytes.fromhex(prefix + hl + encrypted)
    except Exception as e:
        print(f"❌ Sticker error: {e}")
        return None


async def animation_packet(animation_id, key, iv):
    fields = {1: 88, 2: {1: {1: int(animation_id)}}}
    packet_hex = (await CrEaTe_ProTo(fields)).hex()
    encrypted = await encrypt_packet(packet_hex, key, iv)
    pl = len(encrypted) // 2
    hl = format(pl, 'x')
    final = "051500" + "0" * (6 - len(hl)) + hl + encrypted
    return bytes.fromhex(final)


async def Look_Changer(bundle_id, key, iv, look_type=1, region="bd"):
    fields = {1: 88, 2: {1: {1: bundle_id, 2: look_type}, 2: 2}}
    packet_hex = (await CrEaTe_ProTo(fields)).hex()
    encrypted = await encrypt_packet(packet_hex, key, iv)
    hl = await DecodE_HeX(len(encrypted) // 2)
    pt = "05" + region_suffix(region)
    if len(hl) == 2:
        h = f"{pt}000000"
    elif len(hl) == 3:
        h = f"{pt}00000"
    elif len(hl) == 4:
        h = f"{pt}0000"
    elif len(hl) == 5:
        h = f"{pt}000"
    else:
        h = f"{pt}000000"
    return bytes.fromhex(h + hl + encrypted)


async def convert_kyro_to_your_system(target_uid, chat_id, key, iv, nickname="MASJON-Tᴄᴩ", title_id=None):
    try:
        if title_id is None:
            available_titles = [905090075, 904990072, 904990069, 905190079, 904090014, 904090015,
                                904090024, 904090025, 904090026, 904090027, 904990070, 904990071]
            title_id = random.choice(available_titles)
        fields = {
            1: 1,
            2: {
                1: int(target_uid), 2: int(chat_id),
                5: int(time.time()),
                8: f'{{"TitleID":{title_id},"type":"Title"}}',
                9: {
                    1: f"[C][B][FF0000]{nickname}", 2: get_random_avatar(), 4: 330, 5: 827001007,
                    8: "MASJON-Tᴄᴩ TEAM", 10: 1, 11: 1, 13: {1: 2},
                    14: {1: 1158053040, 2: 8, 3: b"\x10\x15\x08\x0a\x0b\x15\x0c\x0f\x11\x04\x07\x02\x03\x0d\x0e\x12\x01\x05\x06"}
                },
                10: "en", 13: {2: 2, 3: 1}, 14: {}
            }
        }
        packet_hex = (await CrEaTe_ProTo(fields)).hex()
        encrypted = await encrypt_packet(packet_hex, key, iv)
        pl = len(encrypted) // 2
        hl = f"{pl:04x}"
        prefix = "121500" + ("0" * (6 - len(hl)))
        return bytes.fromhex(prefix + hl + encrypted)
    except Exception as e:
        print(f"❌ Title error: {e}")
        return None


# ════════════════════════════════════════════════════════════════
# 4bot_core.py — MASJON-Tᴄᴩ SUPER BOT (API + Helpers)
# ═══════════════════════════════════════════════════════════════


def get_available_room(hex_packet):
    try:
        return json.dumps(PrOtO(hex_packet))
    except Exception as e:
        print(f"get_available_room error: {e}")
        return None


def get_player_status(packet):
    j = get_available_room(packet)
    if not j:
        return "OFFLINE"
    p = json.loads(j)
    try:
        data = p["5"]["data"]["1"]["data"]
        st   = data["3"]["data"]
        if st == 1:
            return "SOLO"
        if st == 2:
            if "9" in data and "data" in data["9"]:
                gc = data["9"]["data"]
                mx = data["10"]["data"] + 1
                return f"INSQUAD ({gc}/{mx})"
            return "INSQUAD"
        if st in (3, 5):
            return "INGAME"
        if st == 4:
            return "IN ROOM"
        if st in (6, 7):
            return "IN SOCIAL ISLAND MODE"
        return "NOTFOUND"
    except Exception:
        return "OFFLINE"


def get_idroom_by_idplayer(packet):
    try:
        p = json.loads(get_available_room(packet))
        return p["5"]["data"]["1"]["data"]["15"]["data"]
    except Exception:
        return None


def get_leader(packet):
    try:
        p = json.loads(get_available_room(packet))
        return p["5"]["data"]["1"]["data"]["8"]["data"]
    except Exception:
        return None


def save_to_cache(player_id, data):
    cache = {}
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "rb") as f:
                cache = pickle.load(f)
        except Exception:
            cache = {}
    data["saved_at"] = time.time()
    cache[str(player_id)] = data
    with open(CACHE_FILE, "wb") as f:
        pickle.dump(cache, f)


# ═══════════════════════════════════════════════════════════════
# /mimic helpers
# ═══════════════════════════════════════════════════════════════


# ═══════════════════════════════════════════════════════════════
# 4bot_core.py (C) — /hi + /check
# ═══════════════════════════════════════════════════════════════


BAN_PERIOD_MAP_BN = {
    1: "Permanent (banned this week)", 2: "Permanent (banned this month)",
    3: "Permanent (banned in the last 3 months)", 4: "Permanent (banned in the last 6 months)",
    5: "Permanent (banned in the last year)", 6: "Permanent", 0: "Permanent",
}
BAN_PERIOD_MAP_EN = {
    1: "Permanent (banned this week)", 2: "Permanent (banned this month)",
    3: "Permanent (banned in the last 3 months)", 4: "Permanent (banned in the last 6 months)",
    5: "Permanent (banned in the last year)", 6: "Permanent", 0: "Permanent",
}


# ═══════════════════════════════════════════════════════════════
# 5bot_core.py — MASJON-Tᴄᴩ SUPER BOT (Online TCP Handler)
# ═══════════════════════════════════════════════════════════════

async def TcPOnLine(ip, port, key, iv, AutHToKen, reconnect_delay=0.5):
    global online_writer, whisper_writer, region
    global pending_ghost_future, ghost_team_id, ghost_squad_code
    global bot_uid, _last_online_err, _last_squad_accept, _squad_chat_room, _squad_chat_owner

    ka_task = None
    _last_squad_invite = (None, 0.0)   # (uid الداعي، وقت) — لمتابعة اللاغ بالإيدي
    while True:
        try:
            reader, writer = await asyncio.open_connection(ip, int(port))
            online_writer = writer
            token_bytes = bytes.fromhex(AutHToKen) if isinstance(AutHToKen, str) else AutHToKen
            writer.write(token_bytes)
            await writer.drain()
            print(f"✅ ONLINE connected to {ip}:{port}")
            ka_task = asyncio.create_task(_keepalive_loop(writer, region, 3.0))

            while True:
                data = await reader.read(9999)
                if not data:
                    break
                hex_data = data.hex()

                if hex_data.startswith("0f00") and len(hex_data) > 100:
                    try:
                        print("📡 Received status response packet")
                        proto_part = f'08{hex_data.split("08", 1)[1]}'
                        parsed = get_available_room(proto_part)
                        if parsed:
                            pj = json.loads(parsed)
                            if "2" in pj and pj["2"]["data"] == 15:
                                player_id     = pj["5"]["data"]["1"]["data"]["1"]["data"]
                                player_status = get_player_status(proto_part)
                                entry = {
                                    "status":      player_status,
                                    "packet":      proto_part,
                                    "timestamp":   time.time(),
                                    "full_packet": hex_data,
                                    "parsed_json": pj,
                                }
                                d1 = pj["5"]["data"]["1"]["data"]
                                if (d1.get("3", {}).get("data") == 1 and
                                        d1.get("11", {}).get("data") == 1):
                                    entry["special_state"] = "SOLO_WITH_FLAG_1"
                                if "IN ROOM" in player_status:
                                    rid = get_idroom_by_idplayer(proto_part)
                                    if rid:
                                        entry["room_id"] = rid
                                elif "INSQUAD" in player_status:
                                    lid = get_leader(proto_part)
                                    if lid:
                                        entry["leader_id"] = lid
                                save_to_cache(player_id, entry)
                                print(f"✅ Cached status: {player_id} = {player_status}")
                    except Exception as e:
                        print(f"❌ status parse error: {e}")
                    continue

                if hex_data.startswith("0600"):
                    # إشعارات الأصدقاء: نقبل طلب الصداقة تاع المالك أوتوماتيكياً
                    try:
                        _pk = json.loads(await DeCode_PackEt(hex_data[10:])) or {}

                        def _fld(obj, key):
                            if not isinstance(obj, dict):
                                return None
                            v = obj.get(str(key), obj.get(key))
                            if isinstance(v, dict) and "data" in v:
                                return v["data"]
                            return v

                        _f1 = _fld(_pk, 1)
                        _f2 = _fld(_pk, 2)
                        _f4 = _fld(_pk, 4)
                        _f5 = _fld(_pk, 5)
                        _target = _fld(_f5, 1) if isinstance(_f5, dict) else None
                        _f12 = _fld(_f5, 12) if isinstance(_f5, dict) else None
                        _chat_log(f"online 0600: uid={_f1} f2={_f2} f4={_f4} target={_target} f12={_f12}")
                        try:
                            _chat_log("online 0600 raw: " + json.dumps(_pk, ensure_ascii=False, default=str)[:420])
                        except Exception:
                            pass
                        # اسم اللاعب إذا كان موجود في الحمولة (أي حقل نصي غير رقمي)
                        _name_hint = None
                        if isinstance(_f5, dict):
                            for _k, _v in _f5.items():
                                _vv = _fld(_f5, _k)
                                if (str(_k) != "1" and isinstance(_vv, str) and _vv.strip()
                                        and not _vv.strip().isdigit()):
                                    _name_hint = _vv.strip()
                                    break
                        if str(_f1) == str(bot_uid) and str(_f2) == "6":
                            if (str(_f4) == "1" and _target is not None
                                    and str(_target) == "8072464210"):
                                _chat_log(f"online 0600 -> confirm friend request from owner {_target}")
                                asyncio.create_task(MASJON_friends.friends.confirm_request(_target))
                            elif str(_f4) == "2" and _target is not None:
                                _chat_log(f"online 0600 -> friend accepted {_target} name_hint={_name_hint!r}")
                                asyncio.create_task(MASJON_friends.friends.handle_friend_event(
                                    "accepted", _target, _name_hint))
                            elif str(_f4) == "3" and _target is not None:
                                _chat_log(f"online 0600 -> friend removed {_target}")
                                asyncio.create_task(MASJON_friends.friends.handle_friend_event(
                                    "removed", _target))
                    except Exception as _fe:
                        _chat_log(f"online 0600 parse error: {_fe!r}")
                    continue

                if not hex_data.startswith("0500"):
                    continue

                try:
                    packet_json = json.loads(await DeCode_PackEt(hex_data[10:]))
                except Exception:
                    continue

                # تتبّع أخطاء ردود أونلاين (مثال: كود 96 = الدعوة مرفوضة/اللاعب موش متاح)
                try:
                    _pf3 = packet_json.get('3', packet_json.get(3))
                    _pf4 = packet_json.get('4', packet_json.get(4))
                    if isinstance(_pf3, dict) and 'data' in _pf3:
                        _pf3 = _pf3['data']
                    if isinstance(_pf4, dict) and 'data' in _pf4:
                        _pf4 = _pf4['data']
                    if _pf3 is not None and _pf4 is None:
                        _last_online_err = (str(_pf3), time.monotonic())
                        _chat_log(f"online 05 error code={_pf3}")
                except Exception:
                    pass

                try:
                    _f5d = packet_json.get('5', {}).get('data') if isinstance(packet_json.get('5'), dict) else None
                    if isinstance(_f5d, dict) and ('17' in _f5d or '8' in _f5d or '31' in _f5d):
                        _sm = {}
                        for _k in ('1','2','3','4','6','7','8','9','10','11','12','13','14','15','16','17','18','19','20','21','22','23','24','25','26','27','29','30','31','32','33','34'):
                            if _k in _f5d:
                                _v = _f5d[_k]
                                _sm[_k] = _v.get('data') if isinstance(_v, dict) else _v
                        _j4 = packet_json.get('4', {}).get('data') if isinstance(packet_json.get('4'), dict) else None
                        _j2 = packet_json.get('2', {}).get('data') if isinstance(packet_json.get('2'), dict) else None
                        _j3 = packet_json.get('3', {}).get('data') if isinstance(packet_json.get('3'), dict) else None
                        _chat_log(f"squad pkt05 f4={_j4} f2={_j2} f3={_j3} f5={json.dumps(_sm, ensure_ascii=False, default=str)[:1100]}")
                except Exception:
                    pass

                try:
                    if ('5' in packet_json and 'data' in packet_json['5'] and
                        '1' in packet_json['5']['data'] and '8' in packet_json['5']['data']):
                        owner = packet_json['5']['data']['1']['data']
                        code = packet_json['5']['data']['8']['data']
                        # الدعوة الحقيقية فقط: الكود تاع السكواد رقم طويل (مثال 17983797951459)،
                        # باش ما نبعثوش accept للسكواد الوهمية كي 62 (كانت تسبب فوضى في حالة السكواد)
                        if not (len(str(code).strip()) >= 8 and str(owner) != str(bot_uid)):
                            _chat_log(f"squad invite ignored (not an invite): owner={owner} code={str(code)[:20]}")
                            raise ValueError("not-invite")
                        _now_acc = time.monotonic()
                        if (_last_squad_accept[0] == str(owner)
                                and _last_squad_accept[1] == str(code)
                                and (_now_acc - _last_squad_accept[2]) < 6.0):
                            _chat_log("squad invite duplicate -> skip (already accepted)")
                            raise ValueError("dup-invite")
                        _last_squad_accept = (str(owner), str(code), _now_acc)
                        print(f"📩 Squad invite from {owner}")
                        _chat_log(f"squad invite from {owner} code={str(code)[:14]} -> auto-accept")
                        _last_squad_invite = (str(owner), time.monotonic())
                        try:
                            MASJON_lag.lag.note_invite(owner, code)
                        except Exception:
                            pass
                        # اذا البوت في سكواد (خاص بيه ولا قديم) لازم يخرج قبل ما يقبل الدعوة،
                        # وإلا السيرفر يقبل الدعوة شكلياً والبوت يبقى برة السكواد (ما يوصلوش الشات).
                        try:
                            leave_pkt = await ExiT(int(bot_uid) if bot_uid else None, key, iv)
                            if leave_pkt and online_writer:
                                await SEndPacKeT(whisper_writer, online_writer, 'OnLine', leave_pkt)
                                _chat_log("squad pre-accept leave sent")
                                await asyncio.sleep(0.5)
                        except Exception as _pre_le:
                            _chat_log(f"squad pre-accept leave error: {_pre_le!r}")
                        join_pkt = await SKANHAIYAAccepted(owner, code, key, iv, region)
                        if join_pkt and online_writer:
                            await SEndPacKeT(whisper_writer, online_writer, 'OnLine', join_pkt)
                            _chat_log("squad auto-accept sent")
                        else:
                            _chat_log(f"squad auto-accept FAILED pkt={bool(join_pkt)} online={online_writer is not None}")
                except Exception:
                    pass

                try:
                    uid_g, chat_code, squad_code = await GeTSQDaTa(packet_json)
                    if uid_g is not None:
                        try:
                            _team_dbg = (packet_json.get('5', {}).get('data', {}).get('11', {}) or {}).get('data')
                        except Exception:
                            _team_dbg = None
                        try:
                            _f4_dbg = packet_json.get('4', {}).get('data')
                            _f3_dbg = packet_json.get('3', {}).get('data') if isinstance(packet_json.get('3'), dict) else None
                            _f2_dbg = packet_json.get('2', {}).get('data') if isinstance(packet_json.get('2'), dict) else None
                        except Exception:
                            _f4_dbg = _f3_dbg = _f2_dbg = None
                        _chat_log(f"squad joined/seen: f4={_f4_dbg} f3={_f3_dbg} f2={_f2_dbg} uid={uid_g} chat={chat_code} squad={squad_code} team={_team_dbg}")
                        try:
                            MASJON_music.on_squad_joined(uid_g, chat_code, region, bot_uid)
                        except Exception:
                            pass
                        # لاغ المتابعة بالإيدي: كل ما اللاعب المتابع يدخل لسكواد (والبوت معاه/معزوم) → اللاغ يبدا تلقائياً
                        try:
                            _ls_inv, _ls_ts = _last_squad_invite
                            _ls_inv_by = _ls_inv if (_ls_inv and (time.monotonic() - _ls_ts) < 25.0) else None
                            _roster_tc, _roster_uids = MASJON_lag.parse_squad_roster(bytes.fromhex(hex_data[10:]))
                            _team_dbg = _team_dbg or _roster_tc
                            if MASJON_lag.lag.follow_uid:
                                _chat_log(f"lag follow check: team={_team_dbg} roster={sorted(_roster_uids)[:8]}")

                            async def _lag_squad_reply(_txt, _leader=uid_g, _k=key, _v=iv):
                                await safe_send_message(0, _txt, None, _leader, _k, _v)

                            asyncio.create_task(MASJON_lag.lag.on_squad_seen(
                                uid_g, _team_dbg, chat_code,
                                invited_by=_ls_inv_by, reply=_lag_squad_reply, raw=packet_json,
                                roster_uids=_roster_uids))
                        except Exception as _le:
                            _chat_log(f"lag follow hook error: {_le!r}")
                        _old_chat_room = _squad_chat_room
                        if str(chat_code) != str(_old_chat_room):
                            _squad_chat_room = chat_code
                            _squad_chat_owner = uid_g
                            asyncio.create_task(_squad_chat_join(uid_g, chat_code, key, iv, _old_chat_room))
                        else:
                            _chat_log(f"squad chat already active room={chat_code} -> no re-auth")

                        if str(chat_code) != str(_old_chat_room):
                            try:
                                p1 = await DEVIL1(uid_g, key, iv)
                                p2 = await DEVIL(uid_g, key, iv)
                                if p1 and online_writer:
                                    online_writer.write(p1)
                                    await online_writer.drain()
                                    await asyncio.sleep(0.2)
                                if p2 and online_writer:
                                    online_writer.write(p2)
                                    await online_writer.drain()
                            except Exception:
                                pass
                except Exception as _je:
                    _chat_log(f"squad join handler error: {_je!r}")

                try:
                    if pending_ghost_future and not pending_ghost_future.done():
                        f5 = packet_json.get('5', {}).get('data', {})
                        if '31' in f5:
                            ghost_squad_code = f5['31'].get('data')
                        if '1' in f5:
                            ghost_team_id = f5['1'].get('data')
                        if ghost_team_id and ghost_squad_code:
                            pending_ghost_future.set_result(True)
                except Exception:
                    pass

                try:
                    if packet_json.get('4', {}).get('data') == 8:
                        f5 = packet_json.get('5', {}).get('data', {})
                        if f5.get('2', {}).get('data') == 5:
                            chat_code = f5.get('17', {}).get('data')
                            if chat_code is not None:
                                WELCOMED.pop(chat_code, None)
                                MASJON_music.on_kicked(chat_code=chat_code)
                                try:
                                    MASJON_lag.lag.on_squad_left(chat_code)
                                except Exception:
                                    pass
                                LeAvE = await leave_channel_req(chat_code, 3, key, iv)
                                await SEndPacKeT(whisper_writer, online_writer, 'ChaT', LeAvE)
                                if str(_squad_chat_room) == str(chat_code):
                                    _squad_chat_room = None
                                    _squad_chat_owner = None
                                print("🚪 Kicked! Left the channel")
                except Exception:
                    pass

            if ka_task:
                ka_task.cancel()
            writer.close()
            await writer.wait_closed()
            online_writer = None
        except Exception as e:
            print(f"Online error: {ip}:{port} - {e}")
            if ka_task:
                ka_task.cancel()
            online_writer = None
        await asyncio.sleep(reconnect_delay)


# ═══════════════════════════════════════════════════════════════
# 6bot_core.py — Chat TCP Handler (Part A)
# ═══════════════════════════════════════════════════════════════

async def TcPChaT(ip, port, AutHToKen, key, iv, ready_event, region,
                  clan_id=None, clan_data=None, reconnect_delay=0.5):
    global whisper_writer, online_writer, spm_tasks, ToKen, bot_uid
    global bot_enabled, spam_targets
    global ban_task, ban_running, ban_targets
    global fast_spam_running, fast_spam_task
    global custom_spam_running, custom_spam_task
    global msg_spam_running, msg_spam_task, mg_spam_task
    global reject_spam_running, reject_spam_task
    global freeze_running, freeze_task
    global _clan_message_task, _clan_msg_key, _clan_msg_iv
    global _clan_msg_bot_uid, _clan_msg_clan_id
    global _chat_last_connect_ts, _chat_last_activity_ts, _chat_conn_gen, _chat_refresh_task

    print(f"📡 {region} → TCP CHAT connecting...")

    chat_ka_task = None
    while True:
        try:
            reader, writer = await asyncio.open_connection(ip, int(port))
            whisper_writer = writer
            bytes_payload = bytes.fromhex(AutHToKen) if isinstance(AutHToKen, str) else AutHToKen
            whisper_writer.write(bytes_payload)
            await whisper_writer.drain()
            ready_event.set()
            print(f"✅ CHAT connected to {ip}:{port}")
            chat_ka_task = asyncio.create_task(_keepalive_loop(writer, region, 8.0))

            # كل اتصال جديد (أول مرة ولا بعد reconnect/refresh): نعاودو auth غرفة السكواد الحالية
            _chat_conn_gen += 1
            _chat_last_connect_ts = time.time()
            _chat_last_activity_ts = time.time()
            if _chat_conn_gen > 1 or _squad_chat_room is not None:
                _chat_log(f"chat socket connected gen={_chat_conn_gen} room={_squad_chat_room}")
            if _squad_chat_owner is not None and _squad_chat_room is not None:
                asyncio.create_task(_squad_chat_reauth(
                    _squad_chat_owner, _squad_chat_room, key, iv,
                    reason=f"chat-reconnect gen={_chat_conn_gen}"))
            if _chat_refresh_task is None or _chat_refresh_task.done():
                _chat_refresh_task = asyncio.create_task(_chat_refresh_loop())

            if clan_id and clan_data:
                try:
                    pK = await AuthClan(clan_id, clan_data, key, iv)
                    whisper_writer.write(pK)
                    await whisper_writer.drain()
                    print(f"✅ AuthClan sent for clan {clan_id}")
                except Exception as e:
                    print(f"❌ AuthClan failed: {e}")
            else:
                if not getattr(TcPChaT, "_no_clan_notice_shown", False):
                    print("ℹ️ No clan_id/clan_data — clan chat unavailable (notice shown once)")
                    TcPChaT._no_clan_notice_shown = True

            if clan_id and clan_id > 0:
                if _clan_message_task is None or _clan_message_task.done():
                    _clan_msg_key = key
                    _clan_msg_iv = iv
                    _clan_msg_bot_uid = int(bot_uid) if bot_uid else 0
                    _clan_msg_clan_id = int(clan_id)
                    _clan_message_task = asyncio.create_task(clan_message_loop())
                    print(f"[CLAN] Auto-message task started for clan {_clan_msg_clan_id}")


            _rx_buf = bytearray()
            while True:
                data = await reader.read(9999)
                if not data:
                    break
                # بروتوكول الشات: كل باكت = [نوع 1 بايت][طول 4 بايت Big-Endian][المحتوى]
                # لازم نجمعو البيانات ونقسّموها للباكتات كاملة: القراءة تاع TCP تقدر تجيب
                # زوج باكتات ملتصقين ولا شطر باكت، وهاد الشي كان يخلي الردود والرسائل يضيعو.
                _rx_buf.extend(data)
                _frames = []
                while len(_rx_buf) >= 5:
                    _ptype = _rx_buf[0]
                    _plen = int.from_bytes(_rx_buf[1:5], "big")
                    if _plen > 500000:
                        _chat_log(f"RX bad frame type={_ptype:02x} len={_plen} -> resync (drop {len(_rx_buf)} bytes)")
                        _rx_buf.clear()
                        break
                    if len(_rx_buf) < 5 + _plen:
                        break
                    _frames.append((_ptype, bytes(_rx_buf[5:5 + _plen])))
                    del _rx_buf[:5 + _plen]
                for _ptype, _payload in _frames:
                    if _ptype != 0x12:
                        if _ptype not in (0xf1, 0x02):
                            _chat_log(f"RX pkt type={_ptype:02x} len={len(_payload)}")
                        continue
                    _chat_last_activity_ts = time.time()
                    data = _payload
                    try:
                        response = await DecodeWhisperMessage(data.hex())
                        uid = response.Data.uid
                        chat_id = response.Data.Chat_ID
                        XX = response.Data.chat_type
                        inPuTMsG = response.Data.msg.lower()
                        msg_raw = response.Data.msg
                        _chat_log(f"RX uid={uid} chat_id={chat_id} XX={XX} msg={msg_raw!r}")
                        if not msg_raw:
                            _chat_log(f"   raw={data.hex()[:220]}")
                        # تجاهل صدى رسائل البوت نفسه (الخادم يرجعها لنا) باش ما يجاوبش على روحو
                        if str(uid) == str(bot_uid):
                            _bot_echo_ts[str(chat_id)] = time.time()
                            if str(XX) == '0' and _squad_chat_room is not None:
                                _bot_echo_ts[str(_squad_chat_room)] = time.time()
                            if str(XX) == '2':
                                for _ev in _private_echo_waiters.pop(str(chat_id), []):
                                    _ev.set()
                            continue
                    except Exception as e:
                        _chat_log(f"RX decode error: {e} raw={data.hex()[:160]}")
                        continue
                    try:
                        msg_str = await DeCode_PackEt(data.hex())
                        chatdata = json.loads(msg_str) if msg_str else {}

                        if "5" in chatdata and "data" in chatdata["5"]:
                            inner = chatdata["5"]["data"]

                            if "8" in inner and "data" in inner["8"]:
                                raw_data = inner["8"]["data"]
                                try:
                                    data_json = json.loads(raw_data)
                                    packet_type = data_json.get("type")

                                    if packet_type == "Title":
                                        sender_uid = inner["1"]["data"]
                                        title_id = data_json.get("TitleID")

                                        if str(sender_uid) != str(bot_uid):
                                            try:
                                                nickname = response.Data.Details.Nickname
                                            except Exception:
                                                nickname = "اللاعب"

                                            if is_admin_uid(sender_uid):
                                                honorific = admin_honorific(sender_uid)
                                                ADMIN_TITLE_REPLIES = [
                                                    TH.ok(f"أهلاً {honorific} [94A3B8]│ [FFD166]{nickname} [F8FAFC]اللقب تاعك يهبّل! ⭐"),
                                                    TH.info(f"{honorific} [F8FAFC]{nickname}، هاذ اللقب واعر بزاف! 👑"),
                                                    f"[B][C]{TH.GOLD}🔥 [F8FAFC]{honorific} {nickname}! الستايل تاعك هو الأحسن!",
                                                    f"[B][C]{TH.PINK}💖 [F8FAFC]مرحبا {honorific} {nickname}، تباني هايل اليوم! ✨",
                                                ]
                                                reply_msg = random.choice(ADMIN_TITLE_REPLIES)
                                            else:
                                                TITLE_REPLIES = [
                                                    TH.ok(f"واو [FFD166]{nickname} [F8FAFC]، هاذ اللقب زين بزاف! ✨"),
                                                    f"[B][C]{TH.GOLD}👑 [F8FAFC]لقب هايل {nickname}! يبان واعر 😊",
                                                    TH.info(f"{nickname} [F8FAFC]اللقب تاعك يهبّل! 🔥"),
                                                    f"[B][C]{TH.PINK}💖 [F8FAFC]هههه {nickname}، عجبني هاذ اللقب! 🎉",
                                                    f"[B][C]{TH.VIOLET}🎭 [F8FAFC]{nickname} [F8FAFC]اللقب تاعك يبان هايل! 😄",
                                                    f"[B][C]{TH.SKY}✨ [F8FAFC]لقب زين {nickname}! ورّينا أكثر! 🌟",
                                                ]
                                                reply_msg = random.choice(TITLE_REPLIES)

                                            await safe_send_message(XX, reply_msg, sender_uid, chat_id, key, iv)
                                            await asyncio.sleep(0.5)

                                            title_packet = await convert_kyro_to_your_system(
                                                target_uid=sender_uid,
                                                chat_id=chat_id,
                                                key=key,
                                                iv=iv,
                                                nickname="MASJON-Tᴄᴩ",
                                                title_id=title_id
                                            )
                                            if title_packet and whisper_writer:
                                                whisper_writer.write(title_packet)
                                                await whisper_writer.drain()
                                                print(f"✅ Title {title_id} copied from {sender_uid}")
                                except Exception:
                                    pass
                    except Exception:
                        pass

                    # ═══════════════════════════════════════════════
                    # /on  /off  (للمالك فقط)
                    # ═══════════════════════════════════════════════
                    _cmd0 = inPuTMsG.strip()
                    _cmd0_head = _cmd0.split()[0].lower() if _cmd0.split() else ''
                    if not bot_enabled:
                        # كي البوت طافي: غير المالك يقدر يشعلو، وباقي الرسائل تتجاهل
                        if _cmd0_head not in ('/on', '/off'):
                            _chat_log("dropped: bot_enabled=False")
                            continue
                    if _cmd0_head in ('/on', '/off'):
                        if str(uid) != OWNER_UID:
                            _chat_log(f"{_cmd0_head} denied (not owner)")
                            await safe_send_message(
                                XX, TH.err("هذا الأمر خاص بالمالك فقط."),
                                uid, chat_id, key, iv
                            )
                            continue
                        if _cmd0_head == '/on':
                            bot_enabled = True
                            _chat_log("bot enabled by owner")
                            await safe_send_message(
                                XX, TH.ok("البوت رجع خدّام"),
                                uid, chat_id, key, iv
                            )
                        else:
                            bot_enabled = False
                            _chat_log("bot disabled by owner")
                            await safe_send_message(
                                XX, f"[B][C]{TH.AMBER}⛔ [F8FAFC]البوت تطفّى",
                                uid, chat_id, key, iv
                            )
                        continue

                    # ═══════════════════════════════════════════════
                    # /help — قائمة مختصرة (الأوامر المهمة فقط)
                    # ═══════════════════════════════════════════════
                    if _cmd0 in ("/help", "help", "bot help", "/lucky"):
                        _chat_log("-> /help branch")

                        h_user = TH.msg(
                            TH.title("أوامر MASJON", icon="👑"),
                            TH.item("/join <uid>", "انضمام لسكواد"),
                            TH.item("/5", "سكواد 5 لاعبين"),
                            TH.item("/6 [uid]", "سكواد 6 لاعبين + دعوة"),
                            TH.item("/exit", "خروج من السكواد"),
                            TH.item("/play <أغنية>", "تشغيل أغنية"),
                            TH.item("/stop", "إيقاف الموسيقى"),
                            TH.item("/say <نص>", "قراءة نص بصوت البوت"),
                            TH.item("/ai <سؤال>", "ذكاء اصطناعي"),
                            TH.item("/love /gali <اسم>", "تسلية ومرح"),
                            TH.item("/help", "هذه القائمة"),
                            TH.footer(TH.CYAN, 14),
                        )

                        h_owner = TH.msg(
                            TH.title("أوامر المالك", icon="🔐", accent=TH.VIOLET, tint=TH.WHITE),
                            TH.item("/on / /off", "تشغيل / إيقاف البوت"),
                            TH.item("/add <uid> [مدة]", "طلب صداقة (30m / 2h / 3d)"),
                            TH.item("/remove <uid>", "حذف صديق"),
                            TH.item("/added", "الأصدقاء المضافين"),
                            TH.item("/addadmin <uid>", "إضافة أدمن (يستعمل السبام واللاغ)"),
                            TH.item("/deladmin <uid>", "حذف أدمن"),
                            TH.item("/admins", "قائمة الأدمنز"),
                            TH.footer(TH.VIOLET, 14),
                        )

                        h_spam = TH.msg(
                            TH.section("السبام واللاغ (للمالك والأدمنز)", icon="🔥", color=TH.RED),
                            TH.item("/spam <uid> [مدة]", "سبام صداقة + دعوات + حجز (للأدمن: دعوات + حجز)"),
                            TH.item("/fspam <uid> [مدة]", "سبام الصداقة فقط (للمالك)"),
                            TH.item("/ispam <uid> [مدة]", "سبام الدعوات فقط"),
                            TH.item("/hspam <uid> [مدة]", "سبام الحجز (طلبات الانضمام للسكواد)"),
                            TH.item("/lag <كود/uid> [مدة]", "لاغ سكواد / متابعة لاعب"),
                            TH.item("/lagstop", "إيقاف اللاغ"),
                            TH.item("/lagmsg", "رسائل اللاغ"),
                            TH.item("/spamstop", "إيقاف كل السبام"),
                            TH.item("/spamstatus", "حالة السبام"),
                            TH.item("/spamset <url> <key>", "ربط الاستضافة (للمالك)"),
                            TH.footer(TH.RED, 14),
                        )

                        h5 = TH.msg(
                            TH.section("التواصل", icon="📞", color=TH.PINK),
                            TH.bullet("إنستغرام: [22D3EE]@g10_.4", mark="◆", mark_color=TH.PINK),
                            TH.bullet("تيك توك: [22D3EE]@g10_.4f", mark="◆", mark_color=TH.PINK),
                            TH.bullet("تيليغرام: [22D3EE]@l2_dc", mark="◆", mark_color=TH.PINK),
                            TH.footer(TH.PINK, 14),
                        )

                        _help_pages = [h_user, h5]
                        if is_owner_uid(uid):
                            _help_pages = [h_user, h_owner, h_spam, h5]
                        elif is_bot_admin(uid):
                            _help_pages = [h_user, h_spam, h5]
                        for m in _help_pages:
                            try:
                                await safe_send_message(XX, m, uid, chat_id, key, iv)
                                await asyncio.sleep(HELP_DELAY)
                            except Exception:
                                pass


                    # ═══════════════════════════════════════════════
                    # إدارة الأدمنز (المالك فقط): /addadmin /deladmin /admins
                    # ═══════════════════════════════════════════════
                    elif inPuTMsG.strip().split()[:1] and inPuTMsG.strip().split()[0].lower().split("@")[0] in (
                            '/addadmin', '/adminadd', '/addad',
                            '/deladmin', '/removeadmin', '/adminremove', '/unadmin',
                            '/admins', '/adminlist'):
                        _admin_cmd = inPuTMsG.strip().split()[0].lower().split("@")[0]
                        _admin_args = inPuTMsG.strip().split()[1:]
                        if _admin_cmd in ('/addadmin', '/adminadd', '/addad'):
                            _admin_action = 'add'
                        elif _admin_cmd in ('/deladmin', '/removeadmin', '/adminremove', '/unadmin'):
                            _admin_action = 'del'
                        else:
                            _admin_action = 'list'
                        async def _admin_reply(_text, _XX=XX, _uid=uid, _cid=chat_id, _K=key, _V=iv):
                            await safe_send_message(_XX, _text, _uid, _cid, _K, _V)
                        if not is_owner_uid(uid):
                            _chat_log(f"admin mgmt denied (not owner) cmd={_admin_cmd} uid={uid}")
                            asyncio.create_task(_admin_reply(TH.err("هذا الأمر خاص بالمالك فقط (8072464210).")))
                        elif _admin_action == 'list':
                            _lines = [TH.title("أدمنز البوت", "🛡️", TH.VIOLET),
                                      TH.bullet(f"المالك: {OWNER_UID}", mark="◆", mark_color=TH.GOLD)]
                            if BOT_ADMINS:
                                for _u in sorted(BOT_ADMINS):
                                    _lines.append(TH.bullet(_u, mark="◆", mark_color=TH.CYAN))
                            else:
                                _lines.append(TH.note("ما كاين حتى أدمن مضاف."))
                            _lines.append(TH.note("الأدمنز يقدرو يستعملو السبام واللاغ فقط (بلا /on /off وطلبات الصداقة)."))
                            asyncio.create_task(_admin_reply("\n".join(_lines)))
                        else:
                            _tgt = ""
                            for _arg in _admin_args:
                                _cand = _arg.strip().lstrip("@")
                                if _cand.isdigit():
                                    _tgt = _cand
                                    break
                            if not _tgt:
                                _txt = TH.err(f"الطريقة: {_admin_cmd} <uid>")
                                asyncio.create_task(_admin_reply(_txt))
                            elif _tgt == OWNER_UID:
                                if _admin_action == 'del':
                                    asyncio.create_task(_admin_reply(TH.info("المالك ما يتحيدش من الأدمنز 😄")))
                                else:
                                    asyncio.create_task(_admin_reply(TH.info("المالك ما يحتاجش يزاد أدمن 😄")))
                            elif _admin_action == 'add':
                                if _tgt in BOT_ADMINS:
                                    asyncio.create_task(_admin_reply(TH.info(f"الأدمن {_tgt} مضاف من قبل.")))
                                else:
                                    BOT_ADMINS.add(_tgt)
                                    try:
                                        _save_bot_admins()
                                        _chat_log(f"admin added: {_tgt} admins={sorted(BOT_ADMINS)}")
                                        asyncio.create_task(_admin_reply("\n".join([
                                            TH.title("إضافة أدمن", "🛡️", TH.VIOLET),
                                            TH.ok(f"تزاد أدمن: {_tgt}"),
                                            TH.note("يقدر يستعمل السبام (دعوات + حجز) واللاغ. ممنوع من /on /off وطلبات الصداقة."),
                                        ])))
                                    except Exception as _e:
                                        BOT_ADMINS.discard(_tgt)
                                        _chat_log(f"admin save error: {_e!r}")
                                        asyncio.create_task(_admin_reply(TH.err("ما قدرناش نحفظو الأدمن.")))
                            else:
                                if _tgt not in BOT_ADMINS:
                                    asyncio.create_task(_admin_reply(TH.info(f"الأدمن {_tgt} ماشي في القائمة.")))
                                else:
                                    BOT_ADMINS.discard(_tgt)
                                    try:
                                        _save_bot_admins()
                                        _chat_log(f"admin removed: {_tgt} admins={sorted(BOT_ADMINS)}")
                                        asyncio.create_task(_admin_reply("\n".join([
                                            TH.title("حذف أدمن", "🛡️", TH.VIOLET),
                                            TH.ok(f"تحيد الأدمن: {_tgt}"),
                                            TH.note("ما بقاش يقدر يستعمل أوامر الأدمنز."),
                                        ])))
                                    except Exception as _e:
                                        BOT_ADMINS.add(_tgt)
                                        _chat_log(f"admin save error: {_e!r}")
                                        asyncio.create_task(_admin_reply(TH.err("ما قدرناش نحفظو التغيير.")))

                    # ═══════════════════════════════════════════════
                    # الأصدقاء (المالك فقط): /add /remove /added
                    # ═══════════════════════════════════════════════
                    elif inPuTMsG.strip().split()[:1] and inPuTMsG.strip().split()[0].lower() in (
                            '/add', '/addfriend', '/remove', '/delfriend', '/deletefriend',
                            '/added', '/friendlist', '/addedlist'):
                        _chat_log("-> friends branch")
                        async def _friend_reply(_text, _XX=XX, _uid=uid, _cid=chat_id):
                            await safe_send_message(_XX, _text, _uid, _cid, key, iv)
                        async def _friend_notify(_text):
                            # إشعار المالك في الخاص (مثلاً كي يقبل اللاعب طلب الصداقة)
                            if bot_uid:
                                await safe_send_message(2, _text, "8072464210", bot_uid, key, iv)
                        MASJON_friends.friends.set_notifier(_friend_notify)
                        async def _run_friends(_msg=msg_raw, _reply=_friend_reply, _uid=uid):
                            try:
                                await MASJON_friends.friends.handle_command(
                                    _msg, _reply, _uid, str(_uid) == "8072464210")
                            except Exception as e:
                                _chat_log(f"friends cmd error: {e!r}")
                                await _reply(TH.err("صرا مشكل في أوامر الأصدقاء."))
                        asyncio.create_task(_run_friends())

                    # ═══════════════════════════════════════════════
                    # السبام (المالك والأدمنز): /spam /hspam /ispam /fspam(مالك) ...
                    # ═══════════════════════════════════════════════
                    elif inPuTMsG.strip().split()[:1] and inPuTMsG.strip().split()[0].lower().split("@")[0] in MASJON_spamc.COMMANDS:
                        _chat_log("-> spam branch")
                        _spam_cmd_head = inPuTMsG.strip().split()[0].lower().split("@")[0]
                        async def _spam_reply(_text, _XX=XX, _uid=uid, _cid=chat_id):
                            await safe_send_message(_XX, _text, _uid, _cid, key, iv)
                        if not is_bot_admin(uid):
                            _chat_log("spam command denied (not admin)")
                            async def _spam_deny(_reply=_spam_reply):
                                try:
                                    await _reply(TH.err("هذا الأمر خاص بالمالك والأدمنز فقط."))
                                except Exception:
                                    pass
                            asyncio.create_task(_spam_deny())
                        else:
                            _spam_is_owner = is_owner_uid(uid)
                            async def _run_spam(_msg=msg_raw, _reply=_spam_reply, _own=_spam_is_owner):
                                try:
                                    await MASJON_spamc.handle_command(_msg, _reply, _own)
                                except Exception as e:
                                    _chat_log(f"spam cmd error: {e!r}")
                                    await _reply(TH.err("صرا مشكل في أمر السبام."))
                            asyncio.create_task(_run_spam())

                    # ═══════════════════════════════════════════════
                    # اللاغ (المالك والأدمنز): /lag <team_code> [المدة]  /lagstop  /lagstatus  /lagmsg
                    # ═══════════════════════════════════════════════
                    elif inPuTMsG.strip().split()[:1] and inPuTMsG.strip().split()[0].lower().split("@")[0] in (
                            '/lag', '/lagid', '/laguid', '/lagfollow', '/lagstop', '/unlag', '/stoplag',
                            '/lagstatus', '/laginfo', '/lagmsg', '/lagmessages'):
                        _chat_log("-> lag branch")
                        desktop_note = ""
                        async def _lag_reply(_text, _XX=XX, _uid=uid, _cid=chat_id):
                            await safe_send_message(_XX, _text, _uid, _cid, key, iv)
                        if not is_bot_admin(uid):
                            # أوامر اللاغ خاصة بالمالك والأدمنز فقط
                            _chat_log("lag command denied (not admin)")
                            async def _lag_deny(_reply=_lag_reply):
                                try:
                                    await _reply(TH.err("هذا الأمر خاص بالمالك والأدمنز فقط."))
                                except Exception:
                                    pass
                            asyncio.create_task(_lag_deny())
                        else:
                            async def _run_lag(_msg=msg_raw, _reply=_lag_reply):
                                try:
                                    await MASJON_lag.lag.handle_command(_msg, _reply)
                                except Exception as e:
                                    _chat_log(f"lag cmd error: {e!r}")
                                    await _reply(TH.err("صرا مشكل في أمر اللاغ."))
                            asyncio.create_task(_run_lag())

                    # ═══════════════════════════════════════════════
                    # MUSIC / MIC:  /play <song>  /stop  /say <text>  /music
                    # ═══════════════════════════════════════════════
                    elif MASJON_music.is_music_command(inPuTMsG):
                        _chat_log("-> music branch")
                        async def _music_reply(_text, _XX=XX, _uid=uid, _cid=chat_id):
                            await safe_send_message(_XX, _text, _uid, _cid, key, iv)
                        try:
                            await MASJON_music.handle_command(
                                msg_raw, _music_reply, chat_id=chat_id, chat_type=XX, sender=uid)
                        except Exception as e:
                            _chat_log(f"music cmd error: {e!r}")
                            print(f"❌ Music command error: {e}")

                    # ═══════════════════════════════════════════════
                    # /5 - create a 5-player squad — ⭐ FULLY FIXED ⭐
                    # ═══════════════════════════════════════════════
                    elif inPuTMsG.split()[:1] == ['/join']:
                        parts = inPuTMsG.split()
                        target = parts[1] if len(parts) > 1 else str(uid)
                        if not target.isdigit():
                            note = TH.info("الطريقة: [FFD166]/join [F8FAFC]<uid>")
                        else:
                            # one request only; the squad leader has to accept it
                            pkt = await request_join_with_badge(int(target), 1048576, key, iv, region)
                            await SEndPacKeT(whisper_writer, online_writer, 'OnLine', pkt)
                            note = TH.ok(f"تبعث طلب الانضمام للسكواد تاع [FFD166]{target}[F8FAFC]. اقبلو من داخل اللعبة.")
                        await safe_send_message(XX, note, uid, chat_id, key, iv)

                    elif inPuTMsG.strip().startswith('/5') and not inPuTMsG.strip().startswith('/50'):
                        async def _run_team5(_uid=uid, _chat_id=chat_id, _XX=XX, _K=key, _V=iv, _region=region):
                            global _TEAM_LOCK
                            if _TEAM_LOCK is None:
                                _TEAM_LOCK = asyncio.Lock()
                            try:
                                await safe_send_message(
                                    _XX,
                                    TH.info("جاري إرسال طلب سكواد 5..."),
                                    _uid, _chat_id, _K, _V
                                )
                                if _TEAM_LOCK.locked():
                                    await safe_send_message(
                                        _XX, TH.warn("سكواد آخر راه يتجهّز، عاود جرّب بعد ثواني."),
                                        _uid, _chat_id, _K, _V
                                    )
                                    return
                                async with _TEAM_LOCK:
                                    # Step 1: Bot opens squad (bot = captain)
                                    PAc = await OpEnSq_new(_K, _V, _region)
                                    await SEndPacKeT(whisper_writer, online_writer, 'OnLine', PAc)
                                    await asyncio.sleep(1.2)

                                    # Step 2: Upgrade squad to 5 slots (captain = bot_uid)
                                    captain = int(bot_uid) if bot_uid else int(_uid)
                                    C = await cHSq_new(5, captain, _K, _V, _region)
                                    await SEndPacKeT(whisper_writer, online_writer, 'OnLine', C)
                                    print(f"[TEAM5] Upgrade packet sent with captain={captain}")
                                    await asyncio.sleep(1.2)

                                    # Step 3: Invite the admin (3 retries for packet loss)
                                    for attempt in range(3):
                                        V = await SEnd_InV_new(5, _uid, _K, _V, _region)
                                        await SEndPacKeT(whisper_writer, online_writer, 'OnLine', V)
                                        print(f"[TEAM5] Invite attempt {attempt+1} → uid={_uid} (region={_region})")
                                        await asyncio.sleep(0.8)

                                    await asyncio.sleep(0.8)

                                    # Step 4: Bot exits → admin becomes new captain
                                    E = await ExiT(None, _K, _V)
                                    await SEndPacKeT(whisper_writer, online_writer, 'OnLine', E)

                                    await safe_send_message(
                                        _XX,
                                        TH.msg(
                                            TH.ok("تفتح سكواد 5 لاعبين بنجاح!"),
                                            f"[B][C]{TH.GOLD}📩 تبعثت الدعوة بنجاح!",
                                        ),
                                        _uid, _chat_id, _K, _V
                                    )
                            except Exception as e:
                                print(f"Team5 error: {e}")
                                try:
                                    await safe_send_message(
                                        _XX,
                                        TH.err(f"مشكل في سكواد 5: {str(e)[:80]}"),
                                        _uid, _chat_id, _K, _V
                                    )
                                except Exception:
                                    pass
                        asyncio.create_task(_run_team5())


                    # ═══════════════════════════════════════════════
                    # /6 [UID] - سكواد 6 لاعبين (DRAGON s6 / 6s.py)
                    # ═══════════════════════════════════════════════
                    elif inPuTMsG.strip().split()[:1] == ['/6']:
                        _p6 = inPuTMsG.strip().split()
                        target6 = _p6[1] if len(_p6) > 1 else str(uid)
                        if not target6.isdigit():
                            await safe_send_message(
                                XX,
                                TH.info("الطريقة: [FFD166]/6 [F8FAFC][UID] — مثال: [FFD166]/6 123456789"),
                                uid, chat_id, key, iv
                            )
                        else:
                            async def _run_team6(_target=target6, _uid=uid, _chat_id=chat_id,
                                                 _XX=XX, _K=key, _V=iv):
                                global _TEAM_LOCK
                                if _TEAM_LOCK is None:
                                    _TEAM_LOCK = asyncio.Lock()
                                try:
                                    await safe_send_message(
                                        _XX,
                                        TH.msg(
                                            TH.info("جاري تجهيز سكواد 6 لاعبين وإرسال الدعوة..."),
                                            f"[B][C]{TH.GOLD}⏳ [F8FAFC]راقب الدعوة في اللعبة واقبلها بسرعة (خلال 6 ثواني) باش تولي أنت قائد السكواد.",
                                        ),
                                        _uid, _chat_id, _K, _V
                                    )
                                    if _TEAM_LOCK.locked():
                                        await safe_send_message(
                                            _XX, TH.warn("سكواد آخر راه يتجهّز، عاود جرّب بعد ثواني."),
                                            _uid, _chat_id, _K, _V
                                        )
                                        return
                                    async with _TEAM_LOCK:
                                        # 0) الخروج من أي سكواد حالي باش نفتحو سكواد جديد نظيف
                                        _E60 = await ExiT6(_K, _V)
                                        await SEndPacKeT(whisper_writer, online_writer, 'OnLine', _E60)
                                        await asyncio.sleep(0.6)
                                        # 1) فتح سكواد (OpenSq تاع 6s.py بالضبط)
                                        PAc6 = await OpenSq6(_K, _V)
                                        await SEndPacKeT(whisper_writer, online_writer, 'OnLine', PAc6)
                                        await asyncio.sleep(0.5)
                                        # 2) تحويل السكواد إلى 6 لاعبين (ChSq(6))
                                        captain6 = int(bot_uid) if bot_uid else int(_uid)
                                        C6 = await ChSq6(captain6, _K, _V)
                                        await SEndPacKeT(whisper_writer, online_writer, 'OnLine', C6)
                                        print(f"[TEAM6] ChSq(6) sent with captain={captain6}")
                                        await asyncio.sleep(0.5)
                                        # 3) دعوة اللاعب المستهدف (SendSq(1, target))
                                        V6 = await SendSq6(_target, _K, _V)
                                        _t6_sent = time.monotonic()
                                        await SEndPacKeT(whisper_writer, online_writer, 'OnLine', V6)
                                        print(f"[TEAM6] Invite sent → uid={_target}")
                                        # 3.1) نستنو رد السيرفر (ثانية وحدة كيما 6s.py) ونشوفو واش رفض الدعوة
                                        await asyncio.sleep(1.0)
                                        _t6_err = _last_online_err
                                        _t6_failed = bool(_t6_err and _t6_err[1] >= _t6_sent)
                                        if _t6_failed:
                                            # الدعوة مرفوضة (مثلاً كود 96) → نخرجو ديراكت من السكواد
                                            E6 = await ExiT6(_K, _V)
                                            await SEndPacKeT(whisper_writer, online_writer, 'OnLine', E6)
                                            print(f"[TEAM6] Invite refused code={_t6_err[0]} uid={_target}")
                                            await safe_send_message(
                                                _XX,
                                                TH.msg(
                                                    TH.err(f"ما قدرناش نبعثو الدعوة (كود {_t6_err[0]})."),
                                                    f"[B][C]{TH.CYAN}💡 [F8FAFC]تأكد بلي اللاعب [FFD166]{_target}[F8FAFC] راه أونلاين، في اللوبي، وموش في سكواد.",
                                                    f"[B][C]{TH.GOLD}🔁 [F8FAFC]من بعد عاود جرّب: [FFD166]/6 {_target}",
                                                ),
                                                _uid, _chat_id, _K, _V
                                            )
                                        else:
                                            # 4) الانتظار 5 ثواني زيادة (EXIT_DELAY تاع 6s.py) ثم الخروج باش المدعو يولي قائد
                                            await asyncio.sleep(5.0)
                                            E6 = await ExiT6(_K, _V)
                                            await SEndPacKeT(whisper_writer, online_writer, 'OnLine', E6)
                                            await safe_send_message(
                                                _XX,
                                                TH.msg(
                                                    TH.ok("تم إرسال دعوة سكواد 6 لاعبين! ✅"),
                                                    f"[B][C]{TH.GOLD}📩 [F8FAFC]الدعوة تبعثت للاعب [FFD166]{_target}[F8FAFC].",
                                                    f"[B][C]{TH.CYAN}👑 [F8FAFC]إذا قبلتها خلال المهلة، راك ولّيت قائد السكواد تاع 6.",
                                                ),
                                                _uid, _chat_id, _K, _V
                                            )
                                except Exception as e:
                                    print(f"Team6 error: {e}")
                                    try:
                                        await safe_send_message(
                                            _XX,
                                            TH.err(f"مشكل في سكواد 6: {str(e)[:80]}"),
                                            _uid, _chat_id, _K, _V
                                        )
                                    except Exception:
                                        pass
                            asyncio.create_task(_run_team6())


                    # ═══════════════════════════════════════════════
                    # /exit  /leave
                    # ═══════════════════════════════════════════════
                    elif inPuTMsG.startswith('/exit') or inPuTMsG.startswith('/leave'):
                        exit_message = TH.msg(
                            TH.ok("راني خارج من السكواد!"),
                            TH.info("تهلا في روحك، نشوفوك قريب! 👋"),
                        )
                        await safe_send_message(XX, exit_message, uid, chat_id, key, iv)
                        _msess = MASJON_music.resolve_session(chat_id, XX, uid)
                        async def leave_after_goodbye(w=whisper_writer, o=online_writer, u=uid,
                                                      _sess=_msess, _cid=chat_id, _XX=XX):
                            await MASJON_music.say_goodbye(_sess)
                            await SEndPacKeT(w, o, 'OnLine', await ExiT(u, key, iv))
                            MASJON_music.on_kicked(squad_id=(_cid if _XX != 2 else _sess.squad_id),
                                                   stop_music=True)
                            try:
                                MASJON_lag.lag.on_squad_left()
                            except Exception:
                                pass
                        asyncio.create_task(leave_after_goodbye())


                    else:
                        txt = inPuTMsG.strip()
                        # الرد على الرسائل الخاصة (خاص): أي كلام عادي يوصّل، البوت يجاوب بالأوامر
                        if XX == 2 and txt and not txt.startswith('/'):
                            now = time.time()
                            if now - _private_cooldown.get(str(uid), 0) >= 10:
                                _private_cooldown[str(uid)] = now
                                _chat_log(f"-> private text reply to {uid}")
                                await safe_send_message(
                                    XX,
                                    TH.msg(
                                        TH.ok("وصلتني رسالتك الخاصة!"),
                                        f"[B][C]{TH.CYAN}🤖 [F8FAFC]أنا بوت MASJON",
                                        TH.item("/help", "باش تشوف كامل الأوامر"),
                                        TH.item("/play <اسم أغنية>", "باش نشغّل لك أغنية 🎵"),
                                    ),
                                    uid, chat_id, key, iv
                                )
                        elif txt.startswith('/') and len(txt) > 2:
                            pass

            if chat_ka_task:
                chat_ka_task.cancel()
            writer.close()
            await writer.wait_closed()
            whisper_writer = None
        except Exception as e:
            print(f"Chat error: {ip}:{port} - {e}")
            if chat_ka_task:
                chat_ka_task.cancel()
            whisper_writer = None
        await asyncio.sleep(reconnect_delay)


# ═══════════════════════════════════════════════════════════════
# 9bot_core.py — Legacy Squad/Chat Packets
# ═══════════════════════════════════════════════════════════════


async def xSEndPrivate(Msg, target_uid, K, V, region="BD"):
    """رسالة خاصة (chat_type=2): المرسل=uid تاع البوت، المستقبل=uid اللاعب."""
    avatar = await xBunnEr()
    now = int(time.time())
    me = int(bot_uid) if bot_uid else int(target_uid)
    fields = {
        1: me, 2: int(target_uid), 3: 2, 4: Msg, 5: now,
        9: {
            1: "[F8FAFC]MASJON-Tᴄᴩ", 2: avatar, 3: 901048020, 4: 330,
            5: 1001000001, 8: "MASJON-Tᴄᴩ - C4", 10: 1, 11: 1, 13: {1: 2},
            14: {1: me, 2: 8, 3: b"\x01\x06\x02"},
            18: {1: me, 3: 6, 4: ""},
        },
        10: "en",
        13: {1: "", 2: 1, 3: 1},
        14: {1: {1: 1, 2: 4, 3: 15, 4: 1, 5: now, 6: str(region or "ME").upper()}},
    }
    Pk = (await CrEaTe_ProTo(fields)).hex()
    Pk = "080112" + await EnC_Uid(len(Pk) // 2, Tp='Uid') + Pk
    pkt = await GeneRaTePk(Pk, '1201', K, V)
    try:
        _chat_log(f"-> private send target={target_uid} len={len(pkt) if pkt else 0} head={pkt[:18].hex() if pkt else ''}")
    except Exception:
        pass
    return pkt


async def xSEndPrivateLegacy(Msg, target_uid, K, V, region="BD"):
    """صيغة خاصة قديمة (1=2=uid اللاعب) كخطة بديلة إذا الخادم رفض الصيغة الجديدة."""
    uid_t = int(target_uid)
    fields = {
        1: uid_t, 2: uid_t, 3: 2, 4: Msg, 5: 1735129800, 7: 2,
        9: {
            1: "[F8FAFC]MASJON-Tᴄᴩ", 2: int(await xBunnEr()), 3: 901048020, 4: 330,
            5: 1001000001, 8: "MASJON-Tᴄᴩ - C4", 10: 1, 11: 1, 13: {1: 2},
            14: {
                1: 12484827014, 2: 8,
                3: "\u0010\u0015\b\n\u000b\u0013\f\u000f\u0011\u0004\u0007\u0002\u0003\r\u000e\u0012\u0001\u0005\u0006"
            },
            12: 0,
        },
        10: "en", 13: {3: 1},
    }
    Pk = (await CrEaTe_ProTo(fields)).hex()
    Pk = "080112" + await EnC_Uid(len(Pk) // 2, Tp='Uid') + Pk
    pkt = await GeneRaTePk(Pk, '1201', K, V)
    try:
        _chat_log(f"-> private send LEGACY target={target_uid} len={len(pkt) if pkt else 0} head={pkt[:18].hex() if pkt else ''}")
    except Exception:
        pass
    return pkt


async def xSEndMsg(Msg, Tp, Tp2, id, K, V):
    feilds = {
        1: id, 2: Tp2, 3: Tp, 4: Msg, 5: 1735129800, 7: 2,
        9: {
            1: "[F8FAFC]MASJON-Tᴄᴩ", 2: int(await xBunnEr()), 3: 901048020, 4: 330,
            5: 1001000001, 8: "MASJON-Tᴄᴩ - C4", 10: 1, 11: 1, 13: {1: 2},
            14: {
                1: 12484827014, 2: 8,
                3: "\u0010\u0015\b\n\u000b\u0013\f\u000f\u0011\u0004\u0007\u0002\u0003\r\u000e\u0012\u0001\u0005\u0006"
            },
            12: 0
        },
        10: "en", 13: {3: 1}
    }
    Pk = (await CrEaTe_ProTo(feilds)).hex()
    Pk = "080112" + await EnC_Uid(len(Pk) // 2, Tp='Uid') + Pk
    return await GeneRaTePk(Pk, '1201', K, V)


async def xSEndMsgsQ(Msg, id, K, V, region="BD"):
    avatar = await xBunnEr()

    fields = {
        1: id,
        2: id,
        4: Msg,
        5: 1756580149,
        8: 904990072,
        9: {
            1: "[F8FAFC]MASJON-Tᴄᴩ",
            2: avatar,
            3: 2,
            4: 329,
            5: 1001000001,
            6: 66,
            7: 66,
            8: "MASJON-Tᴄᴩ - C4",
            9: 66,
            10: 66,
            11: 66,
            12: 66,
            13: {1: 68, 2: 67},
            14: {
                1: 1158053040,
                2: 8,
                3: b"\x10\x15\x08\x0A\x0B\x15\x0C\x0F\x11\x04\x07\x02\x03\x0D\x0E\x12\x01\x05\x06"
            }
        },
        10: "en",
        13: {66: 66, 66: 66},
        14: {
            11: {
                1: 3, 2: 7, 3: 170, 4: 999, 5: 1,
                6: region, 7: 2, 8: 2, 9: 2
            }
        }
    }

    Pk = (await CrEaTe_ProTo(fields)).hex()
    Pk = "080112" + await EnC_Uid(len(Pk) // 2, Tp='Uid') + Pk
    return await GeneRaTePk(Pk, '1201', K, V)


# ═══════════════════════════════════════════════════════════════
# END OF bot_core.py — MASJON-Tᴄᴩ
# © 2025 MASJON-Tᴄᴩ — All rights reserved
# ═══════════════════════════════════════════════════════════════

# ═══════════════════════════════════════════════════════════════
#   ★ MAIN (login + startup) ★
# ═══════════════════════════════════════════════════════════════

# Login credentials are stored separately in YOUR_UID_AND_PASSWORD.json
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "YOUR_UID_AND_PASSWORD.json")


def load_login_config():
    name = "YOUR_UID_AND_PASSWORD.json"
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as config_file:
            config = json.load(config_file)
    except FileNotFoundError:
        raise RuntimeError(f"الملف {name} ما تلقيناهاش.")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"JSON غير صالح في {name}: {exc}")

    uid = str(config.get("uid", "")).strip()
    password = str(config.get("pass", "")).strip()
    region_value = str(config.get("region", "")).strip()
    login_mode = str(config.get("login_mode", "auto")).strip().lower()
    if login_mode not in ("auto", "main", "alt"):
        login_mode = "auto"

    if not uid or not password or not region_value:
        raise RuntimeError(f"لازم {name} يحتوي على uid و pass و region (غير فارغين).")
    if uid.upper().startswith("PASTE") or password.upper().startswith("PASTE"):
        raise RuntimeError(f"افتح {name} وحط UID وكلمة السر تاعك أولاً.")

    return uid, password, region_value, login_mode


def log(level, message):
    icons = {
        "INFO":  ("\033[1;36m", "ℹ"),
        "OK":    ("\033[1;32m", "✔"),
        "WAIT":  ("\033[1;33m", "⏳"),
        "WARN":  ("\033[1;33m", "⚠"),
        "ERROR": ("\033[1;31m", "✘"),
        "BOT":   ("\033[1;35m", "★"),
    }
    color, icon = icons.get(level, ("\033[1;37m", "•"))
    reset = "\033[0m"
    ts = time.strftime("%H:%M:%S")
    _raw_print(f"\033[1;90m[{ts}]{reset} {color}{icon} {level:<5}{reset} │ {message}")


def print_banner():
    """Display MASJON TCP in large letters with brief information below."""
    os.system("cls" if os.name == "nt" else "clear")
    _raw_print()
    _raw_print(render("MASJON", colors=["red", "white"], align="center"))
    _raw_print(render("TCP", colors=["yellow", "white"], align="center"))
    _raw_print()
    _raw_print(f"\033[1;36m{'═' * 60}\033[0m")
    _raw_print(f"\033[1;33m{'MASJON TCP  •  PREMIUM'.center(60)}\033[0m")
    _raw_print(f"\033[1;36m{'═' * 60}\033[0m")
    _raw_print(f"\033[1;37m{'EVO  •  TEAM  •  MUSIC  •  ONLINE'.center(60)}\033[0m")
    _raw_print(f"\033[1;36m{'═' * 60}\033[0m")
    _raw_print(f"\033[1;35m{'© MASJON PREMIUM'.center(60)}\033[0m")
    _raw_print(f"\033[1;36m{'═' * 60}\033[0m")
    _raw_print()


def print_box(title, lines, color="\033[1;35m"):
    width = 58
    reset = "\033[0m"
    _raw_print(f"\n{color}┌{'─' * width}┐{reset}")
    _raw_print(f"{color}│{reset} {title.center(width - 1)}{color}│{reset}")
    _raw_print(f"{color}├{'─' * width}┤{reset}")
    for line in lines:
        _raw_print(f"{color}│{reset} {line:<{width - 1}}{color}│{reset}")
    _raw_print(f"{color}└{'─' * width}┘{reset}")


def print_line(title, value, icon="➤"):
    _raw_print(f"  {icon} \033[1;36m{title:<14}\033[0m : \033[1;33m{value}\033[0m")


# ═══════════════════════════════════════════════════════════════
#   ★ ACTIVE / OFFLINE STATUS NOTICE (friends + clan chat) ★
# ═══════════════════════════════════════════════════════════════

SERVER_URL = None
_bc_key = None
_bc_iv = None
_bc_clan_id = None
_bc_ready = False
_friend_cache = []

STATUS_ACTIVE_MSG = TH.msg(
    TH.title("MASJON", icon="🤖"),
    f"[B][C]{TH.GREEN}● [F8FAFC]الحالة: [34D399]خدّام ✅",
    f"[B][C]{TH.CYAN}ℹ️ [F8FAFC]MASJON معاكم، ما تخافوش",
    TH.footer(TH.CYAN, 18),
)
STATUS_OFFLINE_MSG = TH.msg(
    TH.title("MASJON", icon="🤖"),
    f"[B][C]{TH.RED}● [F8FAFC]الحالة: [F87171]طافي ❌",
    f"[B][C]{TH.MUTED}ℹ️ MASJON راه طافي دوك",
    TH.footer(TH.RED, 18),
)


def _bio_proto_bytes(bio_text: str) -> bytes:
    """UpdateSocialBasicInfo payload: {2: 17, 5: {}, 6: {}, 8: bio, 9: 1, 11: {}, 12: {}}."""
    def _vi(n):
        b = bytearray()
        while True:
            x = n & 0x7F
            n >>= 7
            b.append(x | 0x80 if n else x)
            if not n:
                return bytes(b)

    data = str(bio_text or "").encode("utf-8")
    out = bytearray()
    out += b"\x10" + _vi(17)                # field 2 = 17
    out += b"\x2a" + _vi(0)                 # field 5 = {}
    out += b"\x32" + _vi(0)                 # field 6 = {}
    out += b"\x42" + _vi(len(data)) + data  # field 8 = bio
    out += b"\x48" + _vi(1)                 # field 9 = 1
    out += b"\x5a" + _vi(0)                 # field 11 = {}
    out += b"\x62" + _vi(0)                 # field 12 = {}
    return bytes(out)


async def update_bot_bio(token, server_url, bio_text=BOT_BIO_TEXT):
    """تحديث البايو (Bio) تاع حساب البوت في اللعبة عبر UpdateSocialBasicInfo."""
    try:
        import MASJON_friends as _fr
        body = _bio_proto_bytes(bio_text)
        data = _fr._enc_body(body.hex())
        base = (server_url or "https://clientbp.ppmainecoonghj.com").strip().rstrip("/")
        if "loginbp" in base:
            base = base.replace("loginbp", "clientbp")
        if not base.startswith("http"):
            base = "https://" + base
        url = base + "/UpdateSocialBasicInfo"
        headers = {
            "Expect": "100-continue",
            "Authorization": f"Bearer {token}",
            "X-Unity-Version": "2018.4.11f1",
            "X-GA": "v1 1",
            "ReleaseVersion": "OB56",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 11; SM-A305F Build/RP1A.200720.012)",
            "Connection": "Keep-Alive",
            "Accept-Encoding": "gzip",
        }
        timeout = aiohttp.ClientTimeout(total=12)
        async with aiohttp.ClientSession(timeout=timeout) as ses:
            async with ses.post(url, headers=headers, data=data, ssl=False) as r:
                txt = await r.text(errors="replace")
                _chat_log(f"bio update -> HTTP {r.status} {txt[:60]!r}")
                print(f"{'✅' if r.status == 200 else '⚠'} Bio update HTTP {r.status}")
                return r.status == 200
    except Exception as e:
        _chat_log(f"bio update error: {e!r}")
        print(f"❌ bio update error: {e!r}")
        return False


async def fetch_friend_uids():
    """Best-effort download of the bot's friend list (GetFriend). Returns a list of UIDs."""
    if not ToKen or not bot_uid:
        return []
    # أولاً عبر FriendManager (نفس الطلب اللي مجرّب ويخدم) مع استثناء رقم البوت نفسه
    try:
        _names = await MASJON_friends.friends.fetch_friend_names()
        _uids = [str(u) for u in _names.keys() if str(u) != str(bot_uid)]
        if _uids:
            return _uids
    except Exception:
        pass
    try:
        from Pb2 import GetFriend_Res_pb2 as _gfr
    except Exception:
        return []
    kb = bytes([89, 103, 38, 116, 99, 37, 68, 69, 117, 104, 54, 37, 90, 99, 94, 56])
    ib = bytes([54, 111, 121, 90, 68, 114, 50, 50, 69, 51, 121, 99, 104, 106, 77, 37])
    enc_uid = Encrypt_ID(bot_uid)
    bodies = [f"08{enc_uid}1001", f"08{enc_uid}", "0801"]
    bases = [b for b in (SERVER_URL, "https://clientbp.ggblueshark.com") if b]
    headers = {
        "Authorization": f"Bearer {ToKen}", "X-Unity-Version": "2018.4.11f1",
        "X-GA": "v1 1", "ReleaseVersion": "OB56",
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": "Dalvik/2.1.0 (Linux; Android 9)",
    }
    for base in bases:
        url = base.rstrip("/") + "/GetFriend"
        if not url.startswith("http"):
            url = "https://" + url
        for body in bodies:
            try:
                cipher = AES.new(kb, AES.MODE_CBC, ib)
                data = cipher.encrypt(pad(bytes.fromhex(body), AES.block_size))
                timeout = aiohttp.ClientTimeout(total=10)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.post(url, headers=headers, data=data, ssl=False) as r:
                        if r.status != 200:
                            continue
                        raw = await r.read()
                msg = _gfr.GetFriend()
                msg.ParseFromString(raw)
                uids = [str(p.PlayerUid) for p in msg.PlayerList if p.PlayerUid]
                if uids:
                    return uids
            except Exception:
                continue
    return []


async def _send_status_notice(active):
    msg = STATUS_ACTIVE_MSG if active else STATUS_OFFLINE_MSG
    if not (whisper_writer and _bc_key and bot_uid):
        return
    delay = 0.5 if active else 0.12
    if _bc_clan_id:
        await safe_send_message(1, msg, bot_uid, _bc_clan_id, _bc_key, _bc_iv, max_retries=1)
        await asyncio.sleep(delay)
    for fid in list(_friend_cache):
        await safe_send_message(2, msg, fid, fid, _bc_key, _bc_iv, max_retries=1)
        await asyncio.sleep(delay)


async def startup_status_notice():
    global _bc_ready, _friend_cache
    await asyncio.sleep(6)
    try:
        for _try in range(4):
            _friend_cache = await fetch_friend_uids()
            if _friend_cache:
                break
            await asyncio.sleep(3)
        if not _friend_cache:
            print("⚠ Friend list not available - active notice goes to the clan chat only")
        await _send_status_notice(True)
        _bc_ready = True
    except Exception as e:
        print(f"❌ Active notice error: {e}")


async def offline_status_notice():
    global _bc_ready
    if not _bc_ready:
        return
    _bc_ready = False
    try:
        await asyncio.wait_for(_send_status_notice(False), timeout=10)
    except Exception:
        pass


async def MaiiiinE():
    global bot_uid, ToKen, region, _QUIET, SERVER_URL, _bc_key, _bc_iv, _bc_clan_id
    global _squad_chat_room, _squad_chat_owner
    _QUIET = False

    print_banner()
    try:
        Uid, Pw, REGION_PREF, LOGIN_MODE = load_login_config()
        set_bot_lang(REGION_PREF)
    except RuntimeError as e:
        log("ERROR", str(e))
        return

    log("INFO", "راه يبدا تسجيل الدخول...")
    log("INFO", f"المنطقة المستهدفة: {REGION_PREF}")

    result = None
    login_started = time.monotonic()
    method_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "MASJON_login_method.txt")
    methods = ["main", "alt"] if LOGIN_MODE == "auto" else [LOGIN_MODE]
    try:
        with open(method_file) as f:
            if LOGIN_MODE == "auto" and f.read().strip() == "alt":
                methods = ["alt", "main"]
    except OSError:
        pass
    for method in methods:
        try:
            if method == "main":
                engine = login_engine
            else:
                import MASJON_login_alt as engine
            result = await asyncio.wait_for(engine.do_login(Uid, Pw, REGION_PREF), 35)
        except Exception as e:
            log("ERROR", f"خطأ في تسجيل الدخول ({method}): {e!r}")
        if result:
            try:
                with open(method_file, "w") as f:
                    f.write(method)
            except OSError:
                pass
            break
        if method == "main":
            login_engine.vc_clear()
        log("WARN", f"فشل تسجيل الدخول ({method})")

    if not result:
        log("ERROR", "فشل تسجيل الدخول.")
        await asyncio.sleep(10)
        return

    bot_uid = result["bot_uid"]
    ToKen = result["token"]
    region = result["region"]

    key         = result["key"]
    iv          = result["iv"]
    timestamp   = result["timestamp"]
    online_ip   = result["online_ip"]
    online_port = result["online_port"]
    chat_ip     = result["chat_ip"]
    chat_port   = result["chat_port"]
    acc_name    = result["account_name"]
    clan_id     = result.get("clan_id")
    clan_data   = result.get("clan_data")

    os.system("cls" if os.name == "nt" else "clear")

    RESET  = "\033[0m"
    GREEN  = "\033[1;32m"
    PURPLE = "\033[1;35m"

    # ── Big MASJON banner + account info (the only things shown) ──
    _raw_print()
    _raw_print(render("MASJON", colors=["red", "white"], align="center"))
    _raw_print(render("TCP", colors=["yellow", "white"], align="center"))
    _raw_print()
    _raw_print(f"{PURPLE}{'═' * 60}{RESET}")
    _raw_print(f"\033[1;33m{'BOT ONLINE'.center(60)}\033[0m")
    _raw_print(f"{PURPLE}{'═' * 60}{RESET}")

    print_box("معلومات الحساب", [
        f"UID          : {result['bot_uid']}",
        f"الاسم        : {acc_name}",
        f"المنطقة      : {result['region']}",
        f"معرّف النادي  : {clan_id or 'ما كانش'}",
        f"المالك       : MASJON",
        f"وقت الدخول   : {time.monotonic() - login_started:.1f}s",
    ], GREEN)
    _raw_print()
    print_line("الحالة", "\033[1;32m● راه يخدم\033[0m")
    _raw_print()

    _QUIET = True
    MASJON_music.on_bot_online(bot_uid, region)
    try:
        asyncio.create_task(update_bot_bio(ToKen, result.get("server_url"), BOT_BIO_TEXT))
    except Exception as e:
        print(f"❌ bio init error: {e}")
    try:
        MASJON_friends.friends.configure(ToKen, result.get("server_url"), bot_uid, region)
        MASJON_friends.friends.start()
        asyncio.create_task(MASJON_friends.friends.ensure_owner_request(OWNER_UID))
    except Exception as e:
        print(f"❌ friends init error: {e}")
    try:
        MASJON_lag.lag.configure(region)
    except Exception as e:
        print(f"❌ lag init error: {e}")
    try:
        asyncio.create_task(MASJON_spamc.keepalive_loop())
    except Exception as e:
        print(f"❌ spam keepalive init error: {e}")
    SERVER_URL = result.get("server_url")
    _bc_key, _bc_iv = key, iv
    try:
        _bc_clan_id = int(clan_id) if clan_id else None
    except Exception:
        _bc_clan_id = None

    ChatAutH = create_auth_token_chat(
        int(result["bot_uid"]), result["token"],
        int(timestamp), key, iv, region=result["region"]
    )
    OnlineAutH, _ = build_ob55_online_auth(
        int(result["bot_uid"]), result["token"],
        int(timestamp), key, iv, region=result["region"]
    )

    # جلسة جديدة = ما كاينش غرفة سكواد حالية (باش ما نبعثوش auth لغرفة قديمة بعد relogin)
    _squad_chat_room = None
    _squad_chat_owner = None

    ready_event = asyncio.Event()
    t1 = asyncio.create_task(
        TcPChaT(
            chat_ip, chat_port, ChatAutH, key, iv,
            ready_event, result["region"],
            clan_id=clan_id,
            clan_data=clan_data,
        )
    )

    await ready_event.wait()
    await asyncio.sleep(1)

    t2 = asyncio.create_task(
        TcPOnLine(online_ip, online_port, key, iv, OnlineAutH)
    )
    t3 = asyncio.create_task(startup_status_notice())

    await asyncio.gather(t1, t2)


async def StarTinG():
    attempt = 0
    loop = asyncio.get_running_loop()
    main_task = asyncio.current_task()

    async def _graceful_exit():
        await offline_status_notice()
        main_task.cancel()

    def _on_signal():
        asyncio.ensure_future(_graceful_exit())

    for _sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(_sig, _on_signal)
        except (NotImplementedError, RuntimeError, ValueError):
            pass

    while True:
        attempt += 1
        try:
            log("BOT", f"Starting session #{attempt}")
            await asyncio.wait_for(MaiiiinE(), timeout=7 * 60 * 60)
        except asyncio.TimeoutError:
            await offline_status_notice()
            log("WARN", "Session ended. Restarting...")
            await asyncio.sleep(3)
        except asyncio.CancelledError:
            log("WARN", "Bot has been stopped.")
            return
        except KeyboardInterrupt:
            log("WARN", "Bot has been stopped.")
            sys.exit(0)
        except Exception as e:
            log("ERROR", f"Error: {e}")
            await asyncio.sleep(5)


if __name__ == '__main__':
    try:
        asyncio.run(StarTinG())
    except KeyboardInterrupt:
        print("\nBot has been stopped.")