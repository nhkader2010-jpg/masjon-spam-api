# -*- coding: utf-8 -*-
"""
MASJON TCP BOT — ميزة اللاغ (LaG Sq)
=====================================
حسابات اللاغ يدخلو للسكواد عبر team_code (JoinSquadByTeamCode) على ONLINE socket،
يأكدو شات السكواد (AutH_Chat 3) على CHAT socket، يبعثو رسالة ملوّنة يضبطها المالك،
ثم يخرجو بسرعة ويعاودو — كل حساب في خيط مستقل مع إعادة استعمال السوكيتات.

الأوامر (تظهر وتشتغل للمالك فقط — الفلترة في MASJON_bot.py):
    /lag <team_code> [المدة]   يبدا اللاغ على كود السكواد (المدة اختيارية: 30m / 2h / 10d)
    /lag <UID> [المدة]         وضع متابعة لاعب بالإيدي (9 أرقام فأكثر): كل ما يدخل لسكواد
                               و MASJON معاه، اللاغ يبدا تلقائياً على كود السكواد
    /lag uid <UID> [المدة]     متابعة لاعب بأي إيدي (حتى أقل من 9 أرقام)
    /lagid <UID> [المدة]       اختصار لوضع المتابعة
    /lagstop                   يوقف اللاغ (ويوقف وضع المتابعة)
    /lagstatus                 حالة اللاغ
    /lagmsg [list]             عرض رسائل اللاغ المضبوطة
    /lagmsg add <نص>           إضافة رسالة (لون تلقائي إذا ماكانش [C])
    /lagmsg del <رقم>          حذف رسالة من القائمة
    /lagmsg clear              مسح كل الرسائل
    /lagmsg reset              رجوع للرسائل الافتراضية
    /lagmsg on | off           تشغيل / إيقاف رسائل اللاغ في شات السكواد
"""

import asyncio
import base64
import copy
import json
import os
import random
import re
import socket
import threading
import time

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

import MASJON_core as login_engine
from MASJON_friends import parse_duration, fmt_duration

_HERE = os.path.dirname(os.path.abspath(__file__))
ACCOUNTS_FILE = os.path.join(_HERE, "MASJON_lag_accounts.json")
LOG_FILE = os.path.join(_HERE, "MASJON_lag_log.txt")
MESSAGES_FILE = os.path.join(_HERE, "MASJON_lag_messages.json")
SESSIONS_FILE = os.path.join(_HERE, "MASJON_lag_sessions.json")
FOLLOW_FILE = os.path.join(_HERE, "MASJON_lag_follow.json")

# ── توقيتات الدورة (سريعة) ──
# ملاحظة من التجارب الحية (probe42-53):
#  • أول دخول لحساب في جلسة جديدة يرجع 05 f4=6 (squad data) في ~0.3-0.5s.
#  • بعد ExiT، الحساب يبقى عضو في السكواد شوية (خروج معلّق: 2.5-13s)، وأي JoinSquadByTeamCode
#    في هاد الوقت يرجع خطأ 6 بلا ما يدخل. كي يتطبّق الخروج، أول محاولة دخول تنجح بصمت
#    (ترجع خطأ 6 أيضا!) والحساب يرجع عضو في ~0.5s. لهذا ما نعتمدوش على f4=6 في إعادة الدخول:
#    نبعثو ExiT مرة وحدة كل EXIT_EVERY، ونعاودو Join بمحاولات متباعدة (REJOIN_TRY_EVERY) بلا ExiT زايد.
#  • كل حساب يبقى يبعث رسائل الشات (حسب دوره في pacer) حتى أثناء نافذة إعادة الدخول.
SOCKET_TIMEOUT = 5
JOIN_WAIT = 2.4            # أقصى انتظار لرد 05 على أول Join (باش يجي f4=6)
JOIN_REPLY_WAIT = 0.40     # انتظار رد 05 على محاولات إعادة الدخول (err 6 عادة في ~0.1s)
AUTH_WAIT = 0.30           # انتظار خفيف لرد شات السكواد (f3=2) — ما نمنعوش الرسالة إذا ما جاش
AUTH_REFRESH = 7.0         # إعادة تأكيد شات السكواد كل 7 ثواني
MSG_ACK_WAIT = 0.75        # أقصى انتظار لتأكيد الرسالة (صدى 0x12 أو msg_ack)
EXIT_DELAY = 0.18          # انتظار قصير بعد ExiT (لتفريغ الردود)
EXIT_EVERY = 14.0          # كل حساب يخرج مرة كل ~14 ثانية
REJOIN_TRY_START = 0.80    # أول محاولة إعادة دخول بعد الخروج
REJOIN_TRY_EVERY = 1.10    # الفاصل بين محاولات إعادة الدخول (بلا سبام)
REJOIN_TRY_UNTIL = 11.5    # آخر محاولة إعادة دخول بعد الخروج
FIRST_STAGGER_MIN = 2.5    # أقل مدة بقاء في أول دورة (لتفريق خروج الحسابات)
RETRY_DELAY = 1.00         # راحة بعد فشل أول دخول
SILENT_PROBE_WAIT = 1.15   # بعد err6 في أول دخول: ننتظرو f4=18 (دخول بصمت) قبل ما نبعثو ExiT
FULL_DELAY = 0.70          # راحة إذا السكواد عامر (8) — نعاودو بسرعة كي تفرغ بلاصة
BAD_CODE_DELAY = 1.0       # راحة إذا كود الفريق غير صالح (79)
NO_RESP_DELAY = 0.60       # راحة إذا ما جاش رد على أول دخول
KA_INTERVAL = 2.5          # keepalive 0215 كل 2.5 ثانية
CONFIG_WAIT = 1.5          # انتظار config push (0x1d) بعد الاتصال
STARTUP_ALERT_AFTER = 8.0  # بعد بدء اللاغ: تنبيه للمالك إذا حتى حساب ما دخل

# ── إعدادات تسجيل الدخول ──
# alt يتحمل التوازي (12 حساب ~20s)، main لازم واحد بواحد وإلا يرجع Wrong UID/Password
LOGIN_CONCURRENCY = 12
LOGIN_TIMEOUT_ALT = 26.0
LOGIN_TIMEOUT_MAIN = 26.0
SESSION_CACHE_MAX_AGE = 12 * 3600  # صلاحية كاش الجلسات (ثواني) — worker يعاود relogin إذا ولّى
SESSION_MAX_AUTH_AGE = 240         # جلسة قديمة (>4 دقائق) = auth الشات يولي صامت → relogin إجباري عند /lag
SESSION_EXP_MARGIN = 600           # ثواني قبل انتهاء JWT نعتبرو الجلسة منتهية ونسجلو دخول جديد
RELOGIN_RETRY_COOLDOWN = 45.0      # راحة بين محاولات relogin الفاشلة (باش ما نضربوش سيرفر الدخول)
JWT_REFRESH_AHEAD = 2700           # المجدّد الخلفي: نجددو JWT إذا بقى لو أقل من 45 دقيقة
JWT_REFRESH_CHECK = 60             # كل قداش ثانية يفيق المجدّد الخلفي
JWT_REFRESH_RETRY = 300            # انتظار بعد فشل تجديد نفس الحساب
JWT_WORKER_MARGIN = 300            # حماية داخل العامل: تجديد إذا بقى أقل من 5 دقائق
_RELOGIN_LOCK = threading.Lock()   # كل تسجيلات الدخول متسلسلة (main لازم واحد بواحد)

# ── رسائل الشات ──
MSG_MIN_INTERVAL = 0.32    # أقل فاصل بين رسالة ورسالة (عبر كل الحسابات)
MAX_MSG_BYTES = 400        # أقصى حجم للرسالة بالبايت (UTF-8)
MAX_MESSAGES = 40
COLOR_PALETTE = ["FFD166", "38BDF8", "34D399", "F87171", "A78BFA", "22D3EE", "FBBF24", "FB7185"]
DEFAULT_MESSAGES = [
    "[B][C][FFD166]⚡ M A S J O N  L A G ⚡",
    "[B][C][38BDF8]🔥 السكواد راه يتلاغى... MASJON هنا 🔥",
    "[B][C][34D399]✅ MASJON BOT ⚡",
    "[B][C][A78BFA]👑 M A S J O N  T C P  B O T 👑",
]

# ── الخروج من السكواد ──
# "none": {1: 7, 2: {}}   |   "zero": {1: 7, 2: {1: 0}}   |   "uid": {1: 7, 2: {1: uid}}
EXIT_STYLE = "uid"
SEND_LEAVE_CHANNEL = False  # إرسال leave_channel_req (1215) بعد الخروج (اختياري)

_ERR_TEXT = {
    6: "الحساب في السكواد / الطلب معلّق (6)",
    8: "السكواد عامر (8)",
    60: "الحساب في سكواد بالفعل (60)",
    79: "كود الفريق غير صالح (79)",
}

# ── AES keys تاع بروتوكول اللعبة (نفس xAlInAs) ──
xK = bytes([52, 62, 33, 63, 68, 77, 70, 42, 52, 85, 43, 58, 84, 36, 46, 52])
xI = bytes([116, 114, 117, 49, 42, 101, 78, 33, 116, 73, 67, 46, 98, 125, 106, 126])


def _log(msg):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
    except Exception:
        pass


def _jwt_exp(jwt_token):
    """استخراج exp من JWT (بلا تحقق توقيع). ترجع 0 إذا ما قدرناش."""
    try:
        parts = str(jwt_token or "").split(".")
        if len(parts) < 2:
            return 0.0
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
        return float(data.get("exp") or 0)
    except Exception:
        return 0.0


# ─────────────────────────────────────────────
#  Protobuf / packet builders (sync)
# ─────────────────────────────────────────────
def _vr(n):
    d = []
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            b |= 0x80
        d.append(b)
        if not n:
            break
    return bytes(d)


def _pb(fields):
    p = bytearray()
    for f, v in fields.items():
        if isinstance(v, bool):
            p.extend(_vr((f << 3) | 0))
            p.extend(_vr(1 if v else 0))
        elif isinstance(v, int):
            p.extend(_vr((f << 3) | 0))
            p.extend(_vr(v))
        elif isinstance(v, str):
            d = v.encode("utf-8")
            p.extend(_vr((f << 3) | 2))
            p.extend(_vr(len(d)))
            p.extend(d)
        elif isinstance(v, (bytes, bytearray)):
            d = bytes(v)
            p.extend(_vr((f << 3) | 2))
            p.extend(_vr(len(d)))
            p.extend(d)
        elif isinstance(v, dict):
            d = _pb(v)
            p.extend(_vr((f << 3) | 2))
            p.extend(_vr(len(d)))
            p.extend(d)
        elif isinstance(v, list):
            for item in v:
                if isinstance(item, dict):
                    d = _pb(item)
                    p.extend(_vr((f << 3) | 2))
                    p.extend(_vr(len(d)))
                    p.extend(d)
    return bytes(p)


def _int_keys(obj):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            kk = int(k) if str(k).isdigit() else k
            out[kk] = _int_keys(v)
        return out
    if isinstance(obj, list):
        return [_int_keys(v) for v in obj]
    return obj


def _gen_pkt(pk_hex, prefix, key, iv):
    enc = AES.new(key, AES.MODE_CBC, iv).encrypt(pad(bytes.fromhex(pk_hex), 16))
    return bytes.fromhex(prefix) + len(enc).to_bytes(4, "big") + enc


# قالب JoinSquadByTeamCode (OB56) — مستخرج من AYAN_xC4 (كود الفريق placeholder "0000000")
_JOIN_TEMPLATE_JSON = r'''{"1":4,"2":{"4":"\u0001\u0007\t\n\u000b\u0012\u0019 '","5":"0000000","6":6,"8":1,"9":{"1":"08FFF3BE903F27DF0203110111110000006B0003006800169194106F13CF106E4676251411010404dfe9e8b5ca3ca4f96a3119c00000004f03060301cacfa16d","2":130,"3":"tY_S\u0013\b\u0001M\u0002\u0000T\u0000\u0005\u000e\b\t\u0002\u0000\u0003U\u0003\u0001V\u000fR\u000e\tRQ\u0002\u0004\u0005US\u0003XS\u0005\u0001\u0002\u0011\u0001\u0002JuTAEN\u001e\u0002\u001c\u0002\u001f\u0013\b\u0003M\u001cDbz_Q@}p_QOgsC\u001dYVI\u0004UAAj_ga\u0004\u0012\u0000K\u001d\u0007_t\u0019b\bCx\u0002UeGat\u001fTTCBLER`\u0006\u0001\r\f\u0012\u0006\u0005N^^\u0002acH~r\u0004_\u0003RO|\u000bcd_@~`Rnqrgh\n\u0015\nL\\Nh\u0000~G\u000et\u0000eb]VQ\u0006t^F[ZIGxCdZD\u000b\u0011\u0002OA~LP@\u000fcSDyATQApaT^{|wa]\\\u0001E\u000f\u0013\nJfxve}\u0004J\u0003c{YL\u0007^^yDYQf\bhe\u0005_wg\r\u0010\u0007\bEHpX@||\u0002Z\\uTGyA\u0001JP\u0005t~VkTE\u0000J\\\u000b\u0013\nMr\u0018zTzK}qE]vnvwROuheYvwduvQ\r\u001a\u0005M\u0006z\u001dfXfzvHFc~dXUz}O\u001aB\u0005t\u0002i\u001co_\u0004\u0012\u0003\u0007J\u0006b\u0003\u000eqlfvbEstgu~wB\u0001v@`yI\u0002ZPx\f\u0014\u0003NR\u0002yBZvuD_cd\u0004q]lH]\u0007bD}pCe\t\u0004t\n","4":"w^_R","6":11,"7":"\u0014\u0004aqrg\u0015\u0013","8":"1.126.7","9":3,"10":2,"11":"\u0003bbSQ6wxegh9qAdV2KyoVleA17yPmYF+yTnOrl+JMknmppeUBe5ZsiHueP2mZZ4KOs6b2Ail1S9z3qIeU9hGFZ2M6PP39/zjIc/RFVPAkgDagySswMVmYaPhkzU5IqNPow2843fyQUz9xI10NdMhl1WiI4Y6wCXBotiUS9wSgujQ4j0fWXUyklCxBWo8r27hyoGSVrPdTPXFMnJJpPRRFFmWqc3fWvMg+BNfxSRJOZRSrkzG0nNvSIJ4uZB2pqAlHIPEYx7bI6zsgwUVDiLZJKTUTyuCGbOd1DegDUFfazFesTG1LJknT5WhgzCsrBIy+f2l+LeJe5DW7wEwNaHambM7ECXcJcLIhB9kJJsW0tFvXkk3HSdcQ8N1K6wjSKWhpkW0kV8Zrjj0jkhS/7AZ6T9GJRIA827YDtTorBvbx1UkXjYrqYI1nSa2GaMexGnqlurc5DE3v1R+mUBI9GqmjEPgTSYVBxyeCdQMHaMXGtspAhvkiO84ToU87sP45pylDEfFOVoc/rcmdzWeqlYPsv6txKRtIHcb0cO+MoVShoU8ZUVRDF3znbqzVrscPIfplBaa79lwvQqzRubLl9XY="},"11":{"1":"IDC4","2":281,"3":"ME"},"13":"fr","16":"7OR\u0019","20":"\b\u0015","27":"\bH\u0010\u0003"}}'''
_JOIN_TEMPLATE = None


def _get_join_template():
    global _JOIN_TEMPLATE
    if _JOIN_TEMPLATE is None:
        _JOIN_TEMPLATE = _int_keys(json.loads(_JOIN_TEMPLATE_JSON))
    return copy.deepcopy(_JOIN_TEMPLATE)


def _join_packet(team_code, key, iv):
    """JoinSquadByTeamCode: {1:4, 2:{4:..., 5:team_code, 6:6, 8:1, 9:{...}, 11:{...}, ...}}"""
    tpl = _get_join_template()
    tpl[2][5] = str(team_code)
    return _gen_pkt(_pb(tpl).hex(), "0515", key, iv)


def _exit_packet(key, iv, uid=0):
    if EXIT_STYLE == "zero":
        fields = {1: 7, 2: {1: 0}}
    elif EXIT_STYLE == "uid":
        fields = {1: 7, 2: {1: int(uid or 0)}}
    else:
        fields = {1: 7, 2: {}}
    return _gen_pkt(_pb(fields).hex(), "0515", key, iv)


def _chat_auth_packet(t, uid, code, key, iv):
    """AutH_Chat: {1:T, 2:{1:uid, 3:"en", 4:chat_code}} prefix 1215"""
    fields = {1: int(t), 2: {1: int(uid), 3: "en", 4: str(code)}}
    return _gen_pkt(_pb(fields).hex(), "1215", key, iv)


def _leave_channel_packet(chat_code, key, iv, channel_type=3):
    fields = {1: 4, 2: {1: int(chat_code), 2: int(channel_type), 3: "en"}}
    return _gen_pkt(_pb(fields).hex(), "1215", key, iv)


_AVATARS = [
    902000126, 902000154, 902000003, 902027018, 902027027, 902039014,
    902040027, 902042011, 902048021, 902048018, 902000027, 902000078,
    902000013, 902000093, 902000100, 902000117, 902000111, 902000151,
    902000207, 902000203, 902027016, 902033016, 902055006, 902055003,
]


def _send_msg_packet(msg, chat_id, key, iv, region="ME"):
    """xSEndMsgsQ: رسالة شات السكواد (نفس بناء MASJON_bot) prefix 1201.
    chat_id = uid المالك (نفس MAIN: send_welcome(uid_g, ...)) مش chat_code الكبير."""
    fields = {
        1: chat_id,
        2: chat_id,
        4: msg,
        5: 1756580149,
        8: 904990072,
        9: {
            1: "[FFFFFF]MASJON",
            2: random.choice(_AVATARS),
            3: 2,
            4: 329,
            5: 1001000001,
            6: 66,
            7: 66,
            8: "MASJON - C4",
            9: 66,
            10: 66,
            11: 66,
            12: 66,
            13: {1: 68, 2: 67},
            14: {
                1: 1158053040,
                2: 8,
                3: b"\x10\x15\x08\x0A\x0B\x15\x0C\x0F\x11\x04\x07\x02\x03\x0D\x0E\x12\x01\x05\x06",
            },
        },
        10: "en",
        13: {66: 66},
        14: {
            11: {
                1: 3,
                2: 7,
                3: 170,
                4: 999,
                5: 1,
                6: str(region or "ME"),
                7: 2,
                8: 2,
                9: 2,
            }
        },
    }
    body = _pb(fields)
    inner = b"\x08\x01\x12" + _vr(len(body)) + body
    return _gen_pkt(inner.hex(), "1201", key, iv)


# ─────────────────────────────────────────────
#  Auth tokens (73xx online / 92xx chat) + keepalive
# ─────────────────────────────────────────────
def _sfx(region):
    reg = str(region or "ME").strip().upper()
    return "19" if reg in ("ID", "BD") else "14" if reg == "IND" else "15"


def _online_auth_token(sess, region):
    enc = AES.new(sess["key"], AES.MODE_CBC, sess["iv"]).encrypt(pad(sess["jwt"].encode("utf-8"), 16))
    ts = int(sess["ts"])
    return bytes.fromhex(
        f"73{_sfx(region)}{int(sess['uid']):016x}{ts:08x}00000000{ts:08x}{len(enc):08x}{enc.hex()}"
    )


def _chat_auth_token(sess, region):
    enc = AES.new(sess["key"], AES.MODE_CBC, sess["iv"]).encrypt(pad(sess["jwt"].encode("utf-8"), 16))
    ts = int(sess["ts"])
    return bytes.fromhex(
        f"92{_sfx(region)}{int(sess['uid']):016x}{ts:08x}{len(enc):08x}{enc.hex()}"
    )


def _to_bytes(v):
    if isinstance(v, str):
        try:
            return bytes.fromhex(v)
        except Exception:
            return v.encode()
    return v


def _tune_sock(s):
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    except Exception:
        pass
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 30)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
    except Exception:
        pass


# ─────────────────────────────────────────────
#  Frame parsing (server → client: [type 1B][len 4B BE][payload])
# ─────────────────────────────────────────────
def _read_varint(buf, i):
    shift = 0
    val = 0
    n = len(buf)
    while i < n:
        b = buf[i]
        i += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, i
        shift += 7
        if shift > 70:
            raise ValueError("varint too long")
    raise ValueError("varint truncated")


def _iter_fields(buf):
    i = 0
    n = len(buf)
    while i < n:
        key, i = _read_varint(buf, i)
        fnum = key >> 3
        wt = key & 7
        if fnum <= 0:
            raise ValueError("bad field")
        if wt == 0:
            v, i = _read_varint(buf, i)
            yield fnum, wt, v
        elif wt == 1:
            if i + 8 > n:
                raise ValueError("truncated fixed64")
            v = buf[i:i + 8]
            i += 8
            yield fnum, wt, v
        elif wt == 2:
            ln, i = _read_varint(buf, i)
            if i + ln > n:
                raise ValueError("truncated bytes")
            v = buf[i:i + ln]
            i += ln
            yield fnum, wt, v
        elif wt == 5:
            if i + 4 > n:
                raise ValueError("truncated fixed32")
            v = buf[i:i + 4]
            i += 4
            yield fnum, wt, v
        else:
            raise ValueError(f"bad wire type {wt}")


def _parse_squad05(payload):
    """يفكّ باكت 05 (online): squad data / error / event.
    Returns dict(kind, owner, chat_code, squad, team, err, f4) or None."""
    top = {}
    try:
        for f, wt, v in _iter_fields(bytes(payload)):
            if f == 5 and wt == 2:
                top["5"] = v
            elif wt == 0 and f not in top:
                top[f] = v
    except Exception:
        return None
    out = {"kind": "event", "owner": None, "chat_code": None, "squad": None,
           "team": None, "err": None, "f4": top.get(4)}
    if 3 in top and "5" not in top:
        out["kind"] = "error"
        out["err"] = top[3]
        return out

    def _scan_squad(blob):
        vals = {}
        for f2, wt2, v2 in _iter_fields(blob):
            if f2 in (1, 17) and wt2 == 0:
                vals[f2] = v2
            elif f2 == 11 and wt2 == 2:
                vals[11] = v2.decode("utf-8", "replace")
            elif f2 == 31 and wt2 == 2:
                vals[31] = v2.decode("utf-8", "replace")
        if vals.get(1) and vals.get(17) and vals.get(31):
            return vals
        return None

    blob5 = top.get("5")
    if isinstance(blob5, (bytes, bytearray)):
        found = None
        try:
            found = _scan_squad(blob5)
        except Exception:
            found = None
        if found is None:
            # بعض الباكتات يكون فيها dict متداخل (مثل 5.data.5)
            try:
                for f2, wt2, v2 in _iter_fields(bytes(blob5)):
                    if wt2 == 2 and len(v2) >= 8:
                        try:
                            found = _scan_squad(v2)
                        except Exception:
                            found = None
                        if found:
                            break
            except Exception:
                found = None
        if found:
            out.update(kind="squad", owner=found[1], chat_code=found[17],
                       squad=found[31], team=found.get(11))
            return out
    if 3 in top:
        out["kind"] = "error"
        out["err"] = top[3]
        return out
    return out


def _raw_fields_multi(data):
    """يفك protobuf خام ويرجع dict {field: [values...]} (يحافظ على الحقول المتكررة)."""
    out = {}
    i = 0
    n = len(data)
    while i < n:
        try:
            key, i = _read_varint(data, i)
        except Exception:
            break
        fn = key >> 3
        wt = key & 7
        if fn <= 0:
            break
        if wt == 0:
            try:
                v, i = _read_varint(data, i)
            except Exception:
                break
        elif wt == 2:
            try:
                ln, i = _read_varint(data, i)
            except Exception:
                break
            if i + ln > n:
                break
            v = bytes(data[i:i + ln])
            i += ln
        elif wt == 1:
            if i + 8 > n:
                break
            v = bytes(data[i:i + 8])
            i += 8
        elif wt == 5:
            if i + 4 > n:
                break
            v = bytes(data[i:i + 4])
            i += 4
        else:
            break
        out.setdefault(fn, []).append(v)
    return out


def parse_squad_roster(payload):
    """يستخرج (team_code, set(uids)) من باكت 05 تاع السكواد (بما فيها لائحة الأعضاء)."""
    team_code = None
    uids = set()
    try:
        top = _raw_fields_multi(bytes(payload))
        subcmd = top.get(4, [None])[0]
        team_objs = []
        for f5 in top.get(5, []):
            if not isinstance(f5, (bytes, bytearray)):
                continue
            mf = _raw_fields_multi(bytes(f5))
            team_objs.append(mf)
            for f1 in mf.get(1, []):
                if isinstance(f1, (bytes, bytearray)):
                    sub_f1 = _raw_fields_multi(bytes(f1))
                    if subcmd == 12:
                        for v in sub_f1.get(1, []):
                            if isinstance(v, int) and v > 100000:
                                uids.add(str(v))
                    else:
                        team_objs.append(sub_f1)
        for obj in team_objs:
            for code_b in obj.get(11, []):
                if isinstance(code_b, (bytes, bytearray)):
                    s = bytes(code_b).decode("utf-8", "ignore").strip()
                    if s.isdigit() and len(s) == 7:
                        team_code = s
            for m in obj.get(6, []):
                if isinstance(m, (bytes, bytearray)):
                    mm = _raw_fields_multi(bytes(m))
                    for v in mm.get(1, []):
                        if isinstance(v, int) and v > 100000:
                            uids.add(str(v))
                            break
    except Exception:
        pass
    return team_code, uids


def _parse_chat_ctrl(payload):
    """باكتات الشات القصيرة (type 0x12، كل الحقول varint):
    08<uid> 1012 1802 = chat auth OK | 08<uid> 1012 1806 = رسالة تسجّلت"""
    try:
        vals = {}
        for f, wt, v in _iter_fields(bytes(payload)):
            if wt != 0:
                return None
            vals[f] = v
            if len(vals) > 6:
                return None
        if vals.get(2) == 18 and 3 in vals:
            return "auth_ok" if vals[3] == 2 else "msg_ack" if vals[3] == 6 else f"f3={vals[3]}"
    except Exception:
        pass
    return None


def _decode_chat_msg(payload):
    """يفك رسالة شات 0x12 (DecodeWhisper) ويرجع (uid, msg) ولا None."""
    try:
        from Pb2 import DEcwHisPErMsG_pb2 as _dw
        pr = _dw.DecodeWhisper()
        pr.ParseFromString(bytes(payload))
        return int(pr.Data.uid), str(pr.Data.msg)
    except Exception:
        return None


# ─────────────────────────────────────────────
#  Socket helpers (worker thread owns its session sockets)
# ─────────────────────────────────────────────
def _close_sockets(sess):
    for k in ("on_sock", "ch_sock"):
        s = sess.get(k)
        if s is not None:
            try:
                s.close()
            except Exception:
                pass
        sess[k] = None
    sess["on_buf"] = bytearray()
    sess["ch_buf"] = bytearray()


def _maybe_keepalive(sess):
    now = time.time()
    ka = b"\x02" + bytes.fromhex(_sfx(sess.get("region")))
    for skey, tkey in (("on_sock", "last_on_ka"), ("ch_sock", "last_ch_ka")):
        s = sess.get(skey)
        if s is None:
            continue
        if now - sess.get(tkey, 0.0) >= KA_INTERVAL:
            sess[tkey] = now
            try:
                s.sendall(ka)
            except Exception:
                pass


def _recv_frames(sess, which, timeout, stop_event=None, until=None):
    """يقرأ frames من سوكيت on/ch لمدة timeout كأقصى حد. يرجع (frames, status)
    status: ok | eof | error | closed | stopped"""
    skey = "on_sock" if which == "on" else "ch_sock"
    bkey = "on_buf" if which == "on" else "ch_buf"
    sock = sess.get(skey)
    if sock is None:
        return [], "closed"
    buf = sess.get(bkey)
    if buf is None:
        buf = bytearray()
        sess[bkey] = buf
    frames = []
    status = "ok"
    deadline = time.time() + max(0.0, float(timeout))
    while True:
        while len(buf) >= 5:
            ftype = buf[0]
            flen = int.from_bytes(buf[1:5], "big")
            if flen > 2_000_000:
                buf.clear()
                status = "error"
                break
            if len(buf) < 5 + flen:
                break
            payload = bytes(buf[5:5 + flen])
            del buf[:5 + flen]
            frames.append((ftype, payload))
            if until is not None and until(ftype, payload):
                return frames, status
        if status != "ok":
            return frames, status
        remain = deadline - time.time()
        if remain <= 0:
            break
        if stop_event is not None and stop_event.is_set():
            return frames, "stopped"
        _maybe_keepalive(sess)
        try:
            sock.settimeout(min(0.12, max(0.01, remain)))
            data = sock.recv(65536)
        except socket.timeout:
            continue
        except Exception:
            status = "error"
            break
        if not data:
            status = "eof"
            break
        buf.extend(data)
    return frames, status


def _send_raw(sess, which, pkt):
    sock = sess.get("on_sock" if which == "on" else "ch_sock")
    if sock is None:
        raise OSError("not connected")
    sock.settimeout(SOCKET_TIMEOUT)
    sock.sendall(pkt)


def _connect_sockets(sess, stop_event):
    """يفتح chat + online sockets، يعمل auth، ويستنى config push تاع online."""
    _close_sockets(sess)
    region = sess.get("region") or "ME"
    if not sess.get("chat_ip") or not sess.get("chat_port"):
        return False
    # 1) chat socket
    try:
        cs = socket.create_connection((sess["chat_ip"], int(sess["chat_port"])), timeout=8)
        cs.settimeout(2.0)
        _tune_sock(cs)
        cs.sendall(_chat_auth_token(sess, region))
        sess["ch_sock"] = cs
        sess["ch_buf"] = bytearray()
        sess["last_ch_ka"] = time.time()
        time.sleep(0.05)
    except Exception:
        sess["ch_sock"] = None
        return False
    # 2) online socket
    try:
        os_sock = socket.create_connection((sess["online_ip"], int(sess["online_port"])), timeout=8)
        os_sock.settimeout(2.0)
        _tune_sock(os_sock)
        os_sock.sendall(_online_auth_token(sess, region))
        sess["on_sock"] = os_sock
        sess["on_buf"] = bytearray()
        sess["last_on_ka"] = time.time()
    except Exception:
        _close_sockets(sess)
        return False
    # 3) انتظار config push (0x1d / باكت كبير) باش يكون الحساب واجد للعمليات
    deadline = time.time() + CONFIG_WAIT
    ready = False
    last_st = "ok"
    while time.time() < deadline and not stop_event.is_set():
        fr, last_st = _recv_frames(sess, "on", min(0.2, max(0.01, deadline - time.time())), stop_event)
        for ft, pl in fr:
            if ft == 0x1d or len(pl) > 5000:
                ready = True
        if ready or last_st in ("eof", "error", "closed"):
            break
    # تفريغ أولي لسوكيت الشات
    _recv_frames(sess, "ch", 0.06, stop_event)
    if sess.get("on_sock") is None or sess.get("ch_sock") is None or last_st in ("eof", "error", "closed"):
        # السيرفر سدّ الاتصال فوراً (جلسة منتهية / مطرودة) → اتصال فاشل، باش يوصل العامل لـ relogin
        _close_sockets(sess)
        return False
    if not ready:
        # حتى إذا ما جاش config، نكمل (بعض السيرفرات ما تبعثوش)
        pass
    return True


def _reconnect_chat(sess, stop_event):
    region = sess.get("region") or "ME"
    old = sess.get("ch_sock")
    if old is not None:
        try:
            old.close()
        except Exception:
            pass
    sess["ch_sock"] = None
    sess["ch_buf"] = bytearray()
    if not sess.get("chat_ip") or not sess.get("chat_port"):
        return False
    try:
        cs = socket.create_connection((sess["chat_ip"], int(sess["chat_port"])), timeout=8)
        cs.settimeout(2.0)
        _tune_sock(cs)
        cs.sendall(_chat_auth_token(sess, region))
        sess["ch_sock"] = cs
        sess["ch_buf"] = bytearray()
        sess["last_ch_ka"] = time.time()
        time.sleep(0.05)
        _recv_frames(sess, "ch", 0.05, stop_event)
        return True
    except Exception:
        sess["ch_sock"] = None
        return False


# ─────────────────────────────────────────────
#  رسائل اللاغ (ملف الإعدادات MASJON_lag_messages.json)
# ─────────────────────────────────────────────
class LagMessageStore:
    def __init__(self, path=MESSAGES_FILE):
        self.path = path
        self._lock = threading.RLock()
        self.enabled = True
        self.messages = list(DEFAULT_MESSAGES)
        self._loaded = False

    @staticmethod
    def _clean(raw):
        text = str(raw or "").replace("\r", " ").replace("\n", " ").strip()
        if len(text.encode("utf-8")) > MAX_MSG_BYTES:
            out = ""
            for ch in text:
                if len((out + ch).encode("utf-8")) > MAX_MSG_BYTES:
                    break
                out += ch
            text = out.rstrip()
        return text

    def load(self):
        with self._lock:
            self._loaded = True
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    self.enabled = bool(data.get("enabled", True))
                    msgs = data.get("messages")
                    if isinstance(msgs, list):
                        cleaned = []
                        for m in msgs:
                            c = self._clean(m)
                            if c:
                                cleaned.append(c)
                        self.messages = cleaned[:MAX_MESSAGES]
            except FileNotFoundError:
                pass
            except Exception as e:
                _log(f"load messages error: {e!r}")
            return self.messages

    def save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"enabled": bool(self.enabled), "messages": list(self.messages)},
                          f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            _log(f"save messages error: {e!r}")

    def snapshot(self):
        with self._lock:
            if not self._loaded:
                self.load()
            return bool(self.enabled), list(self.messages)

    def add(self, raw_text):
        with self._lock:
            if not self._loaded:
                self.load()
            text = self._clean(raw_text)
            if not text:
                return False, "النص فارغ."
            if len(self.messages) >= MAX_MESSAGES:
                return False, f"القائمة عامرة ({MAX_MESSAGES} رسالة). امسح وحدة بـ /lagmsg del."
            if "[c]" not in text.lower():
                color = COLOR_PALETTE[len(self.messages) % len(COLOR_PALETTE)]
                text = self._clean(f"[B][C][{color}]{text}")
            self.messages.append(text)
            self.save()
            return True, text

    def delete(self, idx):
        with self._lock:
            if not self._loaded:
                self.load()
            if idx < 1 or idx > len(self.messages):
                return False, None
            removed = self.messages.pop(idx - 1)
            self.save()
            return True, removed

    def clear(self):
        with self._lock:
            if not self._loaded:
                self.load()
            self.messages = []
            self.save()

    def reset(self):
        with self._lock:
            self.messages = list(DEFAULT_MESSAGES)
            self.enabled = True
            self._loaded = True
            self.save()

    def set_enabled(self, flag):
        with self._lock:
            if not self._loaded:
                self.load()
            self.enabled = bool(flag)
            self.save()


_HEX_COLOR_RE = re.compile(r"(\[c\])(?:\[?([0-9a-fA-F]{6})\]?)", re.IGNORECASE)


def _message_color(text):
    """يرجع كود اللون (HEX) اللي بعد [C] ولا None."""
    m = _HEX_COLOR_RE.search(str(text or ""))
    return m.group(2).upper() if m else None


def _recolor_message(text, color):
    """يكتب لون جديد بعد [C] مع الحفاظ على [B][C][HEX]... (لون يتبدل كل مرة)."""
    color = str(color or "").strip().upper()
    text = str(text or "")
    if not color:
        return text
    new_text, n = _HEX_COLOR_RE.subn(lambda m: f"{m.group(1)}[{color}]", text, count=1)
    if n:
        return new_text
    m = re.search(r"\[c\]", text, re.IGNORECASE)
    if m:
        return text[:m.end()] + f"[{color}]" + text[m.end():]
    return f"[B][C][{color}]{text}"


def _claim_message(pacer, store):
    """يأخذ رسالة من القائمة إذا جاء الدور (pacer مشترك بين كل الحسابات).
    اللون يتبدل مع كل رسالة (دوران على COLOR_PALETTE) وما يعاودش نفس لون المخزّن."""
    enabled, msgs = store.snapshot()
    if not enabled or not msgs:
        return None
    now = time.time()
    with pacer["lock"]:
        if now < pacer["next_ts"]:
            return None
        idx = pacer["idx"] % len(msgs)
        pacer["idx"] += 1
        text = msgs[idx]
        old_color = _message_color(text)
        n_pal = len(COLOR_PALETTE)
        color = None
        for _ in range(n_pal):
            ci = int(pacer.get("color_idx") or 0)
            cand = COLOR_PALETTE[ci % n_pal]
            pacer["color_idx"] = ci + 1
            if not old_color or cand.upper() != old_color:
                color = cand
                break
        if color is None:
            color = COLOR_PALETTE[0]
        pacer["next_ts"] = now + float(pacer.get("interval") or MSG_MIN_INTERVAL)
        return _recolor_message(text, color)


# ─────────────────────────────────────────────
#  Worker (خيط واحد لكل حساب)
# ─────────────────────────────────────────────
def _set_stat(stats, stats_lock, uid, **kw):
    with stats_lock:
        st = stats.setdefault(uid, {"cycles": 0, "msgs": 0, "joined": 0, "error": None})
        st.update(kw)


def _relogin_sync(sess, stop_event=None, skip_if_fresh=0.0):
    """إعادة تسجيل دخول كاملة لحساب لاغ (تتستعمل من خيط العامل ولا المجدّد الخلفي).
    skip_if_fresh>0: إذا الجلسة راه تجددت من جهة أخرى (باقي أكثر من هاد الثواني) ما نعاودوش.
    """
    acc_uid = sess.get("acc_uid")
    acc_pass = sess.get("acc_pass")
    region = sess.get("region") or "ME"
    if not acc_uid or not acc_pass:
        return None

    # main engine لازم واحد بواحد → كل تسجيلات الدخول متسلسلة بين الخيوط
    while not _RELOGIN_LOCK.acquire(timeout=0.25):
        if stop_event is not None and stop_event.is_set():
            return None
    try:
        if skip_if_fresh and _jwt_exp(sess.get("jwt")) - time.time() > skip_if_fresh:
            return sess.get("uid")

        async def _do():
            engines = [("main", login_engine)]
            try:
                import MASJON_login_alt as _alt_engine
                engines.append(("alt", _alt_engine))
            except Exception as _e:
                _log(f"relogin alt import error: {_e!r}")
            for _round in range(2):
                if _round:
                    await asyncio.sleep(0.8)
                for _ename, _engine in engines:
                    if stop_event is not None and stop_event.is_set():
                        return None
                    try:
                        res = await asyncio.wait_for(_engine.do_login(acc_uid, acc_pass, region), 25)
                    except Exception as e:
                        _log(f"relogin error ({_ename}) {acc_uid} round={_round + 1}: {e!r}")
                        res = None
                    if res:
                        return res
            return None

        try:
            res = asyncio.run(_do())
        except Exception as e:
            _log(f"relogin failed {acc_uid}: {e!r}")
            res = None
        if not res:
            return None
        try:
            chat_ip = res.get("chat_ip")
            chat_port = int(res.get("chat_port") or 0)
            if not chat_ip or not chat_port:
                chat_ip = res.get("remote_chat_ip") or chat_ip
                chat_port = int(res.get("remote_chat_port") or res.get("chat_port") or 0)
            _close_sockets(sess)
            sess["uid"] = int(res["bot_uid"])
            sess["jwt"] = res["token"]
            sess["ts"] = int(res["timestamp"])
            sess["key"] = _to_bytes(res["key"])
            sess["iv"] = _to_bytes(res["iv"])
            sess["online_ip"] = res["online_ip"]
            sess["online_port"] = int(res["online_port"])
            sess["chat_ip"] = chat_ip
            sess["chat_port"] = chat_port
            sess["name"] = res.get("account_name") or sess.get("name") or ""
            # جيل جديد للجلسة: العامل لي يستعملها يلاحظ التبديل ويعاود يبني الباكتات والسياق
            sess["gen"] = int(sess.get("gen") or 0) + 1
            return sess["uid"]
        except Exception as e:
            _log(f"relogin session build error {acc_uid}: {e!r}")
            return None
    finally:
        try:
            _RELOGIN_LOCK.release()
        except Exception:
            pass


async def _acquire_login_lock_async():
    """حجز _RELOGIN_LOCK من داخل asyncio بلا ما نبلوكيو الـ event loop."""
    while not _RELOGIN_LOCK.acquire(blocking=False):
        await asyncio.sleep(0.05)


def _worker(sess, team_code, stats, stats_lock, stop_event, store, pacer, initial_stay=None):
    """خيط حساب لاغ واحد.
    المراحل:
      1) أول دخول مؤكد (05 f4=6) باش نعرفو owner/chat_code → auth الشات.
      2) حلقة دائمة: إرسال رسائل الشات حسب الدور (pacer) + ExiT مرة كل EXIT_EVERY
         + نافذة إعادة دخول بمحاولات Join متباعدة (بلا ExiT زايد وبلا سبام).
    """
    uid = sess["uid"]
    local_gen = int(sess.get("gen") or 0)
    region = sess.get("region") or "ME"
    try:
        join_pkt = _join_packet(team_code, sess["key"], sess["iv"])
        exit_pkt = _exit_packet(sess["key"], sess["iv"], uid)
    except Exception as e:
        _set_stat(stats, stats_lock, uid, error=f"build: {str(e)[:60]}")
        return
    with stats_lock:
        stats.setdefault(uid, {"cycles": 0, "msgs": 0, "joined": 0, "error": None})
    logged_codes = set()
    join_logged = False
    msg_log_count = 0
    chat_authed = False
    auth_fail_logged = False

    def _log_err_once(code, text):
        if code not in logged_codes:
            logged_codes.add(code)
            _log(f"lag join refused uid={uid} team={team_code} code={code} ({text})")

    def _exit_and_wait(wait=EXIT_DELAY, chat_code=None):
        try:
            _send_raw(sess, "on", exit_pkt)
            if SEND_LEAVE_CHANNEL and chat_code:
                try:
                    _send_raw(sess, "ch", _leave_channel_packet(chat_code, sess["key"], sess["iv"]))
                except Exception:
                    pass
            _recv_frames(sess, "on", wait, stop_event)
            return True
        except Exception:
            _close_sockets(sess)
            return False

    def _chat_auth(ctx, wait=AUTH_WAIT, attempts=1):
        """إرسال AutH_Chat(3) والانتظار على auth_ok. أول محاولة بعد join غالباً يتجاهلها السيرفر → attempts>1."""
        owner, chat_code = ctx
        key, iv = sess["key"], sess["iv"]
        chat_ok = False
        tries = max(1, int(attempts or 1))
        for _att in range(tries):
            if stop_event.is_set():
                break
            cst = "ok"
            try:
                _recv_frames(sess, "ch", 0.008, stop_event)
                _send_raw(sess, "ch", _chat_auth_packet(3, owner, chat_code, key, iv))
                c_deadline = time.time() + wait
                while time.time() < c_deadline and not stop_event.is_set():
                    fr, cst = _recv_frames(sess, "ch", min(0.06, max(0.01, c_deadline - time.time())), stop_event)
                    for ft, pl in fr:
                        if ft == 0x12 and _parse_chat_ctrl(pl) == "auth_ok":
                            chat_ok = True
                            break
                    if chat_ok:
                        break
                    if cst in ("eof", "error", "closed"):
                        break
                if chat_ok:
                    break
                if cst in ("eof", "error", "closed") or sess.get("ch_sock") is None:
                    if not _reconnect_chat(sess, stop_event):
                        break
                elif _att + 1 < tries:
                    time.sleep(0.06)
            except Exception:
                try:
                    if not _reconnect_chat(sess, stop_event):
                        break
                except Exception:
                    break
        return chat_ok

    def _chat_auth_warmup(ctx, tries=3, gap=0.40, settle=0.30):
        """إرسال AutH_Chat عدة مرات مثل البوت الرئيسي: أول auth بعد join غالباً ما يكفيش
        للسيرفر باش يقبل الرسائل (1807)، فنعاودو 3 مرات ونستناو شوية قبل أول رسالة."""
        ok = False
        for _i in range(max(1, int(tries))):
            if _i:
                if stop_event.wait(gap):
                    break
            if _chat_auth(ctx, 0.28, 1):
                ok = True
        if settle:
            stop_event.wait(settle)
        return ok

    def _build_ctx(info, do_auth=True, auth_wait=AUTH_WAIT, auth_attempts=3, warmup=False):
        nonlocal chat_authed
        owner, chat_code = info.get("owner"), info.get("chat_code")
        if not owner or not chat_code:
            return None
        ctx = (int(owner), int(chat_code))
        if do_auth:
            if warmup:
                chat_authed = _chat_auth_warmup(ctx, tries=3, gap=0.40, settle=0.30)
            else:
                chat_authed = _chat_auth(ctx, auth_wait, auth_attempts)
        return ctx

    def _is_delivery_frame(t, p):
        if t != 0x12:
            return False
        ctrl = _parse_chat_ctrl(p)
        if ctrl == "msg_ack":
            return True
        if ctrl is None:
            dec = _decode_chat_msg(p)
            return bool(dec and dec[0] == uid)
        return False

    def _send_message(text, ctx):
        nonlocal msg_log_count, chat_authed, last_auth_ts, auth_fail_logged
        _owner, chat_code = ctx
        key, iv = sess["key"], sess["iv"]
        try:
            if not chat_authed:
                # أول auth بعد join يمكن يتجاهلو السيرفر → نعاودو قبل الإرسال باش الرسالة تخرج فعلاً
                chat_authed = _chat_auth(ctx, 0.45, 3)
                last_auth_ts = time.time()
                if not chat_authed and not auth_fail_logged:
                    auth_fail_logged = True
                    _log(f"lag chat auth failed uid={uid} chat={chat_code} (token too old or room gone)")
            mp = _send_msg_packet(text, _owner, key, iv, region)
            _send_raw(sess, "ch", mp)
            fr_ack, _ = _recv_frames(sess, "ch", MSG_ACK_WAIT, stop_event, until=_is_delivery_frame)
            msg_ack = False
            delivered = False
            ctrls = []
            for ft, pl in fr_ack:
                if ft == 0x12:
                    ctrls.append(_parse_chat_ctrl(pl) or "msg")
                if ft == 0x1e:
                    # ACK أولي من السيرفر (08<uid>101e2008) → تأكيد استلام مبدئي
                    try:
                        _vals = {f: v for f, wt, v in _iter_fields(bytes(pl)) if wt == 0}
                        if _vals.get(1) == uid:
                            msg_ack = True
                    except Exception:
                        pass
                    continue
                if ft != 0x12:
                    continue
                ctrl = _parse_chat_ctrl(pl)
                if ctrl == "msg_ack":
                    msg_ack = True
                elif ctrl == "auth_ok":
                    chat_authed = True
                elif ctrl is None:
                    dec = _decode_chat_msg(pl)
                    if dec and dec[0] == uid:
                        delivered = True
            if msg_log_count < 3:
                msg_log_count += 1
                _log(f"lag msg sent uid={uid} chat={chat_code} delivered={delivered} ack={msg_ack} ctrls={ctrls} text={text[:70]!r}")
            return 2 if delivered else 1
        except Exception as e:
            if msg_log_count < 3:
                msg_log_count += 1
                _log(f"lag msg error uid={uid} chat={chat_code}: {e!r}")
            try:
                chat_authed = False
                _reconnect_chat(sess, stop_event)
            except Exception:
                pass
            return 0

    def _wait_reply(timeout, accept_push=False, ignore_errors=False):
        """يقرأ 05 حتى timeout. يرجع (kind, value): ('squad', info) / ('error', code) / ('closed', None) / (None, None).
        accept_push=True (المرحلة 1 فقط): f4=18 لي فيه نفس الكود = دخلنا بصمت (بعد ExiT قديم)."""
        deadline = time.time() + timeout
        status = "ok"
        while time.time() < deadline and not stop_event.is_set():
            fr, status = _recv_frames(sess, "on", min(0.18, max(0.01, deadline - time.time())), stop_event)
            pending_err = None
            for ft, pl in fr:
                if ft != 0x05:
                    continue
                info = _parse_squad05(pl)
                if not info:
                    continue
                if info["kind"] == "squad":
                    f4 = info.get("f4")
                    if f4 == 6 and str(info.get("team") or "") == str(team_code):
                        return "squad", info
                    if (accept_push and f4 == 18 and info.get("owner") and info.get("chat_code")
                            and str(info.get("team") or "") == str(team_code)):
                        return "squad", info
                    continue
                if info["kind"] == "error":
                    if ignore_errors:
                        continue
                    if pending_err is None:
                        pending_err = info.get("err")
            if pending_err is not None:
                return "error", pending_err
            if status in ("eof", "error", "closed"):
                return "closed", None
        return None, None

    def _on_joined(info):
        """تسجيل دخول مؤكد/بصمت للسكواد (المرحلة 1): نبنيو ctx الشات ونبداو المرحلة 2. يرجع True إذا نجح."""
        nonlocal chat_ctx, last_auth_ts, next_exit_at, first_join_fails, no_resp_streak, join_logged, stale_exit_sent, disconnect_streak
        ctx = _build_ctx(info, do_auth=True, auth_wait=AUTH_WAIT, warmup=True)
        if ctx is None:
            return False
        chat_ctx = ctx
        last_auth_ts = time.time()
        with stats_lock:
            stats[uid]["joined"] = int(stats[uid].get("joined") or 0) + 1
            stats[uid]["error"] = None
        if not join_logged:
            join_logged = True
            _log(f"lag joined uid={uid} team={team_code} owner={ctx[0]} chat={ctx[1]}")
        stay = initial_stay if initial_stay is not None else EXIT_EVERY
        stay = max(1.0, min(float(stay), EXIT_EVERY))
        next_exit_at = time.time() + stay
        first_join_fails = 0
        no_resp_streak = 0
        disconnect_streak = 0
        stale_exit_sent = False
        return True

    next_relogin_at = 0.0

    def _relogin_refresh(reason, val=None, reset_ctx=False):
        """relogin كامل (main ثم alt) وتحديث uid/join_pkt/exit_pkt. يرجع True إلا نجح.
        reset_ctx=True: إذا نجح نرجّعو العامل للمرحلة 1 (إعادة دخول كاملة للسكواد بجلسة جديدة)."""
        nonlocal uid, join_pkt, exit_pkt, first_join_fails, disconnect_streak, stale_exit_sent, no_resp_streak, next_relogin_at
        nonlocal chat_ctx, chat_authed, local_gen
        now = time.time()
        if now < next_relogin_at:
            return False
        _log(f"lag relogin uid={uid} reason={reason}" + (f" code={val}" if val is not None else ""))
        new_uid = _relogin_sync(sess, stop_event)
        if new_uid is None:
            # فشل: نستناو شوية قبل ما نعاودو (ما نضربوش سيرفر الدخول كل ثانية)
            next_relogin_at = time.time() + RELOGIN_RETRY_COOLDOWN
            disconnect_streak = 0
            return False
        next_relogin_at = 0.0
        if new_uid != uid:
            with stats_lock:
                stats[new_uid] = stats.pop(uid, {"cycles": 0, "msgs": 0, "joined": 0, "error": None})
            uid = new_uid
        local_gen = int(sess.get("gen") or 0)
        try:
            join_pkt = _join_packet(team_code, sess["key"], sess["iv"])
            exit_pkt = _exit_packet(sess["key"], sess["iv"], uid)
        except Exception:
            pass
        first_join_fails = 0
        disconnect_streak = 0
        no_resp_streak = 0
        stale_exit_sent = False
        if reset_ctx:
            chat_ctx = None
            chat_authed = False
        try:
            _mgr = globals().get("lag")
            if _mgr is not None:
                _mgr._save_session_cache()
        except Exception:
            pass
        return True

    chat_ctx = None
    last_auth_ts = 0.0
    next_exit_at = 0.0
    in_join_window = False
    next_join_try = 0.0
    join_window_end = 0.0
    first_join_fails = 0
    no_resp_streak = 0
    disconnect_streak = 0      # اتصالات فاشلة/مقطوعة متتالية في المرحلة 1 → relogin (جلسة كاش قديمة/منتهية)
    stale_exit_sent = False   # في المرحلة 1: بعثنا ExiT مرة وحدة بعد err6 (باش ما نعيدوهش كل محاولة)

    while not stop_event.is_set():
        # 0) المجدّد الخلفي بدّل الجلسة (relogin) → نعاودو نبنيو الباكتات والسياق
        cur_gen = int(sess.get("gen") or 0)
        if cur_gen != local_gen:
            local_gen = cur_gen
            new_uid = int(sess.get("uid") or uid)
            if new_uid != uid:
                with stats_lock:
                    stats[new_uid] = stats.pop(uid, {"cycles": 0, "msgs": 0, "joined": 0, "error": None})
                uid = new_uid
            try:
                join_pkt = _join_packet(team_code, sess["key"], sess["iv"])
                exit_pkt = _exit_packet(sess["key"], sess["iv"], uid)
            except Exception as e:
                _set_stat(stats, stats_lock, uid, error=f"build: {str(e)[:60]}")
                if stop_event.wait(0.2):
                    break
                continue
            _close_sockets(sess)
            chat_ctx = None
            chat_authed = False
            last_auth_ts = 0.0
            next_exit_at = 0.0
            in_join_window = False
            next_join_try = 0.0
            join_window_end = 0.0
            first_join_fails = 0
            no_resp_streak = 0
            disconnect_streak = 0
            stale_exit_sent = False
            _log(f"lag session updated uid={uid} team={team_code} gen={local_gen}")

        # 0b) حماية: JWT قريب ينتهي ولا انتهى → تجديد قبل ما يطيح الاتصال
        exp_now = _jwt_exp(sess.get("jwt"))
        if exp_now and time.time() >= exp_now - JWT_WORKER_MARGIN and time.time() >= next_relogin_at:
            _relogin_refresh("jwt_expiring", int(exp_now - time.time()), reset_ctx=True)

        # 1) اتصال
        if sess.get("on_sock") is None or sess.get("ch_sock") is None:
            if not _connect_sockets(sess, stop_event):
                disconnect_streak += 1
                _set_stat(stats, stats_lock, uid, error="connect failed")
                if disconnect_streak >= 2:
                    if chat_ctx is None:
                        _relogin_refresh("connect_failed")
                    else:
                        # المرحلة 2: الجلسة انتهت/انطردت → relogin وإعادة دخول كاملة للسكواد
                        _relogin_refresh("connect_failed_p2", reset_ctx=True)
                if stop_event.wait(0.30):
                    break
                continue
            # ملاحظة: ما نصفرش disconnect_streak هنا — اتصال TCP ناجح + طرد فوري (جلسة منتهية)
            # لازم يتحسب فشل متتالي باش يوصل لـ relogin. يتصفّر غير في _on_joined / بعد relogin.
            if chat_ctx is not None:
                # اتصال جديد: نعاودو auth الشات ونحضّرو نافذة دخول
                chat_authed = _chat_auth(chat_ctx, 0.15, 2)
                last_auth_ts = time.time()
                now_r = time.time()
                in_join_window = True
                next_join_try = now_r + 0.15
                join_window_end = now_r + REJOIN_TRY_UNTIL
                next_exit_at = now_r + EXIT_EVERY
                continue

        # 2) أول دخول مؤكد: لازم نشوفو f4=6 باش نعرفو owner/chat_code
        if chat_ctx is None:
            _recv_frames(sess, "on", 0.015, stop_event)
            try:
                _send_raw(sess, "on", join_pkt)
            except Exception:
                _close_sockets(sess)
                _set_stat(stats, stats_lock, uid, error="online send failed")
                if stop_event.wait(0.15):
                    break
                continue
            kind, val = _wait_reply(JOIN_WAIT, accept_push=True)
            if kind == "closed" or sess.get("on_sock") is None:
                _close_sockets(sess)
                _set_stat(stats, stats_lock, uid, error="online disconnected")
                disconnect_streak += 1
                if disconnect_streak >= 2:
                    _relogin_refresh("disconnected")
                if stop_event.wait(0.15):
                    break
                continue
            if kind == "squad":
                if _on_joined(val):
                    continue
                _set_stat(stats, stats_lock, uid, error="join response incomplete")
                if stop_event.wait(RETRY_DELAY):
                    break
                continue
            if kind == "error":
                if val == 79:
                    text = _ERR_TEXT.get(79)
                    _set_stat(stats, stats_lock, uid, error=text)
                    _log_err_once(79, text)
                    if stop_event.wait(BAD_CODE_DELAY):
                        break
                    continue
                if val == 8:
                    text = _ERR_TEXT.get(8)
                    _set_stat(stats, stats_lock, uid, error=text)
                    _log_err_once(8, text)
                    if stop_event.wait(FULL_DELAY):
                        break
                    continue
                # 6 / 60 / غيرها: يمكن الحساب باقي في سكواد قديم، ولا يمكن الدخول تمّ بصمت
                # (err6 كاذب) ويجي f4=18 بنفس كود الفريق ~0.5-0.9s بعد الرد → نستنّاو قبل ExiT!
                first_join_fails += 1
                text = _ERR_TEXT.get(val, f"join error {val}")
                _set_stat(stats, stats_lock, uid, error=text)
                _log_err_once(val, text)
                k2, v2 = _wait_reply(SILENT_PROBE_WAIT, accept_push=True, ignore_errors=True)
                if k2 == "squad" and _on_joined(v2):
                    continue
                if k2 == "closed":
                    _close_sockets(sess)
                    _set_stat(stats, stats_lock, uid, error="online disconnected")
                    if stop_event.wait(0.15):
                        break
                    continue
                if not stale_exit_sent:
                    _exit_and_wait(0.10)
                    stale_exit_sent = True
                if first_join_fails >= 4 and (first_join_fails - 4) % 4 == 0:
                    # جلسة قديمة عالقة في سكواد → نعاودو تسجيل الدخول كامل
                    _relogin_refresh("stuck", val)
                if stop_event.wait(RETRY_DELAY):
                    break
                continue
            # timeout بلا رد
            no_resp_streak += 1
            _set_stat(stats, stats_lock, uid, error="no join response")
            # relogin ما يفيدش هنا (جلسة جديدة = نفس النتيجة) → نخليو المحاولات خفيفة وبطيئة
            wait = NO_RESP_DELAY * (2 if no_resp_streak >= 3 else 1)
            if no_resp_streak >= 6:
                wait = 3.0
            if stop_event.wait(wait):
                break
            continue

        # 3) عندنا ctx: دورة ExiT/إعادة دخول + إرسال الرسائل
        owner, chat_code = chat_ctx

        # 3a) ExiT tick
        now = time.time()
        if now >= next_exit_at:
            if not _exit_and_wait(EXIT_DELAY, chat_code=chat_code):
                _set_stat(stats, stats_lock, uid, error="exit send failed")
                if stop_event.wait(0.15):
                    break
                continue
            t_exit = time.time()
            next_exit_at = t_exit + EXIT_EVERY
            in_join_window = True
            next_join_try = t_exit + REJOIN_TRY_START
            join_window_end = t_exit + REJOIN_TRY_UNTIL
            no_resp_streak = 0
            with stats_lock:
                stats[uid]["cycles"] = int(stats[uid].get("cycles") or 0) + 1
                stats[uid]["error"] = None
            continue

        # 3b) محاولات إعادة الدخول بعد الخروج
        now = time.time()
        if in_join_window:
            if now > join_window_end:
                in_join_window = False
            elif now >= next_join_try:
                next_join_try = now + REJOIN_TRY_EVERY
                try:
                    _send_raw(sess, "on", join_pkt)
                except Exception:
                    _close_sockets(sess)
                    _set_stat(stats, stats_lock, uid, error="online send failed")
                    in_join_window = False
                    if stop_event.wait(0.15):
                        break
                    continue
                kind, val = _wait_reply(JOIN_REPLY_WAIT)
                if kind == "closed" or sess.get("on_sock") is None:
                    _close_sockets(sess)
                    _set_stat(stats, stats_lock, uid, error="online disconnected")
                    in_join_window = False
                    if stop_event.wait(0.15):
                        break
                    continue
                if kind == "squad":
                    # تأكيد دخول جديد (نادر) → نحدّث السياق ونعاودو auth
                    ctx = _build_ctx(val, do_auth=True, auth_wait=AUTH_WAIT)
                    if ctx is not None:
                        chat_ctx = ctx
                        last_auth_ts = time.time()
                        owner, chat_code = ctx
                        with stats_lock:
                            stats[uid]["joined"] = int(stats[uid].get("joined") or 0) + 1
                            stats[uid]["error"] = None
                        _log(f"lag rejoin confirmed uid={uid} team={team_code} owner={ctx[0]} chat={ctx[1]}")
                    in_join_window = False
                elif kind == "error":
                    if val == 79:
                        text = _ERR_TEXT.get(79)
                        _set_stat(stats, stats_lock, uid, error=text)
                        _log_err_once(79, text)
                    elif val == 8:
                        text = _ERR_TEXT.get(8)
                        _set_stat(stats, stats_lock, uid, error=text)
                        _log_err_once(8, text)
                    elif val in (6, 60):
                        # عادي: إما الخروج مازال معلّق أو الدخول تم بصمت → نكملو المحاولات
                        pass
                    else:
                        text = _ERR_TEXT.get(val, f"join error {val}")
                        _set_stat(stats, stats_lock, uid, error=text)
                        _log_err_once(val, text)
                else:
                    no_resp_streak += 1
                    _set_stat(stats, stats_lock, uid, error="no join response")
                continue

        # 3c) إرسال رسالة إذا جاء دورها (حتى أثناء نافذة إعادة الدخول)
        text = _claim_message(pacer, store)
        if text:
            if time.time() - last_auth_ts >= AUTH_REFRESH or not chat_authed:
                chat_authed = _chat_auth(chat_ctx, 0.20, 2)
                last_auth_ts = time.time()
            res_send = _send_message(text, chat_ctx)
            if res_send:
                with stats_lock:
                    stats[uid]["msgs"] = int(stats[uid].get("msgs") or 0) + 1
                    if res_send == 2:
                        stats[uid]["delivered"] = int(stats[uid].get("delivered") or 0) + 1
            continue

        # 3d) ما كاين حتى دور → نقراو شوية باش نخليو السوكيتات حية ونلتقطو أي تحديث
        fr, st_on = _recv_frames(sess, "on", 0.03, stop_event)
        for ft, pl in fr:
            if ft != 0x05:
                continue
            info = _parse_squad05(pl)
            if info and info["kind"] == "squad" and info.get("f4") in (6, 18) and str(info.get("team") or "") == str(team_code):
                if info.get("owner") and info.get("chat_code"):
                    new_ctx = (int(info["owner"]), int(info["chat_code"]))
                    if new_ctx != chat_ctx:
                        chat_ctx = new_ctx
                        chat_authed = _chat_auth(chat_ctx, 0.20, 2)
                        last_auth_ts = time.time()
        _, st_ch = _recv_frames(sess, "ch", 0.01, stop_event)
        if st_on in ("eof", "error", "closed"):
            _close_sockets(sess)
            _set_stat(stats, stats_lock, uid, error="online disconnected")
            in_join_window = False
            continue
        if st_ch in ("eof", "error", "closed") and sess.get("ch_sock") is not None:
            _reconnect_chat(sess, stop_event)
            chat_authed = _chat_auth(chat_ctx, 0.15, 2)
            last_auth_ts = time.time()

    # خروج أخير (best effort) قبل غلق السوكيتات باش الحساب ما يبقاش في السكواد
    if chat_ctx is not None and sess.get("on_sock") is not None:
        try:
            _send_raw(sess, "on", exit_pkt)
            time.sleep(0.05)
        except Exception:
            pass
    _close_sockets(sess)


# ─────────────────────────────────────────────
#  LagManager
# ─────────────────────────────────────────────
class LagManager:
    def __init__(self):
        self.region = "ME"
        self.accounts = []
        self.sessions = []
        self.failed = {}          # acc_uid -> last error
        self.team_code = None
        self.running = False
        # وضع متابعة لاعب بالإيدي (UID)
        self.follow_uid = None
        self.follow_duration = None
        self.last_squad = None    # آخر حالة سكواد شافها البوت الرئيسي
        self._last_invite = (None, 0.0)
        self._follow_last_try = (None, 0.0)
        self._follow_lock = asyncio.Lock()
        self.stop_event = threading.Event()
        self.threads = []
        self.stats = {}
        self.stats_lock = threading.Lock()
        self._cache_lock = threading.Lock()
        self._last_refresh_try = {}      # acc_uid -> آخر محاولة تجديد JWT (backoff)
        self._refresher = None
        self._refresher_stop = threading.Event()
        self._lock = asyncio.Lock()
        self._timer = None
        self._alert_task = None
        self._reply_cb = None
        self._loaded = False
        self._cache_loaded = False
        self.messages = LagMessageStore()
        self.pacer = {"lock": threading.Lock(), "next_ts": 0.0, "idx": 0, "interval": MSG_MIN_INTERVAL}

    def configure(self, region):
        self.region = str(region or "ME").upper()
        self.load_accounts()
        self.messages.load()
        self._load_session_cache()
        self._load_follow()
        self.start_refresher()

    # ── المجدّد التلقائي لـ JWT (خيط خلفي) ──
    def start_refresher(self):
        if self._refresher is not None and self._refresher.is_alive():
            return
        self._refresher_stop.clear()
        t = threading.Thread(target=self._refresher_loop, name="lag-jwt-refresher", daemon=True)
        self._refresher = t
        t.start()
        _log("jwt refresher started")

    def _jwt_remaining(self, s):
        """الثواني الباقية لـ JWT (ولا None إذا ما قدرناش نقراوه)."""
        exp = _jwt_exp(s.get("jwt"))
        if exp:
            return exp - time.time()
        ts = int(s.get("ts") or 0)
        if ts:
            return (ts + 8 * 3600) - time.time()
        return None

    def _refresh_expiring_sessions(self):
        """يجدّد الجلسات لي قرب ينتهي الـ JWT تاعها (حتى إذا اللاغ ماكانش خدام)."""
        sessions = list(self.sessions)
        accs = {s.get("acc_uid") for s in sessions}
        for k in list(self._last_refresh_try):
            if k not in accs:
                self._last_refresh_try.pop(k, None)
        for s in sessions:
            acc = s.get("acc_uid")
            if not acc or not s.get("acc_pass"):
                continue
            rem = self._jwt_remaining(s)
            if rem is None or rem > JWT_REFRESH_AHEAD:
                continue
            if time.time() - float(self._last_refresh_try.get(acc) or 0) < JWT_REFRESH_RETRY:
                continue
            self._last_refresh_try[acc] = time.time()
            old_exp = _jwt_exp(s.get("jwt"))
            t0 = time.time()
            _log(f"jwt refresh start acc={acc} remaining={int(rem)}s")
            # skip_if_fresh: إذا تجددت من جهة أخرى (worker) ما نعاودوش
            new_uid = _relogin_sync(s, skip_if_fresh=JWT_REFRESH_AHEAD - 300)
            if new_uid is None:
                _log(f"jwt refresh failed acc={acc} (retry in {JWT_REFRESH_RETRY}s)")
                continue
            new_exp = _jwt_exp(s.get("jwt"))
            if old_exp and new_exp and new_exp <= old_exp:
                continue  # تجددت من جهة أخرى (worker) ولا ما تبدلش الـ exp
            _log(f"jwt refresh ok acc={acc} uid={new_uid} in {time.time() - t0:.1f}s "
                 f"new_remaining={int((new_exp or 0) - time.time())}s")
            try:
                self._save_session_cache()
            except Exception as e:
                _log(f"jwt refresh cache save error: {e!r}")

    def _refresher_loop(self):
        while not self._refresher_stop.is_set():
            try:
                if not self._loaded:
                    self.load_accounts()
                if not self._cache_loaded:
                    self._load_session_cache()
                self._refresh_expiring_sessions()
            except Exception as e:
                _log(f"jwt refresher error: {e!r}")
            self._refresher_stop.wait(JWT_REFRESH_CHECK)

    # ── وضع متابعة لاعب بالإيدي (UID) ──
    def _load_follow(self):
        try:
            with open(FOLLOW_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            uid = str(data.get("uid") or "").strip()
            if uid.isdigit():
                self.follow_uid = uid
                dur = data.get("duration")
                self.follow_duration = float(dur) if dur else None
                _log(f"follow config loaded: uid={uid} duration={self.follow_duration}")
        except FileNotFoundError:
            pass
        except Exception as e:
            _log(f"follow load error: {e!r}")

    def _save_follow(self):
        try:
            tmp = FOLLOW_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"uid": self.follow_uid, "duration": self.follow_duration,
                           "saved_at": time.time()}, f, ensure_ascii=False, indent=1)
            os.replace(tmp, FOLLOW_FILE)
        except Exception as e:
            _log(f"follow save error: {e!r}")

    def _clear_follow(self):
        had = bool(self.follow_uid)
        self.follow_uid = None
        self.follow_duration = None
        self._follow_last_try = (None, 0.0)
        try:
            os.remove(FOLLOW_FILE)
        except FileNotFoundError:
            pass
        except Exception as e:
            _log(f"follow clear error: {e!r}")
        return had

    def note_invite(self, owner_uid, code=None):
        """يسجّل آخر دعوة سكواد مقبولة (تستعملها متابعة الإيدي)."""
        try:
            self._last_invite = (str(owner_uid), time.monotonic())
        except Exception:
            pass
        if self.follow_uid and str(owner_uid) == str(self.follow_uid):
            _log(f"follow invite from {owner_uid} code={str(code)[:14]}")

    def on_squad_left(self, chat_code=None):
        if self.last_squad and (chat_code is None or str(self.last_squad.get("chat_code")) == str(chat_code)):
            self.last_squad = None

    @classmethod
    def _raw_has_value(cls, obj, needle, depth=0):
        """يبحث إذا الإيدي المتابع موجود في أي حقل من باكت السكواد (قائد/عضو/داعي)."""
        if depth > 9:
            return False
        if isinstance(obj, dict):
            for v in obj.values():
                if cls._raw_has_value(v, needle, depth + 1):
                    return True
            return False
        if isinstance(obj, list):
            for v in obj:
                if cls._raw_has_value(v, needle, depth + 1):
                    return True
            return False
        if isinstance(obj, bool):
            return False
        if isinstance(obj, (int, str)):
            return str(obj).strip() == needle
        return False

    async def on_squad_seen(self, leader_uid, team_code, chat_code,
                            invited_by=None, reply=None, raw=None, roster_uids=None):
        """تستدعيها MASJON_bot.py كي البوت الرئيسي يشوف حالة سكواد (05).
        في وضع متابعة الإيدي: إذا اللاعب المتابع هو القائد/الداعي/عضو في الباكت → نبداو اللاغ."""
        leader_s = str(leader_uid) if leader_uid is not None else None
        team_s = str(team_code).strip() if team_code is not None else ""
        if team_s in ("", "None", "0"):
            team_s = ""
        chat_s = str(chat_code) if chat_code is not None else None
        roster = set()
        if roster_uids:
            try:
                roster = {str(x) for x in roster_uids}
            except Exception:
                roster = set()
        self.last_squad = {"leader": leader_s, "team": team_s or None,
                           "chat_code": chat_s,
                           "invited_by": str(invited_by) if invited_by else None,
                           "roster": sorted(roster),
                           "at": time.time()}
        uid = self.follow_uid
        if not uid:
            return
        why = None
        if leader_s == uid:
            why = "leader"
        elif invited_by and str(invited_by) == uid:
            why = "inviter"
        elif roster and uid in roster:
            why = "member"
        else:
            inv_owner, inv_ts = self._last_invite
            if inv_owner == uid and (time.monotonic() - inv_ts) < 25.0:
                why = "invite"
            elif raw is not None and self._raw_has_value(raw, uid):
                why = "member"
        if not why:
            return
        self.last_squad["matched_uid"] = uid
        self.last_squad["matched_why"] = why
        if not team_s:
            _log(f"follow match ({why}) but team code missing: leader={leader_s} chat={chat_s}")
            return
        _log(f"follow squad match ({why}): leader={leader_s} team={team_s} uid={uid}")
        await self._follow_trigger(team_s, reply)

    async def _follow_trigger(self, team_code, reply=None):
        """يبدا (ولا يبدّل) اللاغ على كود سكواد اللاعب المتابع."""
        team_s = str(team_code)
        async with self._follow_lock:
            if not self.follow_uid:
                return None
            if self.running and str(self.team_code) == team_s:
                return None
            now = time.monotonic()
            last_team, last_ts = self._follow_last_try
            if last_team == team_s and (now - last_ts) < 8.0:
                return None
            self._follow_last_try = (team_s, now)
            if self.running:
                old = self.team_code
                try:
                    await self.stop(keep_follow=True)
                    _log(f"lag follow switch {old} -> {team_s} (uid={self.follow_uid})")
                except Exception as e:
                    _log(f"lag follow switch stop error: {e!r}")
            _log(f"LAG FOLLOW START team={team_s} uid={self.follow_uid} duration={self.follow_duration}")
            ok, msg = await self.start(team_s, self.follow_duration, reply=reply)
            if not ok:
                _log(f"lag follow start failed team={team_s}: {str(msg)[:120]}")
            if reply:
                try:
                    await reply(msg)
                except Exception as e:
                    _log(f"follow reply error: {e!r}")
            return ok, msg

    # ── تحميل الحسابات ──
    def load_accounts(self):
        self.accounts = []
        try:
            with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                for u, p in data.items():
                    u, p = str(u).strip(), str(p).strip()
                    if u and p:
                        self.accounts.append((u, p))
        except FileNotFoundError:
            _log(f"accounts file missing: {ACCOUNTS_FILE}")
        except Exception as e:
            _log(f"load accounts error: {e!r}")
        self._loaded = True
        return self.accounts

    def _valid_session(self, s):
        if not (s.get("acc_uid") and s.get("uid") and s.get("online_ip") and s.get("online_port")
                and s.get("chat_ip") and s.get("chat_port")
                and s.get("key") and s.get("iv") and s.get("jwt")):
            return False
        # جلسة منتهية (JWT exp) = ما تصلحش → relogin
        now = time.time()
        exp = _jwt_exp(s.get("jwt"))
        if exp:
            if exp <= now + SESSION_EXP_MARGIN:
                return False
        else:
            ts = int(s.get("ts") or 0)
            if ts and now > ts + 8 * 3600 - SESSION_EXP_MARGIN:
                return False
        return True

    def _make_live_session(self, base):
        """نبني dict جلسة كامل بالحقول الحية (سوكيتات، buffers، lock، acc_pass)."""
        s = {k: base.get(k) for k in (
            "acc_uid", "acc_pass", "uid", "jwt", "ts", "key", "iv",
            "online_ip", "online_port", "chat_ip", "chat_port", "name", "region")}
        s["uid"] = int(s["uid"])
        s["ts"] = int(s.get("ts") or 0)
        s["key"] = _to_bytes(s["key"])
        s["iv"] = _to_bytes(s["iv"])
        s["online_port"] = int(s["online_port"])
        s["chat_port"] = int(s["chat_port"])
        s["name"] = s.get("name") or ""
        s["region"] = str(s.get("region") or self.region or "ME").upper()
        s["on_sock"] = None
        s["ch_sock"] = None
        s["on_buf"] = bytearray()
        s["ch_buf"] = bytearray()
        s["gen"] = int(base.get("gen") or 0)
        s["lock"] = threading.Lock()
        return s

    def _load_session_cache(self):
        """نحمّلو آخر جلسات محفوظة (بعد restart) باش /lag يبدا دغيا بلا logins."""
        if self._cache_loaded:
            return 0
        self._cache_loaded = True
        if not self.accounts:
            self.load_accounts()
        pw = {u: p for u, p in self.accounts}
        try:
            with open(SESSIONS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return 0
        except Exception as e:
            _log(f"session cache load error: {e!r}")
            return 0
        if not isinstance(data, dict):
            return 0
        saved_at = float(data.get("saved_at") or 0)
        if time.time() - saved_at > SESSION_CACHE_MAX_AGE:
            _log("session cache expired -> ignored")
            return 0
        have = {s.get("acc_uid") for s in self.sessions}
        added = 0
        for it in (data.get("sessions") or []):
            if not isinstance(it, dict):
                continue
            acc = str(it.get("acc_uid") or "").strip()
            if not acc or acc not in pw or acc in have:
                continue
            it = dict(it)
            it["acc_uid"] = acc
            it["acc_pass"] = pw[acc]
            it["region"] = it.get("region") or self.region
            # جلسة قديمة (توكن قديم) = chat auth صامت → ما نحمّلهاش، relogin عند /lag
            try:
                _age = time.time() - int(it.get("ts") or 0)
                if _age > SESSION_MAX_AUTH_AGE:
                    _log(f"session cache skip stale {acc} age={int(_age)}s")
                    continue
            except Exception:
                pass
            try:
                s = self._make_live_session(it)
            except Exception as e:
                _log(f"session cache entry skip {acc}: {e!r}")
                continue
            if not self._valid_session(s):
                continue
            self.sessions.append(s)
            have.add(acc)
            added += 1
        if added:
            _log(f"session cache loaded: {added} sessions")
        return added

    def _save_session_cache(self):
        with self._cache_lock:
            try:
                items = []
                for s in list(self.sessions):
                    if not self._valid_session(s):
                        continue
                    items.append({
                        "acc_uid": s["acc_uid"],
                        "uid": int(s["uid"]),
                        "jwt": s["jwt"],
                        "ts": int(s.get("ts") or 0),
                        "key": _to_bytes(s["key"]).hex(),
                        "iv": _to_bytes(s["iv"]).hex(),
                        "online_ip": s.get("online_ip"),
                        "online_port": int(s.get("online_port") or 0),
                        "chat_ip": s.get("chat_ip"),
                        "chat_port": int(s.get("chat_port") or 0),
                        "name": s.get("name") or "",
                        "region": s.get("region") or self.region,
                    })
                if not items:
                    return
                tmp = SESSIONS_FILE + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"saved_at": time.time(), "sessions": items}, f, ensure_ascii=False, indent=1)
                os.replace(tmp, SESSIONS_FILE)
            except Exception as e:
                _log(f"save sessions error: {e!r}")

    async def _ensure_sessions(self, max_auth_age=None):
        if not self._loaded:
            self.load_accounts()
        if not self._cache_loaded:
            self._load_session_cache()
        # نبقي غير الجلسات الصالحة (فيها عناوين online + chat)
        self.sessions = [s for s in self.sessions if self._valid_session(s)]
        # توكن قديم → auth الشات يولي صامت (الرسائل ما توصلش). نعاودو تسجيل الدخول قبل التشغيل.
        limit = SESSION_MAX_AUTH_AGE if max_auth_age is None else float(max_auth_age)
        if limit > 0:
            fresh = []
            now = time.time()
            for s in self.sessions:
                age = now - int(s.get("ts") or 0)
                if age > limit:
                    _log(f"session stale acc={s['acc_uid']} uid={s['uid']} age={int(age)}s -> relogin")
                    continue
                fresh.append(s)
            self.sessions = fresh
        have = {s["acc_uid"] for s in self.sessions}
        todo = [(u, p) for (u, p) in self.accounts if u not in have]
        self.failed = {}
        if not todo:
            return self.sessions

        alt_engine = None
        try:
            import MASJON_login_alt as _alt_engine
            alt_engine = _alt_engine
        except Exception as _e:
            _log(f"alt engine import error: {_e!r}")

        sem = asyncio.Semaphore(LOGIN_CONCURRENCY)
        main_lock = asyncio.Lock()

        async def _try(acc_uid, acc_pass, ename, engine, timeout, lock=None):
            t0 = time.monotonic()
            res = None
            err = f"{ename}: failed"
            try:
                if lock is not None:
                    async with lock:
                        await _acquire_login_lock_async()
                        try:
                            res = await asyncio.wait_for(engine.do_login(acc_uid, acc_pass, self.region), timeout)
                        finally:
                            _RELOGIN_LOCK.release()
                else:
                    async with sem:
                        await _acquire_login_lock_async()
                        try:
                            res = await asyncio.wait_for(engine.do_login(acc_uid, acc_pass, self.region), timeout)
                        finally:
                            _RELOGIN_LOCK.release()
            except Exception as e:
                err = f"{ename}: {type(e).__name__}: {str(e)[:70]}"
            if not res:
                _log(f"login failed ({ename}) {acc_uid} in {time.monotonic() - t0:.1f}s")
            return res, err

        async def _login_one(acc_uid, acc_pass):
            res = None
            last_err = "login failed"
            # 1) main أولاً (أكثر استقراراً؛ لازم واحد بواحد — التوازي فيه يرجع Wrong UID/Password)
            res, last_err = await _try(acc_uid, acc_pass, "main", login_engine, LOGIN_TIMEOUT_MAIN, lock=main_lock)
            # 2) احتياطي: alt
            if not res and alt_engine is not None:
                res, last_err = await _try(acc_uid, acc_pass, "alt", alt_engine, LOGIN_TIMEOUT_ALT)
            # 3) محاولة أخيرة main بعد شوية راحة (أخطاء MajorLogin عابرة)
            if not res:
                await asyncio.sleep(0.8)
                res, last_err = await _try(acc_uid, acc_pass, "main", login_engine, LOGIN_TIMEOUT_MAIN, lock=main_lock)
            if not res:
                self.failed[acc_uid] = last_err
                return None
            try:
                chat_ip = res.get("chat_ip")
                chat_port = int(res.get("chat_port") or 0)
                if not chat_ip or not chat_port:
                    # بعض المحركات ترجع remote_chat_ip/port
                    chat_ip = res.get("remote_chat_ip") or chat_ip
                    chat_port = int(res.get("remote_chat_port") or res.get("chat_port") or 0)
                return self._make_live_session({
                    "acc_uid": acc_uid,
                    "acc_pass": acc_pass,
                    "uid": int(res["bot_uid"]),
                    "jwt": res["token"],
                    "ts": int(res["timestamp"]),
                    "key": res["key"],
                    "iv": res["iv"],
                    "online_ip": res["online_ip"],
                    "online_port": int(res["online_port"]),
                    "chat_ip": chat_ip,
                    "chat_port": chat_port,
                    "name": res.get("account_name") or "",
                    "region": str(res.get("region") or self.region or "ME").upper(),
                })
            except Exception as e:
                self.failed[acc_uid] = str(e)[:80]
                _log(f"session build error {acc_uid}: {e!r}")
                return None

        results = await asyncio.gather(*[_login_one(u, p) for (u, p) in todo])
        for sess in results:
            if sess:
                self.sessions.append(sess)
                self.failed.pop(sess["acc_uid"], None)
                _log(f"lag account ready: acc={sess['acc_uid']} uid={sess['uid']} "
                     f"online={sess['online_ip']}:{sess['online_port']} "
                     f"chat={sess['chat_ip']}:{sess['chat_port']}")
        self._save_session_cache()
        return self.sessions

    async def start(self, team_code, duration=None, reply=None):
        async with self._lock:
            if self.running:
                return False, f"اللاغ راه خدام دوك على [FFD166]{self.team_code}[F8FAFC]. استعمل [FFD166]/lagstop [F8FAFC]قبل."
            if reply:
                await reply("[B][C][38BDF8]ℹ️ نجهّزو حسابات اللاغ... (شوية ثواني)")
            self.start_refresher()
            await self._ensure_sessions()
            if not self.sessions:
                details = ""
                if self.failed:
                    details = " (" + "; ".join(f"{k}: {v}" for k, v in list(self.failed.items())[:2]) + ")"
                return False, f"ما قدرناش ندخلو لحسابات اللاغ{details}"
            self.messages.load()
            self.team_code = str(team_code)
            self.stats = {}
            self.threads = []
            self.stop_event = threading.Event()
            self.pacer["next_ts"] = 0.0
            self.pacer["idx"] = 0
            with self.stats_lock:
                for s in self.sessions:
                    self.stats[s["uid"]] = {"cycles": 0, "msgs": 0, "joined": 0, "error": None}
            self._reply_cb = reply
            self.running = True
            n_sess = max(1, len(self.sessions))
            stay_span = max(0.0, EXIT_EVERY - FIRST_STAGGER_MIN)
            for idx, s in enumerate(self.sessions):
                # تفريق أول خروج بين الحسابات باش يبقاو ديما حسابات في السكواد
                stay0 = FIRST_STAGGER_MIN + stay_span * (idx / n_sess)
                t = threading.Thread(
                    target=_worker,
                    args=(s, self.team_code, self.stats, self.stats_lock, self.stop_event,
                          self.messages, self.pacer, stay0),
                    daemon=True,
                )
                self.threads.append(t)
                t.start()
            if self._timer and not self._timer.done():
                self._timer.cancel()
            if duration:
                self._timer = asyncio.create_task(self._auto_stop(float(duration)))
            if self._alert_task and not self._alert_task.done():
                self._alert_task.cancel()
            self._alert_task = asyncio.create_task(self._startup_alert(self.team_code))
            _enabled, _msgs = self.messages.snapshot()
            _log(f"LAG START team={self.team_code} accounts={len(self.sessions)} duration={duration} "
                 f"msgs={len(_msgs) if _enabled else 0}")
            msg = (f"[B][C][34D399]✅ [F8FAFC]بدا اللاغ على السكواد [FFD166]{self.team_code}\n"
                   f"[B][C][22D3EE]▸ الحسابات: [F8FAFC]{len(self.sessions)}\n"
                   f"[B][C][22D3EE]▸ رسائل الشات: [F8FAFC]"
                   + (f"{len(_msgs)} رسالة" if _enabled and _msgs else "متوقفة")
                   + f"\n[B][C][22D3EE]▸ للإيقاف: [FFD166]/lagstop")
            if duration:
                msg += f"\n[B][C][22D3EE]▸ المدة: [F8FAFC]{fmt_duration(duration)}"
            if self.follow_uid:
                msg += f"\n[B][C][22D3EE]▸ متابعة اللاعب: [F8FAFC]{self.follow_uid}"
            return True, msg

    async def _startup_alert(self, team_code):
        """إذا حتى حساب ما دخل للسكواد بعد STARTUP_ALERT_AFTER ثانية، نعلمو المالك بالسبب."""
        try:
            await asyncio.sleep(STARTUP_ALERT_AFTER)
        except asyncio.CancelledError:
            return
        if not self.running or str(self.team_code) != str(team_code):
            return
        with self.stats_lock:
            joined = sum(int(v.get("joined") or 0) for v in self.stats.values())
            errs = {}
            for v in self.stats.values():
                e = v.get("error")
                if e:
                    errs[e] = errs.get(e, 0) + 1
        if joined > 0 or not errs:
            return
        cb = self._reply_cb
        if cb is None:
            return
        top = sorted(errs.items(), key=lambda kv: -kv[1])
        main_err, main_cnt = top[0]
        if "(8)" in main_err:
            text = (f"[B][C][FBBF24]⚠️ [F8FAFC]اللاغ ما قدرش يدخل للسكواد [FFD166]{team_code}[F8FAFC]:\n"
                    f"[B][C][F87171]▸ السبب: السكواد عامر (8) — {main_cnt} حساب مرفوض.\n"
                    f"[B][C][22D3EE]▸ فرّغ بلاصة في السكواد (ولا استعمل سكواد 5 لاعبين)؛ الحسابات تبقى تعاود وحدها.\n"
                    f"[B][C][94A3B8]▸ /lagstatus للتفاصيل • /lagstop للإيقاف")
        elif "(79)" in main_err:
            text = (f"[B][C][FBBF24]⚠️ [F8FAFC]اللاغ ما قدرش يدخل للسكواد [FFD166]{team_code}[F8FAFC]:\n"
                    f"[B][C][F87171]▸ السبب: كود الفريق غير صالح ولا انتهى (79).\n"
                    f"[B][C][22D3EE]▸ تأكد من الكود الحالي واعاود [FFD166]/lag <team_code>\n"
                    f"[B][C][94A3B8]▸ /lagstatus للتفاصيل • /lagstop للإيقاف")
        else:
            text = (f"[B][C][FBBF24]⚠️ [F8FAFC]اللاغ ما قدرش يدخل للسكواد [FFD166]{team_code}[F8FAFC]:\n"
                    f"[B][C][F87171]▸ {main_err} ({main_cnt} حساب)\n"
                    f"[B][C][94A3B8]▸ /lagstatus للتفاصيل • /lagstop للإيقاف")
        try:
            await cb(text)
        except Exception as e:
            _log(f"startup alert send error: {e!r}")

    async def _auto_stop(self, seconds):
        try:
            await asyncio.sleep(seconds)
        except asyncio.CancelledError:
            return
        try:
            await self.stop()
        except Exception as e:
            _log(f"auto stop error: {e!r}")

    async def stop(self, team_code=None, keep_follow=False):
        async with self._lock:
            if self.running and team_code and self.team_code and str(team_code) != str(self.team_code):
                return False, f"[B][C][F87171]❌ [F8FAFC]اللاغ الخدام راه على [FFD166]{self.team_code}[F8FAFC]، ماشي {team_code}."
            had_follow = self._clear_follow() if not keep_follow else False
            if not self.running:
                if had_follow:
                    return True, "[B][C][34D399]✅ [F8FAFC]توقف لاغ المتابعة (ما كانش لاغ خدام دوك)."
                return False, "[B][C][F87171]❌ [F8FAFC]ما كاين حتى لاغ خدام دوك."
            code = self.team_code
            self.stop_event.set()
            if self._timer and not self._timer.done():
                self._timer.cancel()
            self._timer = None
            if self._alert_task and not self._alert_task.done():
                self._alert_task.cancel()
            self._alert_task = None
            self._reply_cb = None
            threads = list(self.threads)
            await asyncio.to_thread(lambda: [t.join(timeout=8) for t in threads])
            self.running = False
            self.team_code = None
            self.threads = []
            self._save_session_cache()
            total = sum(int(v.get("cycles") or 0) for v in self.stats.values())
            msgs = sum(int(v.get("msgs") or 0) for v in self.stats.values())
            errors = sum(1 for v in self.stats.values() if v.get("error"))
            _log(f"LAG STOP team={code} cycles={total} msgs={msgs} errors={errors}")
            return True, (f"[B][C][34D399]✅ [F8FAFC]توقف اللاغ على [FFD166]{code}\n"
                          f"[B][C][22D3EE]▸ الحسابات: [F8FAFC]{len(self.stats)}\n"
                          f"[B][C][22D3EE]▸ الدورات: [F8FAFC]{total}\n"
                          f"[B][C][22D3EE]▸ الرسائل: [F8FAFC]{msgs}\n"
                          f"[B][C][22D3EE]▸ أخطاء: [F8FAFC]{errors}")

    async def _handle_lagmsg(self, text, parts, reply):
        rest = text.strip()[len(parts[0]):].strip()
        args = rest.split()
        sub = args[0].lower() if args else ""

        async def _send_list():
            enabled, msgs = self.messages.snapshot()
            lines = ["[B][C][FFD166]⚡ ━━━ رسائل اللاغ ━━━ ⚡",
                     "[B][C][22D3EE]▸ الحالة: " + ("[34D399]مفعّلة ✅" if enabled else "[F87171]معطّلة ⛔"),
                     f"[B][C][22D3EE]▸ العدد: [F8FAFC]{len(msgs)}"]
            if not msgs:
                lines.append("[B][C][FBBF24]ما كاينش رسائل. زيد وحدة: [FFD166]/lagmsg add نص")
            else:
                for i, m in enumerate(msgs[:15], 1):
                    preview = m if len(m) <= 70 else m[:70] + "…"
                    lines.append(f"[B][C][94A3B8]{i}. [F8FAFC]{preview}")
                if len(msgs) > 15:
                    lines.append(f"[B][C][94A3B8]... و {len(msgs) - 15} رسائل أخرى")
            lines.append("[B][C][94A3B8]add <نص> │ del <رقم> │ clear │ reset │ on / off")
            await reply("\n".join(lines))

        async def _add_message(after):
            after = (after or "").strip()
            if not after:
                await reply("[B][C][38BDF8]ℹ️ الطريقة: [FFD166]/lagmsg add <النص>")
                return
            ok, res = self.messages.add(after)
            if not ok:
                await reply(f"[B][C][F87171]❌ {res}")
            else:
                _en, msgs = self.messages.snapshot()
                await reply(f"[B][C][34D399]✅ زدنا الرسالة رقم [FFD166]{len(msgs)}[F8FAFC]:\n{res}")

        # صيغة قديمة محتملة: /lagmsg <team_code> <عدد> <نص>  → ناخذو النص ونضيفوه
        if sub.isdigit():
            toks = rest.split(None, 2)
            if len(toks) >= 2 and toks[1].isdigit():
                if len(toks) >= 3 and toks[2].strip():
                    await _add_message(toks[2].strip())
                else:
                    await _send_list()
                return
            # رقم + كلام بلا عدد: نعتبرو الكل نص رسالة (نادر)
            await _add_message(rest)
            return

        if not rest or sub in ("list", "show", "عرض", "قائمة"):
            await _send_list()
            return
        if sub in ("on", "تشغيل", "enable"):
            self.messages.set_enabled(True)
            await reply("[B][C][34D399]✅ فعّلنا رسائل اللاغ في شات السكواد.")
            return
        if sub in ("off", "ايقاف", "إيقاف", "disable"):
            self.messages.set_enabled(False)
            await reply("[B][C][FBBF24]⛔ وقّفنا رسائل اللاغ (الحسابات تبقى تدخل وتخرج).")
            return
        if sub in ("clear", "مسح"):
            self.messages.clear()
            await reply("[B][C][34D399]✅ مسحنا كل رسائل اللاغ. زيد رسائل جديدة بـ [FFD166]/lagmsg add <نص>")
            return
        if sub in ("reset", "رجوع", "افتراضي"):
            self.messages.reset()
            await reply("[B][C][34D399]✅ رجعنا للرسائل الافتراضية وفعّلنا رسائل اللاغ.")
            return
        if sub in ("add", "اضافة", "إضافة", "أضف", "زيد"):
            after = rest[len(args[0]):].strip()
            await _add_message(after)
            return
        if sub in ("del", "delete", "remove", "حذف"):
            if len(args) < 2 or not args[1].isdigit():
                await reply("[B][C][38BDF8]ℹ️ الطريقة: [FFD166]/lagmsg del <رقم>")
                return
            ok, _removed = self.messages.delete(int(args[1]))
            _en, msgs = self.messages.snapshot()
            if ok:
                await reply(f"[B][C][34D399]✅ حذفنا الرسالة رقم [FFD166]{args[1]}[F8FAFC]. الباقي: [F8FAFC]{len(msgs)}")
            else:
                await reply(f"[B][C][F87171]❌ ماكانش رسالة بالرقم {args[1]} (العدد: [F8FAFC]{len(msgs)}[F87171]).")
            return
        # أي كلمة أخرى: نعتبروها نص الرسالة المراد إضافتها
        await _add_message(rest)

    async def handle_command(self, message, reply):
        text = (message or "").strip()
        parts = text.split()
        if not parts:
            return
        cmd = parts[0].lower()
        if cmd in ("/lag", "/lagid", "/laguid", "/lagfollow"):
            _usage = ("[B][C][38BDF8]ℹ️ الطريقة:\n"
                      "[B][C]▸ [FFD166]/lag <team_code> [المدة] [F8FAFC]— لاغ على كود السكواد\n"
                      "[B][C]▸ [FFD166]/lag <UID> [المدة] [F8FAFC]— متابعة لاعب: كل ما يدخل لسكواد البوتات يدخلو معاه (9+ أرقام)\n"
                      "[B][C]▸ [FFD166]/lag uid <UID> [المدة] [F8FAFC]— متابعة لاعب بأي إيدي")
            force_follow = cmd != "/lag"
            args = parts[1:]
            follow_uid = None
            new_code = None
            if force_follow:
                if not args or not args[0].isdigit():
                    await reply(f"[B][C][38BDF8]ℹ️ الطريقة: [FFD166]{cmd} [F8FAFC]<UID> [المدة اختيارية مثل 30m / 2h]")
                    return
                follow_uid = args[0]
                rest = args[1:]
            elif not args:
                await reply(_usage)
                return
            elif args[0].lower() in ("uid", "id", "player"):
                if len(args) < 2 or not args[1].isdigit():
                    await reply("[B][C][38BDF8]ℹ️ الطريقة: [FFD166]/lag uid [F8FAFC]<UID> [المدة اختيارية مثل 30m / 2h]")
                    return
                follow_uid = args[1]
                rest = args[2:]
            elif not args[0].isdigit():
                await reply(_usage)
                return
            elif len(args[0]) >= 9:
                # الإيدي تاع اللاعب عادة 9 أرقام فأكثر؛ كود السكواد 6-7 أرقام
                follow_uid = args[0]
                rest = args[1:]
            else:
                new_code = args[0]
                rest = args[1:]
            duration = None
            if rest:
                parsed = parse_duration(rest[0])
                if not parsed:
                    await reply(f"[B][C][F87171]❌ المدة '{rest[0]}' ما فهمناهاش. مثال: [FFD166]30m [F8FAFC]أو [FFD166]2h")
                    return
                duration = parsed[0]

            if follow_uid is not None:
                follow_uid = str(follow_uid).strip()
                if len(follow_uid) < 5:
                    await reply(f"[B][C][F87171]❌ الإيدي '{follow_uid}' ما يبانش صحيح.")
                    return
                # إذا اللاغ خدام على كود قديم → نوقفوه (مع الحفاظ على وضع المتابعة الجديد)
                if self.running:
                    old_code = self.team_code
                    if self._alert_task and not self._alert_task.done():
                        self._alert_task.cancel()
                    try:
                        await self.stop(keep_follow=True)
                        _log(f"lag auto-switch {old_code} -> follow uid {follow_uid}")
                    except Exception as e:
                        _log(f"lag auto-switch stop error: {e!r}")
                self.follow_uid = follow_uid
                self.follow_duration = duration
                self._follow_last_try = (None, 0.0)
                self._save_follow()
                _log(f"LAG FOLLOW armed uid={self.follow_uid} duration={duration}")
                # إذا البوت الرئيسي راه دوك في سكواد تاع نفس اللاعب → يبدا اللاغ دغيا
                ls = self.last_squad or {}
                inv_owner, inv_ts = self._last_invite
                matched_now = bool(ls.get("team")) and (
                    ls.get("leader") == self.follow_uid
                    or ls.get("invited_by") == self.follow_uid
                    or ls.get("matched_uid") == self.follow_uid
                    or self.follow_uid in (ls.get("roster") or [])
                    or (inv_owner == self.follow_uid and (time.monotonic() - inv_ts) < 25.0))
                if matched_now:
                    await self._follow_trigger(ls["team"], reply)
                    return
                n_acc = len(self.sessions)
                text = (
                    f"[B][C][34D399]✅ [F8FAFC]تفعّل لاغ المتابعة بالإيدي [FFD166]{self.follow_uid}\n"
                    f"[B][C][22D3EE]▸ كل ما يدخل هاد اللاعب لسكواد و MASJON معاه (ولا معزوم فيه)، البوتات يدخلو معاه ويبعثو الرسالة تلقائياً.\n"
                    f"[B][C][22D3EE]▸ الحسابات الجاهزة: [F8FAFC]{n_acc if n_acc else 'يتحضّرو عند أول سكواد'}\n"
                    + (f"[B][C][22D3EE]▸ المدة: [F8FAFC]{fmt_duration(duration)}\n" if duration else "")
                    + "[B][C][94A3B8]▸ للإيقاف: [FFD166]/lagstop"
                )
                await reply(text)
                return

            # اللاغ بكود السكواد المباشر يلغي وضع متابعة الإيدي
            if self.follow_uid and not self.running:
                self._clear_follow()
            # إذا اللاغ خدام (على كود قديم ولا نفس الكود) → نوقفوه ونبداو من جديد مباشرة
            if self.running:
                old_code = self.team_code
                if self._alert_task and not self._alert_task.done():
                    self._alert_task.cancel()
                try:
                    await self.stop()
                    _log(f"lag auto-switch {old_code} -> {new_code}")
                except Exception as e:
                    _log(f"lag auto-switch stop error: {e!r}")
            ok, msg = await self.start(new_code, duration, reply=reply)
            await reply(msg)
            return
        if cmd in ("/lagstop", "/unlag", "/stoplag"):
            code = parts[1] if len(parts) >= 2 and parts[1].isdigit() else None
            ok, msg = await self.stop(code)
            await reply(msg)
            return
        if cmd in ("/lagstatus", "/laginfo"):
            if not self.running:
                n = len(self.sessions)
                if self.follow_uid:
                    ls = self.last_squad or {}
                    out = [f"[B][C][FFD166]⚡ ━━━ حالة اللاغ ━━━ ⚡",
                           f"[B][C][22D3EE]▸ وضع المتابعة: [34D399]مفعّل ✅ [94A3B8]│ الإيدي: [F8FAFC]{self.follow_uid}"]
                    if self.follow_duration:
                        out.append(f"[B][C][22D3EE]▸ المدة: [F8FAFC]{fmt_duration(self.follow_duration)}")
                    if ls.get("team"):
                        out.append(f"[B][C][22D3EE]▸ آخر سكواد: [F8FAFC]{ls.get('team')}"
                                   f" [94A3B8]│ القائد: [F8FAFC]{ls.get('leader')}")
                    out.append(f"[B][C][38BDF8]ℹ️ اللاغ ما شغالش دوك. حسابات جاهزة: [F8FAFC]{n}")
                    out.append("[B][C][94A3B8]▸ كل ما يدخل اللاعب المتابع لسكواد و MASJON معاه، اللاغ يبدا تلقائياً.")
                    await reply("\n".join(out))
                else:
                    await reply(f"[B][C][38BDF8]ℹ️ اللاغ ما شغالش. حسابات جاهزة: [F8FAFC]{n}")
                return
            with self.stats_lock:
                joined = sum(int(v.get("joined") or 0) for v in self.stats.values())
                msgs = sum(int(v.get("msgs") or 0) for v in self.stats.values())
                cycles = sum(int(v.get("cycles") or 0) for v in self.stats.values())
                lines = [f"[B][C][FFD166]⚡ ━━━ حالة اللاغ ━━━ ⚡",
                         f"[B][C][22D3EE]▸ السكواد: [F8FAFC]{self.team_code}",
                         f"[B][C][22D3EE]▸ الحسابات: [F8FAFC]{len(self.stats)}"
                         f" [94A3B8]│ دخلو: [34D399]{joined} [94A3B8]│ دورات: [F8FAFC]{cycles}"
                         f" [94A3B8]│ رسائل: [38BDF8]{msgs}"]
                if self.follow_uid:
                    lines.append(f"[B][C][22D3EE]▸ متابعة اللاعب: [F8FAFC]{self.follow_uid}")
                errs = {}
                for st in self.stats.values():
                    e = st.get("error")
                    if e:
                        errs[e] = errs.get(e, 0) + 1
                if errs:
                    lines.append("[B][C][FBBF24]▸ الأخطاء: " + " │ ".join(
                        f"{k} ×{v}" for k, v in sorted(errs.items(), key=lambda kv: -kv[1])[:4]))
                for uid, st in self.stats.items():
                    err = st.get("error")
                    lines.append(
                        f"[B][C][F8FAFC]• {uid} [94A3B8]│ دورات: [34D399]{st.get('cycles', 0)}"
                        f" [94A3B8]│ رسائل: [38BDF8]{st.get('msgs', 0)}"
                        + (f" [F87171]│ {str(err)[:30]}" if err else "")
                    )
            await reply("\n".join(lines))
            return
        if cmd in ("/lagmsg", "/lagmessages"):
            await self._handle_lagmsg(text, parts, reply)
            return


lag = LagManager()
