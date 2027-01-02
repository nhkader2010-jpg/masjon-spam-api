# -*- coding: utf-8 -*-
"""
MASJON TCP BOT - نظام الموسيقى / المايك (الصوت)
=================================================
موديل مستقل خاص بالموسيقى والصوت داخل السكواد.

الأوامر (مربوطة بمعالج الشات في MASJON_bot.py):
    /play <اسم الأغنية أو رابط يوتيوب>   يبحث في يوتيوب، يحمّل ويشغل الأغنية في صوت السكواد
    /stop                                 يوقف الموسيقى
    /say <نص>                             البوت يقرأ النص بصوته (TTS)
    /music                                مساعدة الموسيقى + الحالة

يحتاج: yt-dlp، ffmpeg (أو imageio-ffmpeg)، و edge-tts (اختياري لـ /say).
"""

import asyncio
import base64
import glob
import os
import random
import re
import shutil
import hashlib
import MASJON_texts as TEXTS
import MASJON_ai
import MASJON_theme as TH
import struct
import subprocess
import sys
import tempfile
import time
import json
import unicodedata
from collections import deque
from typing import Dict, List, Optional

try:
    import edge_tts
except ImportError:  # /say will tell the user to install it
    edge_tts = None

BOT_NAME = "MASJON"
WELCOME_FILE = "MASJON_welcome.mp3"   # يوضع بجانب main.py؛ يُشغّل بعد الدخول للسكواد
WELCOME_DELAY = 1.0                 # ثوانٍ بعد الدخول قبل تشغيل الترحيب
WELCOME_REPEAT_GAP = 60
AMBIENT_FILE = "MASJON.mp3"          # /play 2 يكرر هذا الملف
FADE_SECONDS = 1.0                 # /play 2: fade out before the welcome, fade in after
DUCK_LEVEL = 0.25                  # music level while welcome / say is speaking

# Safety limits
MAX_TRACK_SECONDS = 20 * 60      # refuse tracks longer than 20 minutes
IDLE_DISCONNECT_SECONDS = 300    # leave the voice channel after 5 idle minutes
DOWNLOAD_TIMEOUT_SECONDS = 240
TTS_MAX_CHARS = 400

# ═══════════════════════════════════════════════════════════════
# Voice protocol constants / packet builders
# ═══════════════════════════════════════════════════════════════
APP_ID = "FFD58FB4F76F648C2A5E21EBCFA3AAE81B4C9B7D97"
VOICE_DISPATCHERS = [("148.222.67.12", 6674), ("148.222.82.60", 6674)]
VOICE_UUID = "549d9699-0c7f-4b19-89c5-4f5b56ea9708"
UDP_TOKEN = 0x6050BE7E
UDP_HELLO_K = bytes.fromhex("e4060000")
UDP_SILENCE = b"\x48"

# ── Voice SDK verify/redirect (الطريق الصحيح لغرفة الصوت تاع السكواد) ──
# الديسپاتشر القديم 148.222.x كان يرجع edge غالط: اللاعبين متصلين بـ 148.153.85.x/82.x
# (نفس عائلة game voice edges). SDK verify + redirect يرجع بالضبط edge تاع الغرفة.
VOICE_SDK_DOMAIN = "ff.rtc.grtc.garenanow.com"
VOICE_SDK_VERIFY_URL = f"https://{VOICE_SDK_DOMAIN}/sdk/sdk_verify"
VOICE_BASE_HEX = (
    "0a8e01" "0811100b180122" "04534f4e59" "2a013930cc80868c02" "3a0b61726d65616269"
    "2d763761" "4200" "4a2438323934386166322d313737392d346438372d613864352d356237363962376365623934"
    "522a464644353846423446373646363438433241354532314542434641334141453831423443394237443937"
    "5a05766f696365" "62075851" "2d42453432" "6802" "720471636f6d" "100b"
)
VOICE_SDK_VERIFY_PAYLOAD = bytes.fromhex(
    "0a8e010800100b180122074f6e65506c75732a013930cc80868c023a0961726d3634"
    "2d76386142004a2439313864346563382d383733332d343930622d626334362d643132"
    "666139396337383238522a464644353846423446373646363438433241354532314542"
    "4346413341414538314234433942374439375a05766f69636562064e45323231316802"
    "720471636f6d12800160ad4251d2f821e2701e5e1d8b607d2b34dcb0c512300ac3e5839"
    "6155780dc64686b20d05581c038ae28539fc3bc21ced330e31721e18e6c626972829f"
    "6878cb8ec7d95f2f7391bd25f9d7296f09f56f9bc5bccabaf10f09b58c39dc02c08995"
    "d6abe727d93bcea4123da86ad42f6500fa68e74ddc2ed2cb7af0aadd22d2ec93180120"
    "063800"
)
VOICE_REDIRECT_FALLBACKS = [("148.153.85.70", 6674), ("148.153.85.71", 6674), ("148.153.85.72", 6674)]
_VOICE_EXT_REGIONS = {
    "EUROPE": "eu", "VN": "vn", "SA": "sa", "BR": "br", "ID": "id", "TW": "tw",
    "TH": "th", "SG": "sg", "ME": "me", "IND": "in", "NA": "na", "LATAM": "la",
}


def _music_log_file(prefix: str, msg: str):
    try:
        base = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(base, "MASJON_music_log.txt"), "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {prefix} {msg}\n")
    except Exception:
        pass


def _log(msg: str):
    _music_log_file("LOG", msg)
    print(f"[MASJON MUSIC] {msg}")


def _err(msg: str):
    _music_log_file("ERR", msg)
    print(f"❌ [MASJON MUSIC] {msg}")


def _voice_device_id(region: str = "BD") -> str:
    reg = str(region or "BD").upper()
    return f"{APP_ID}{reg}"


def _vi(n: int) -> bytes:
    o = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        o.append(b | (0x80 if n else 0))
        if not n:
            return bytes(o)


def _vs(f: int, v) -> bytes:
    b = v.encode() if isinstance(v, str) else v
    return _vi((f << 3) | 2) + _vi(len(b)) + b


def _vn(f: int, v: int) -> bytes:
    return _vi(f << 3) + _vi(int(v))


def _voice_inner(cmd_type: int, device_id: str) -> bytes:
    return (
        _vn(1, cmd_type) + _vn(2, 11) + _vn(3, 1) + _vs(4, "samsung") + _vs(5, "14")
        + _vn(6, 562135118) + _vs(7, "armeabi-v7a") + _vs(8, "") + _vs(9, VOICE_UUID)
        + _vs(10, device_id[:42]) + _vs(11, "voice") + _vs(12, "SM-E135F")
        + _vn(13, 1) + _vs(14, "exynos850")
    )


def _detect_game_voice_edges() -> List[str]:
    """نرجعو كل سيرفرات الصوت (edge) اللي راه داخل فيهم Free Fire (BlueStacks) على نفس الجهاز.
    الديسپاتشر يرجع أحياناً edge آخر -> البوت يلقى روحو في غرفة فارغة ما يسمعوش اللاعبين.
    نقراو من netstat اتصالات TCP تاع HD-Player اللي على پورت صوت (6006/16006/17006...)."""
    if os.name != "nt":
        return []
    try:
        tl = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq HD-Player.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=5, errors="ignore").stdout or ""
        pids = set(re.findall(r'"(?:HD-Player\.exe)","(\d+)"', tl, re.I))
        if not pids:
            return []
        ns = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True,
                            text=True, timeout=5, errors="ignore").stdout or ""
        found = []
        for line in ns.splitlines():
            parts = line.split()
            if len(parts) < 5 or parts[0].upper() != "TCP":
                continue
            if parts[3].upper() != "ESTABLISHED" or parts[4] not in pids:
                continue
            host, _, port = parts[2].rpartition(":")
            try:
                p = int(port)
            except ValueError:
                continue
            if p >= 6000 and p % 1000 == 6:
                edge = f"{host}:{p}"
                if edge not in found:
                    found.append(edge)
        # 6006 أولاً (البورت الأساسي) ثم البقية
        found.sort(key=lambda e: (0 if e.endswith(":6006") else 1, e))
        if found:
            _log(f"game voice edges detected: {', '.join(found)} (pid={','.join(sorted(pids))})")
        return found
    except Exception as e:
        _log(f"game edge detect error: {e}")
    return []


def _detect_game_voice_edge() -> Optional[str]:
    edges = _detect_game_voice_edges()
    return edges[0] if edges else None


def built_voice_server_packet(chat_id: str, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    inner = _voice_inner(17, device_id)
    body = _vs(1, f"{device_id}_{chat_id}") + _vs(2, inner) + _vn(3, 2) + _vs(4, "ie")
    return struct.pack(">I", len(body)) + body


def _voice_ext_region(region: str) -> str:
    reg = str(region or "ME").upper()
    return _VOICE_EXT_REGIONS.get(reg, reg.lower()[:2] or "me")


def built_voice_redirect_packet(chat_id: str, region: str = "ME") -> bytes:
    """cmd 17 (voice redirect) ببروفايل الجهاز الجديد: device_id + REGION_room + ext_region."""
    reg = str(region or "ME").upper()
    f1 = f"{APP_ID}{reg}_{chat_id}".encode()
    base = bytes.fromhex(VOICE_BASE_HEX)
    inner = bytearray(base[3:3 + 142])
    inner[1] = 0x11  # cmd_type = 17
    eb = _voice_ext_region(reg).encode()
    body = (
        b"\x0a" + _vi(len(f1)) + f1
        + b"\x12" + _vi(len(inner)) + bytes(inner)
        + b"\x18\x02"
        + b"\x22" + _vi(len(eb)) + eb
    )
    return struct.pack(">I", len(body)) + body


def built_voice_auth_packet(chat_id: str, uid: int, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    inner = _voice_inner(7, device_id)
    body = (
        _vs(1, inner) + _vs(2, f"{device_id}_{chat_id}") + _vn(4, 5) + _vn(5, 1) + _vn(6, 1104)
        + _vn(7, 0) + _vn(8, 0) + _vn(10, 1) + _vs(11, str(uid)) + _vn(12, 0) + _vn(14, 0) + _vn(16, 1)
    )
    return struct.pack(">I", len(body)) + body


def built_voice_ping_packet(session: int, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    inner = _voice_inner(9, device_id)
    body = _vs(1, inner) + _vn(2, int(session))
    return struct.pack(">I", len(body)) + body


def built_voice_bin_packet(session: int, uid: int, chat_id: str, server_ip: str, port: int,
                           stamp: int, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    s16 = lambda x: (lambda b: struct.pack(">H", len(b)) + b)(x.encode() if isinstance(x, str) else x)
    body = (
        bytes.fromhex("feffff7f04b50001")
        + s16(VOICE_UUID)
        + s16(device_id[:42])
        + s16(device_id[42:] + "_" + str(chat_id))
        + s16(str(uid))
        + b"\x00\x00\x00\x00"
        + struct.pack(">H", int(session))
        + s16("0.0.0.0")
        + s16(server_ip)
        + b"\x00\x00"
        + struct.pack(">H", int(port))
        + struct.pack(">I", stamp & 0xFFFFFFFF)
        + b"\x00\x00\x00\x00"
    )
    return struct.pack(">I", len(body)) + body


def built_voice_type30_packet(session: int, chat_id: str, value: int = 1073121296,
                              region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    inner = _voice_inner(0x1E, device_id)
    body = _vs(1, inner) + _vn(2, int(session)) + _vs(3, f"{device_id}_{chat_id}") + _vn(4, int(value))
    return struct.pack(">I", len(body)) + body


def built_voice_join_batch(session: int, uid: int, chat_id: str, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    frame = lambda b: struct.pack(">I", len(b)) + b
    session = int(session)
    pkt_a = frame(_vs(1, _voice_inner(0x18, device_id)) + _vn(2, session) + _vs(3, str(uid)) + _vn(4, 0) + _vn(5, 0))
    pkt_b = frame(_vs(1, _voice_inner(0x18, device_id)) + _vn(2, session) + _vs(3, str(uid)) + _vn(4, 1) + _vn(5, 0))
    pkt_c = frame(
        _vs(1, _voice_inner(0x23, device_id)) + _vn(2, session) + _vs(3, f"{device_id}_{chat_id}")
        + _vn(4, 0) + _vn(5, 2 ** 64 - 1) + _vn(6, 1)
    )
    return pkt_a + pkt_b + pkt_c


def built_voice_all_packet(session: int, chat_id: str, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    body = _vs(1, _voice_inner(0x37, device_id)) + _vn(2, int(session)) + _vs(3, f"{device_id}_{chat_id}") + _vs(4, "all")
    return struct.pack(">I", len(body)) + body


def built_udp_hello(session: int, token: int = UDP_TOKEN) -> bytes:
    return bytes([0x71, 0, 0, 0]) + UDP_HELLO_K + struct.pack(">II", token, int(session))


def built_udp_audio(seq: int, ts: int, session: int, opus_frame: bytes, ssrc: int) -> bytes:
    return b"\x41\x6f" + struct.pack(">HIII", seq & 0xFFFF, ts & 0xFFFFFFFF, ssrc & 0xFFFFFFFF, int(session)) + opus_frame


# ═══════════════════════════════════════════════════════════════
# Audio helpers
# ═══════════════════════════════════════════════════════════════
FRAME_SEC = 0.02
HEAD_SECONDS = 6.0
SILENCE_TAIL_MS = 400


def _parse_ogg_opus(data: bytes) -> List[bytes]:
    pk, cur, p = [], b"", 0
    while p + 27 <= len(data) and data[p:p + 4] == b"OggS":
        n = data[p + 26]
        seg = data[p + 27:p + 27 + n]
        q = p + 27 + n
        for l in seg:
            cur += data[q:q + l]
            q += l
            if l < 255:
                pk.append(cur)
                cur = b""
        p = q
    return pk[2:]


async def _ffmpeg_opus(pre_args: List[str], out_args: List[str], bitrate: str = "22k") -> List[bytes]:
    ff = _ffmpeg_exe()
    if not ff:
        _err("[AUDIO] ffmpeg not found (pip install imageio-ffmpeg)")
        return []
    try:
        proc = await asyncio.create_subprocess_exec(
            ff, "-loglevel", "error", *pre_args, "-vn", "-ac", "1", "-ar", "48000", *out_args,
            "-c:a", "libopus", "-application", "voip", "-frame_duration", "20",
            "-b:a", bitrate, "-vbr", "on", "-compression_level", "10", "-cutoff", "8000",
            "-f", "ogg", "pipe:1",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
    except FileNotFoundError:
        _err("[AUDIO] ffmpeg is not installed")
        return []
    data, err = await proc.communicate()
    if proc.returncode != 0 or not data:
        _err(f"[AUDIO] ffmpeg failed: {err.decode(errors='ignore')[:200]}")
        return []
    return _parse_ogg_opus(data)


async def opus_frames_from_file(path: str, bitrate: str = "22k", start: float = 0.0,
                                duration: Optional[float] = None, volume: float = 1.0,
                                fade_in: float = 0.0) -> List[bytes]:
    if not path or not os.path.exists(path):
        return []
    pre = (["-ss", f"{start:.3f}"] if start > 0 else []) + ["-i", path]
    out: List[str] = []
    if duration:
        out += ["-t", f"{duration:.3f}"]
    filters = []
    if abs(volume - 1.0) > 0.001:
        filters.append(f"volume={max(0.0, volume):.3f}")
    if fade_in > 0:
        filters.append(f"afade=t=in:st=0:d={fade_in:.3f}")
    if filters:
        out += ["-af", ",".join(filters)]
    return await _ffmpeg_opus(pre, out, bitrate)


async def opus_silence_frames(ms: int = SILENCE_TAIL_MS) -> List[bytes]:
    return await _ffmpeg_opus(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono"],
                              ["-t", f"{ms / 1000:.3f}"])


def _clean_track_title(raw: str, max_len: int = 26) -> str:
    s = str(raw or "أغنية").strip()
    s = re.sub(r'["\'`]+', "", s)
    s = re.sub(r'\([^)]*(?:official|lyric|audio|video|hd|4k|8k|full\s*song|slowed|reverb|status)[^)]*\)', '', s, flags=re.I)
    s = re.sub(r'\[[^\]]*(?:official|lyric|audio|video|hd|4k|8k|full\s*song)[^\]]*\]', '', s, flags=re.I)
    if "|" in s:
        parts = [p.strip() for p in s.split("|") if p.strip()]
        ascii_parts = [p for p in parts if any("a" <= c.lower() <= "z" for c in p)]
        s = ascii_parts[0] if ascii_parts else parts[0]
    s = re.sub(r'\s+', ' ', s).strip(" -|/,.")
    if len(s) > max_len:
        cut = s[:max_len].rstrip(" -|/,(")
        if " " in cut and len(cut) > 12:
            cut = cut.rsplit(" ", 1)[0]
        s = cut.rstrip(" -|/,(")
    s = s.replace("[", "(").replace("]", ")")
    return s or "أغنية"


def _clean_remote_title(raw: str, max_len: int = 60) -> str:
    """عنوان نظيف ومعبّر لبحث السيرفر البديل (نحافظو على اسم الأغنية كامل)."""
    s = str(raw or "").strip()
    if re.match(r"^https?://", s, re.I):
        return ""
    s = re.sub(r'["\'`]+', "", s)
    # نحيّدو الأقواس والمعلومات الزايدة (Official Video, Lyrics, Prod by ...)
    s = re.sub(r'[\(\[][^\)\]]*[\)\]]', ' ', s)
    s = re.sub(r'\s+(?:prod(?:uced)?\s+by|official\s+(?:video|audio|music\s+video)|clip\s+officiel)\b.*$', '', s, flags=re.I)
    if "|" in s:
        parts = [p.strip() for p in s.split("|") if p.strip()]
        ascii_parts = [p for p in parts if any("a" <= c.lower() <= "z" for c in p)]
        s = ascii_parts[0] if ascii_parts else (parts[0] if parts else s)
    if "/" in s:
        parts = [p.strip() for p in s.split("/") if p.strip()]
        s = parts[0] if parts else s
    # feat/ft: نحيدوه غير كي يجي في آخر العنوان (باش ما نضيّعوش اسم الأغنية في "Artist feat. X - Song")
    s = re.sub(r'\s+[-–—]?\s*(?:ft|feat|featuring)\.?\s+[^|–—-]+$', '', s, flags=re.I)
    s = re.sub(r'@(?=\w)', '', s)
    s = re.sub(r'#\S+', ' ', s)
    s = re.sub(r'[^\w\s\u0600-\u06FF\-–—&+,.!?]', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip(" -–—|/,.()[]+&")
    if len(s) > max_len:
        cut = s[:max_len].rstrip(" -–—|/,.(")
        if " " in cut and len(cut) > 16:
            cut = cut.rsplit(" ", 1)[0]
        s = cut.rstrip(" -–—|/,.(")
    return s


def _remote_title_variants(title: str, extra_titles=None) -> List[str]:
    """عناوين نظيفة نجربوها على السيرفر البديل (بلا إضافات مثل remix تخلّي الأغنية غالطة)."""
    variants: List[str] = []
    for src in [title] + list(extra_titles or []):
        c = _clean_remote_title(src, 60)
        if c and c not in variants:
            variants.append(c)
    return variants[:4]


# ── مطابقة عنوان النتيجة مع طلب المستخدم (باش نختارو الأغنية الصحيحة ماشي أول نتيجة على العميان) ──
_AR_DIACRITICS_RE = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
_QUERY_STOPWORDS = {
    "اغنيه", "اغنية", "اغاني", "song", "songs", "similar", "official", "audio", "video", "music",
    "lyrics", "lyric", "كلمات", "فيديو", "كليب", "clip", "hd", "4k", "8k", "جديد", "جديده",
    "by", "ft", "feat", "featuring", "the", "a", "an", "and", "of", "in", "on", "from",
    "مع", "من", "في", "علي", "الى", "يا", "و",
    "يوتيوب", "youtube", "mp3", "تحميل", "download", "تشغيل", "شغل", "play", "رسمي",
    "حصري", "exclusive", "نسخه", "version", "للفنان", "للفنانة", "الفنان", "الفنانة",
    "artist", "artiste",
}
_BAD_VARIANT_WORDS = (
    "remix", "ريمكس", "cover", "slowed", "reverb", "nightcore", "karaoke", "instrumental",
    "sped up", "bass boosted", "8d audio", "بطيء", "مبطيء", "كفر",
)


def _norm_match_text(s: str) -> str:
    s = str(s or "").lower()
    # نحيّدو الاكسان/التشكيل اللاتيني (Liberté -> liberte) والفاصلة العليا (Ma'ak -> maak)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"['’`´]", "", s)
    s = _AR_DIACRITICS_RE.sub("", s)
    s = (s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
          .replace("ى", "ي").replace("ئ", "ي").replace("ؤ", "و").replace("ة", "ه").replace("ۀ", "ه"))
    s = re.sub(r"[^a-z0-9\u0600-\u06FF]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _token_variants(tok: str) -> set:
    """صيغ الكلمة العربية: نحيّدو "ال" و"و" و"ل" البادئة باش الخميس=خميس و والعراسة=ولعراسة."""
    vs = {tok}

    def add(x):
        if x and len(x) >= 2 and x not in _QUERY_STOPWORDS:
            vs.add(x)

    t = tok
    if t.startswith("و") and len(t) >= 4:
        t2 = t[1:]
        add(t2)
        if t2.startswith("ال") and len(t2) >= 5:
            add(t2[2:])
        elif t2.startswith("ل") and len(t2) >= 4:
            add(t2[1:])
    if t.startswith("ال") and len(t) >= 5:
        add(t[2:])
    if t.startswith("ل") and not t.startswith("ال") and len(t) >= 5:
        add(t[1:])
    return vs


def _track_token_list(s: str) -> List[str]:
    out, seen = [], set()
    for tok in _norm_match_text(s).split():
        if len(tok) < 2 and not tok.isdigit():
            continue
        if tok in _QUERY_STOPWORDS:
            continue
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out


def _track_tokens(s: str) -> set:
    return set(_track_token_list(s))


def _variants_hit(a_vars: set, b_vars: set) -> bool:
    if a_vars & b_vars:
        return True
    for a in a_vars:
        for b in b_vars:
            if len(a) >= 4 and len(b) >= 4 and (a in b or b in a):
                return True
    return False


def _match_info(query: str, title: str) -> Dict:
    q_toks = _track_token_list(query)
    t_toks = _track_token_list(title)
    if not q_toks or not t_toks:
        return {"q_cov": 0.0, "hits": 0, "last_hit": False, "q_count": len(q_toks)}
    qv = [_token_variants(t) for t in q_toks]
    tv = [_token_variants(t) for t in t_toks]
    hits, last_hit = 0, False
    for i, vars_ in enumerate(qv):
        if any(_variants_hit(vars_, other) for other in tv):
            hits += 1
            if i == len(qv) - 1:
                last_hit = True
    return {"q_cov": hits / len(qv), "hits": hits, "last_hit": last_hit, "q_count": len(qv)}


def _track_match_score(query: str, title: str) -> float:
    """نسبة كلمات الأغنية (المهمة) اللي كاينة في العنوان — 0.0 حتى 1.0."""
    return float(_match_info(query, title)["q_cov"])


def _is_relevant_result(query: str, title: str) -> bool:
    info = _match_info(query, title)
    if info["q_cov"] >= 0.999:
        return True
    return bool(info["q_cov"] >= 0.66 and info["last_hit"] and info["hits"] >= 2)


def _rank_results(query: str, results: List[Dict]) -> List[Dict]:
    """ترتيب نتائج البحث حسب تطابقها مع الطلب (مع عقوبة للريمكس/الكوفر/اللايف)."""
    if not results:
        return []
    nq = _norm_match_text(query)
    q_is_variant = any(w in nq for w in _BAD_VARIANT_WORDS) or ("live" in nq) or ("حفل" in nq)
    scored = []
    for idx, r in enumerate(results):
        title = str(r.get("title") or "")
        nt = _norm_match_text(title)
        info = _match_info(query, title)
        score = info["q_cov"] * 0.70 + (0.15 if info["hits"] else 0.0) + (0.15 if info["last_hit"] else 0.0)
        if nq and (nq in nt or nt in nq):
            score += 0.20
        if not q_is_variant:
            if any(w in nt for w in _BAD_VARIANT_WORDS):
                score -= 0.20
            if "live" in nt or "لايف" in nt or "حفله" in nt or "حفلة" in nt:
                score -= 0.08
        if r.get("live"):
            score -= 0.50
        scored.append((score, -idx, r))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [r for _, _, r in scored]


def _select_best_results(query: str, results: List[Dict]) -> List[Dict]:
    """النتائج المطابقة فعلاً للطلب (تسامح مع "ال" و"و" واللصق، وترفض أغنية أخرى)."""
    ranked = _rank_results(query, results)
    return [r for r in ranked
            if _is_relevant_result(query, str(r.get("title") or ""))]


def _song_query_alt(query: str) -> List[str]:
    """صيغ بحث بديلة خفيفة إذا البحث الأول ما جابش الأغنية الصحيحة."""
    q = re.sub(r"[_\s]+", " ", str(query or "").strip())
    alts: List[str] = []
    if not q:
        return alts
    # نحيّدو الكلمات الزايدة (أغنية/رسمي/...) باش البحث يركّز على اسم الأغنية والفنان
    noise = {"اغنيه", "اغنية", "اغاني", "song", "songs", "official", "audio", "video", "music",
             "lyrics", "lyric", "كلمات", "فيديو", "كليب", "clip", "يوتيوب", "youtube", "mp3",
             "تحميل", "download", "تشغيل", "شغل", "play", "رسمي", "حصري", "exclusive", "جديد",
             "جديده", "للفنان", "للفنانة", "الفنان", "الفنانة", "artist"}
    words = [w for w in q.split(" ") if w and _norm_match_text(w) not in noise]
    cleaned = " ".join(words).strip()
    if cleaned and _norm_match_text(cleaned) != _norm_match_text(q):
        alts.append(cleaned)
    # إذا كتب المستخدم "الفنان - الأغنية" أو العكس، نجربو الجزئين
    for sep in (" - ", " – ", " — ", " | "):
        if sep in cleaned:
            parts = [p.strip() for p in cleaned.split(sep) if p.strip()]
            if len(parts) == 2:
                alts.append(f"{parts[1]} {parts[0]}")
                alts.append(parts[1])
                break
    out = []
    for a in alts:
        if a and a not in out and _norm_match_text(a) != _norm_match_text(q):
            out.append(a)
    return out[:3]


async def _probe_audio_duration(path: str) -> Optional[float]:
    """مدة الملف الصوتي بالثواني عبر ffmpeg (سريع، بلا فك ترميز)."""
    ff = _ffmpeg_exe()
    if not ff or not path or not os.path.isfile(path):
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            ff, "-hide_banner", "-i", path,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        _, err = await asyncio.wait_for(proc.communicate(), 12)
        m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", (err or b"").decode("utf-8", "ignore"))
        if not m:
            return None
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        return None


def _duration_ok(got: Optional[float], expected: Optional[float]) -> bool:
    """رفض الصوت الغالط: مقاطع 30 ثانية (preview) ولا أغنية مدتها بعيدة على المتوقع."""
    try:
        got_f = float(got) if got is not None else None
    except Exception:
        got_f = None
    if got_f is None or got_f <= 0:
        return True
    if got_f < 8.0:
        return False
    if got_f > MAX_TRACK_SECONDS + 30:
        return False
    try:
        exp_f = float(expected) if expected is not None else None
    except Exception:
        exp_f = None
    if not exp_f or exp_f <= 0:
        # بلا مدة متوقعة: نرفضو المقاطع القصيرة بحال preview تاع 30 ثانية
        return got_f >= 40.0
    if got_f < 45.0 and exp_f >= 90.0:
        return False
    tol = max(40.0, 0.25 * exp_f)
    return abs(got_f - exp_f) <= tol


def _has_bangla(text: str) -> bool:
    return any("\u0980" <= ch <= "\u09FF" for ch in text)


def _has_arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06FF" for ch in text)


async def generate_tts_audio(text: str) -> Optional[str]:
    """Generate a TTS mp3 with edge-tts. Returns the file path or None."""
    if edge_tts is None:
        _err("[TTS] مكتبة edge-tts غير مثبتة")
        return None
    text = (text or "").strip()
    if not text:
        return None
    if _has_bangla(text):
        voice = "bn-BD-NabanitaNeural"
    elif _has_arabic(text):
        voice = "ar-SA-ZariyahNeural"
    else:
        voice = "en-US-JennyNeural"
    fd, tmp_mp3 = tempfile.mkstemp(suffix=".mp3", prefix="MASJON_tts_")
    os.close(fd)
    try:
        communicate = edge_tts.Communicate(text[:TTS_MAX_CHARS], voice, rate="-5%", pitch="+0Hz")
        await communicate.save(tmp_mp3)
        if os.path.exists(tmp_mp3) and os.path.getsize(tmp_mp3) > 500:
            return tmp_mp3
    except Exception as e:
        _err(f"[TTS] {e}")
    try:
        os.remove(tmp_mp3)
    except Exception:
        pass
    return None


def _ffmpeg_exe() -> Optional[str]:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    return None


def _ytdlp_cmd() -> List[str]:
    exe = shutil.which("yt-dlp")
    if exe:
        return [exe]
    return [sys.executable, "-m", "yt_dlp"]


_HERE = os.path.dirname(os.path.abspath(__file__))
_COOKIE_NAMES = ("MASJON_cookies.txt", "cookies.txt", "youtube_cookies.txt")


def _cookies_file() -> Optional[str]:
    env = os.environ.get("YT_COOKIES")
    if env and os.path.isfile(env):
        return env
    for name in _COOKIE_NAMES:
        for base in (_HERE, os.getcwd()):
            fp = os.path.join(base, name)
            if os.path.isfile(fp) and os.path.getsize(fp) > 50:
                return fp
    return None


def _remote_cfg() -> Optional[Dict]:
    url = os.environ.get("MASJON_YT_API_URL", "").strip()
    key = os.environ.get("MASJON_YT_API_KEY", "").strip()
    if not url:
        fp = os.path.join(_HERE, "MASJON_yt_api.json")
        if os.path.isfile(fp):
            try:
                d = json.load(open(fp, encoding="utf-8"))
                url, key = str(d.get("url", "")).strip(), str(d.get("key", "")).strip()
            except Exception as e:
                _err(f"MASJON_yt_api.json unreadable: {e}")
    if not url or not key or not url.startswith(("http://", "https://")):
        return None
    return {"url": url.rstrip("/"), "key": key}


_HELPER_BAD = {"url": "", "until": 0.0}


def _mark_helper_bad(url: str, seconds: float = 45.0):
    _HELPER_BAD["url"] = str(url or "").strip().rstrip("/")
    _HELPER_BAD["until"] = time.time() + seconds


def _helper_cfg() -> Optional[Dict]:
    """سيرفر الصوت تاع المالك (PC) عبر tunnel — يتسجل تلقائياً في MASJON_audio_helper.json.
    إذا الملف قدام أكثر من 90 ثانية (ماوصلش heartbeat صحيح) نعتبروه غير متوفر ونرجعو للسيرفر البديل.
    وإذا فشل الاتصال بنفس الـURL مؤخراً نتخطاوه مؤقتاً بلا ما نضيّعو 15 ثانية كل مرة."""
    fp = os.path.join(_HERE, "MASJON_audio_helper.json")
    try:
        if not os.path.isfile(fp):
            return None
        if time.time() - os.path.getmtime(fp) > 90:
            return None
        d = json.load(open(fp, encoding="utf-8"))
        url = str(d.get("url") or "").strip().rstrip("/")
        key = str(d.get("key") or "").strip()
        if url.startswith("https://") and key:
            if _HELPER_BAD.get("url") == url and time.time() < float(_HELPER_BAD.get("until") or 0):
                return None
            return {"url": url, "key": key, "helper": True}
    except Exception:
        pass
    return None


def _is_bot_block(text: str) -> bool:
    low = (text or "").lower()
    return "not a bot" in low or "sign in to confirm" in low or "cookies" in low and "sign in" in low


def _ytdlp_env() -> Dict[str, str]:
    """env لـ yt-dlp: نحيدو البروكسي المحلي (127.0.0.1/localhost) لأنه يخلي يوتيوب
    يرد 'Sign in to confirm you're not a bot' ويخلي SoundCloud يفشل. البروكسي الخارجي الحقيقي نخليوه."""
    env = dict(os.environ)
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        v = str(env.get(k) or "").strip().lower()
        if not v:
            continue
        if any(h in v for h in ("://127.0.0.1", "://localhost", "://[::1]")):
            env.pop(k, None)
    return env


def _yt_attempts() -> List[List[str]]:
    attempts: List[List[str]] = []
    ck = _cookies_file()
    if ck:
        attempts.append(["--cookies", ck])
    # الافتراضي أولاً: بلا بروكسي محلي يختار تلقائياً android_music/VISIONOS (itag 140 m4a) في ~3.4s.
    # android_vr احتياطي فقط: روابطه ترفض الطلب المفتوح (403) غالباً.
    attempts.append([])
    attempts.append(["--extractor-args", "youtube:player_client=android_music"])
    attempts.append(["--extractor-args", "youtube:player_client=android_vr"])
    return attempts


# ═══════════════════════════════════════════════════════════════
# UDP voice stream
# ═══════════════════════════════════════════════════════════════
class VoiceUDP:
    def __init__(self, ip: str, port: int, session: int, idle_silence: bool = True):
        self.ip, self.port, self.session = ip, int(port), int(session)
        self.idle_silence = idle_silence
        self.silence = []
        self.tail = 0
        self.ssrc = random.getrandbits(32)
        self.start_ts = random.randint(0x10000000, 0x3FFFFFFF)
        self.ts = self.start_ts
        self.seq = random.getrandbits(16)
        self.transport = None
        self.task = None
        self.hello_ev = asyncio.Event()
        self.rx_count = 0
        self.rx_kinds: Dict[str, int] = {}
        self.peer_samples: List[str] = []
        self.queue = deque()
        self.popped = 0
        self.idle_idx = 0
        self.stats: Dict[tuple, list] = {}
        self.is_running = False

    def _rx(self, data: bytes):
        self.rx_count += 1
        self.rx_kinds[data[:1].hex()] = self.rx_kinds.get(data[:1].hex(), 0) + 1
        if data[:1] == b"\x71":
            self.hello_ev.set()
            return
        if len(data) >= 16 and data[0] == 0x41:
            ssrc, sess = struct.unpack(">II", data[8:16])
            # غير الصوت تاع البوت نفسو (echo) اللي نتجاهلوه؛ كل لاعب آخر في السكواد نقبلوه
            if ssrc == self.ssrc:
                return
            payload = data[16:]
            st = self.stats.setdefault((ssrc, sess), [0, 0])
            st[0] += 1
            if len(payload) > 1:
                st[1] += 1
                if len(self.peer_samples) < 8:
                    sample = f"len={len(data)} ssrc={ssrc} sess={sess} head={data[:44].hex()}"
                    self.peer_samples.append(sample)
                    _log(f"peer audio sample: {sample}")

    async def hello(self, tries: int = 3, wait: float = 1.0) -> bool:
        outer = self

        class _Proto(asyncio.DatagramProtocol):
            def datagram_received(self, data, addr):
                outer._rx(data)

        loop = asyncio.get_running_loop()
        self.transport, _ = await loop.create_datagram_endpoint(_Proto, remote_addr=(self.ip, self.port))
        for _ in range(tries):
            self.transport.sendto(built_udp_hello(self.session))
            try:
                await asyncio.wait_for(self.hello_ev.wait(), wait)
                return True
            except asyncio.TimeoutError:
                pass
        _log("UDP hello echo timeout (UDP may still work)")
        return False

    def start_stream(self):
        if self.task is None:
            self.is_running = True
            self.task = asyncio.create_task(self._run())

    async def _run(self):
        nxt = time.monotonic()
        try:
            while self.is_running:
                if self.queue:
                    frame = self.queue.popleft()
                    self.popped += 1
                    self.tail = len(self.silence) and 40
                    self.idle_idx += 1
                else:
                    frame = None
                    if self.tail:
                        self.tail -= 1
                        frame = self.silence[self.tail % len(self.silence)]
                    elif self.idle_silence and self.silence:
                        # إطار صمت خفيف (SILK WB 0x48) كل 20ms حتى يبقى البوت حاضر في غرفة الصوت
                        # وما يطيحش من الـ jitter buffer تاع اللاعبين. هذا ما كان ناقص.
                        self.idle_idx += 1
                        frame = self.silence[self.idle_idx % len(self.silence)]
                if frame is not None and self.transport is not None:
                    self.transport.sendto(built_udp_audio(self.seq, self.ts, self.session, frame, self.ssrc))
                    self.seq = (self.seq + 1) & 0xFFFF
                self.ts = (self.ts + 960) & 0xFFFFFFFF
                nxt += 0.02
                d = nxt - time.monotonic()
                if d > 0:
                    await asyncio.sleep(d)
                else:
                    nxt = time.monotonic()
        except asyncio.CancelledError:
            pass
        finally:
            self.is_running = False

    def stop_audio(self):
        self.queue.clear()

    async def stop(self):
        self.is_running = False
        self.queue.clear()
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except BaseException:
                pass
            self.task = None
        if self.transport:
            self.transport.close()
            self.transport = None


# ═══════════════════════════════════════════════════════════════
# Voice dispatcher lookup
# ═══════════════════════════════════════════════════════════════
def _read_varint(d: bytes, p: int):
    r = s = 0
    while p < len(d):
        b = d[p]
        p += 1
        r |= (b & 0x7F) << s
        if not (b & 0x80):
            return r, p
        s += 7
    raise ValueError("truncated varint")


def _decode_simple(body: bytes) -> Dict:
    out, p = {}, 0
    while p < len(body):
        t, p = _read_varint(body, p)
        fn, wt = t >> 3, t & 7
        if wt == 0:
            v, p = _read_varint(body, p)
        elif wt == 2:
            l, p = _read_varint(body, p)
            v = body[p:p + l]
            p += l
            try:
                x = v.decode()
                v = x if x.isprintable() else v
            except Exception:
                pass
        else:
            raise ValueError(f"unsupported wire type {wt}")
        out[fn] = v
    return out


async def _sdk_redirect_candidates(timeout: float = 7.0) -> List[tuple]:
    """SDK verify يرجع لستة سيرفرات redirect حسب IP/المنطقة."""
    import aiohttp
    out: List[tuple] = []
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as ses:
            async with ses.post(
                VOICE_SDK_VERIFY_URL, data=VOICE_SDK_VERIFY_PAYLOAD,
                headers={
                    "Host": VOICE_SDK_DOMAIN, "Accept": "*/*", "Accept-Encoding": "identity",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Content-Length": str(len(VOICE_SDK_VERIFY_PAYLOAD)),
                }, ssl=False) as r:
                if r.status != 200:
                    _log(f"[VOICE SDK] verify HTTP {r.status}")
                    return []
                body = await r.read()
        proto = _decode_full(body)
        cands = proto.get(5) or []
        if isinstance(cands, dict):
            cands = [cands]
        for c in cands:
            if not isinstance(c, dict):
                continue
            ip, port = c.get(1), c.get(2)
            if isinstance(ip, str) and "." in ip and isinstance(port, int) and (ip, port) not in out:
                out.append((ip, port))
    except Exception as e:
        _log(f"[VOICE SDK] verify failed: {type(e).__name__}: {e}")
    return out


async def _voice_redirect_lookup(host: str, port: int, chat_id: str, region: str,
                                 timeout: float = 6.0) -> Optional[Dict]:
    writer = None
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, int(port)), timeout)
        pkt = built_voice_redirect_packet(chat_id, region)
        writer.write(pkt[:4])
        await writer.drain()
        writer.write(pkt[4:])
        await writer.drain()
        hdr = await asyncio.wait_for(reader.readexactly(4), timeout)
        n = struct.unpack(">I", hdr)[0]
        if n == 0 or n > 65535:
            return None
        body = await asyncio.wait_for(reader.readexactly(n), timeout)
        res = _decode_full(body)
        ip, prt = res.get(1), res.get(2)
        if isinstance(ip, str) and "." in ip and isinstance(prt, int):
            return res
    except Exception as e:
        _log(f"[VOICE SDK] redirect {host}:{port} error: {type(e).__name__}: {e}")
    finally:
        if writer:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
    return None


async def send_voice_server(chat_id: str, region: str = "BD", timeout: float = 8.0) -> Optional[Dict]:
    # 1) SDK verify -> redirect servers (نفس edge اللي يتصل بيه اللاعبين في اللعبة)
    sdk_cands = await _sdk_redirect_candidates(min(7.0, timeout))
    if sdk_cands:
        _log("[VOICE SDK] redirect servers: " + ", ".join(f"{h}:{p}" for h, p in sdk_cands))
    redirects = list(sdk_cands)
    for hp in VOICE_REDIRECT_FALLBACKS:
        if hp not in redirects:
            redirects.append(hp)
    for host, port in redirects:
        res = await _voice_redirect_lookup(host, port, chat_id, region, timeout=min(6.0, timeout))
        if res:
            _log(f"[VOICE SDK] room={chat_id} edge -> {res.get(1)}:{res.get(2)} (via {host}:{port})")
            return res
    # 2) الديسپاتشر القديم (احتياطي فقط)
    pkt = built_voice_server_packet(chat_id, region)
    for host, port in VOICE_DISPATCHERS:
        writer = None
        try:
            _log(f"Connecting dispatcher {host}:{port} | room={region}_{chat_id}")
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, int(port)), timeout)
            writer.write(pkt[:4])
            await writer.drain()
            writer.write(pkt[4:])
            await writer.drain()
            hdr = await asyncio.wait_for(reader.readexactly(4), timeout)
            n = struct.unpack(">I", hdr)[0]
            if n == 0 or n > 65535:
                continue
            body = await asyncio.wait_for(reader.readexactly(n), timeout)
            res = _decode_simple(body)
            ip, prt = res.get(1), res.get(2)
            if isinstance(ip, str) and isinstance(prt, int):
                _log(f"Redirect (legacy) -> {ip}:{prt}")
                return res
        except Exception as e:
            _log(f"Dispatcher {host}:{port} error: {e}")
        finally:
            if writer:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass
    return None


def _decode_full(body: bytes) -> Dict:
    out, p = {}, 0
    while p < len(body):
        t, p = _read_varint(body, p)
        fn, wt = t >> 3, t & 7
        if wt == 0:
            v, p = _read_varint(body, p)
        elif wt == 2:
            l, p = _read_varint(body, p)
            raw = body[p:p + l]
            p += l
            if not raw:
                v = ""
            else:
                try:
                    x = raw.decode()
                    if x.isprintable():
                        v = x
                    else:
                        raise ValueError
                except Exception:
                    try:
                        n = _decode_full(raw)
                        v = n if n else raw.hex()
                    except Exception:
                        v = raw.hex()
        else:
            raise ValueError(f"unsupported wire type {wt}")
        if fn in out:
            if not isinstance(out[fn], list):
                out[fn] = [out[fn]]
            out[fn].append(v)
        else:
            out[fn] = v
    return out


def _decode_bin(b: bytes) -> Dict:
    p = 8

    def s16():
        nonlocal p
        l = struct.unpack(">H", b[p:p + 2])[0]
        p += 2
        v = b[p:p + l].decode(errors="ignore")
        p += l
        return v

    d = {"type": "BIN", "uuid": s16(), "device42": s16(), "dev_chat": s16(), "uid": s16()}
    p += 4
    d["session"] = struct.unpack(">H", b[p:p + 2])[0]
    p += 2
    d["local_ip"] = s16()
    d["server_ip"] = s16()
    p += 2
    d["port"] = struct.unpack(">H", b[p:p + 2])[0]
    p += 2
    d["stamp"] = struct.unpack(">I", b[p:p + 4])[0]
    return d


STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "MASJON_music_state.json")

for _old in glob.glob(os.path.join(tempfile.gettempdir(), "MASJON_*")):
    shutil.rmtree(_old, ignore_errors=True) if os.path.isdir(_old) else os.remove(_old)


async def _duration(path: str) -> float:
    proc = await asyncio.create_subprocess_exec(
        _ffmpeg_exe(), "-hide_banner", "-i", path,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err.decode(errors="ignore"))
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0


def _parse_mix(node, out: List[Dict]):
    if isinstance(node, dict):
        v = node.get("playlistPanelVideoRenderer")
        if v and v.get("videoId"):
            t = v.get("title") or {}
            title = t.get("simpleText") or "".join(r.get("text", "") for r in t.get("runs", []))
            secs = None
            try:
                secs = 0
                for x in v["lengthText"]["simpleText"].split(":"):
                    secs = secs * 60 + int(x)
            except Exception:
                secs = None
            out.append({"id": v["videoId"], "title": title or "Unknown", "duration": secs, "live": False,
                        "url": f"https://www.youtube.com/watch?v={v['videoId']}"})
        for x in node.values():
            _parse_mix(x, out)
    elif isinstance(node, list):
        for x in node:
            _parse_mix(x, out)


async def _youtube_mix(video_id: str) -> List[Dict]:
    import aiohttp
    body = {"context": {"client": {"clientName": "WEB", "clientVersion": "2.20250101.00.00", "hl": "en"}},
            "videoId": video_id, "playlistId": "RD" + video_id}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as ses:
            async with ses.post("https://www.youtube.com/youtubei/v1/next", json=body) as r:
                data = await r.json()
        out: List[Dict] = []
        _parse_mix(data, out)
        return out
    except Exception as e:
        _err(f"[MIX] {e}")
        return []


# ═══════════════════════════════════════════════════════════════
# Player (one voice session per bot)
# ═══════════════════════════════════════════════════════════════
def _m(*lines: str) -> str:
    # سطور جاهزة من MASJON_theme (تبدا بـ [B]) نتركها كما هي، والعادية نزيدلها [B][C]
    out = []
    for ln in lines:
        ln = str(ln)
        out.append(ln if (not ln or ln.startswith("[B]")) else f"[B][C]{ln}")
    return "\n".join(out)


def _normalize_room(chat_code, region: str) -> Optional[str]:
    if chat_code is None:
        return None
    s = str(chat_code).strip()
    if not s:
        return None
    for pfx in ("VN_", "BB_", "IDC1_", f"{str(region or 'BD').upper()}_"):
        if s.startswith(pfx):
            s = s[len(pfx):]
            break
    if s.isdigit() or "_" in s:
        return s
    return None


class MusicPlayer:
    def __init__(self, persist: bool = True):
        self._persist = bool(persist)
        self.region = "BD"
        self.bot_uid: Optional[int] = None
        self.room_id: Optional[str] = None
        self.squad_id = None
        self.voice_uid = None          # معرف الصوت الفعلي (قد يختلف بصفر بادئ عند نفس الـ edge)
        self.voice_edge: Optional[str] = None
        self.udp: Optional[VoiceUDP] = None
        self.voice_task: Optional[asyncio.Task] = None
        self._ready: Optional[asyncio.Event] = None
        self._last_events: list = []
        self._lock: Optional[asyncio.Lock] = None
        self._tasks = set()
        self._cleanup_task: Optional[asyncio.Task] = None
        self._play_token = 0
        self._dl_proc = None
        self.now_playing: Optional[str] = None
        self.last_active = time.monotonic()
        self.volume = 100
        self.mode = "off"
        self.paused = False
        self.current: Optional[Dict] = None
        self.queue_next: List[Dict] = []
        self.history: List[str] = []
        self.pos = 0.0
        self.track_path: Optional[str] = None
        self.stream_url: Optional[str] = None   # رابط يوتيوب المباشر للبث الفوري بلا تحميل
        self.stream_headers: Dict[str, str] = {}  # هيدرات yt-dlp المطابقة للرابط المباشر
        self._fast_retry = 0
        self.overlay: Optional[tuple] = None
        self._next_file: Optional[tuple] = None
        self._prefetch: Optional[asyncio.Task] = None
        self._engine_task: Optional[asyncio.Task] = None
        self._gen = 0
        self._reply = None
        self._fade_in = False
        self._welcomed_squad = None
        self._welcomed_at = 0.0
        self.seed_title = ""
        self._last_yt_id: Optional[str] = None
        self._last_yt_title: Optional[str] = None
        self._load_state()

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    @property
    def voice_running(self) -> bool:
        return bool(self.udp and self.udp.is_running and self.voice_task and not self.voice_task.done())

    def set_squad(self, squad_id, chat_code, region, bot_uid):
        try:
            self.region = str(region or self.region or "BD").upper()
            if bot_uid:
                self.bot_uid = int(bot_uid)
            room = _normalize_room(chat_code, self.region)
            if not room:
                return
            changed = room != self.room_id
            self.room_id = room
            self.squad_id = squad_id
            _log(f"set_squad: squad={squad_id} chat_code={chat_code} room={room} changed={changed}")
            if changed and self.voice_running:
                _log("Squad changed -> moving to the new voice room")
                self._gen += 1
                self._spawn(self.stop_voice())
            if changed:
                self._save_state()
            if self.mode != "off":
                self._start_engine()
            elif self.bot_uid:
                # تسخين اتصال الصوت مسبقاً باش أول /play يبدا الصوت فوراً
                self._spawn(self._prewarm_voice())
        except Exception as e:
            _err(f"set_squad: {e}")

    async def _prewarm_voice(self):
        try:
            if self.room_id and self.bot_uid and not self.voice_running:
                await self.ensure_voice()
        except Exception as e:
            _err(f"prewarm voice: {e}")

    def _spawn(self, coro):
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return t

    async def stop_voice(self):
        self.now_playing = None
        if self.udp is not None:
            try:
                await self.udp.stop()
            except Exception:
                pass
            self.udp = None
        if self.voice_task and not self.voice_task.done():
            self.voice_task.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(self.voice_task), timeout=2.0)
            except BaseException:
                pass
        self.voice_task = None
        self.voice_uid = None
        self.voice_edge = None

    @staticmethod
    def _parse_edge(edge: str):
        try:
            ip, _, port = str(edge).rpartition(":")
            return ip.strip(), int(port)
        except Exception:
            return None, None

    async def _session_has_peer(self, bot_uid, wait: float = 3.5) -> bool:
        """نتأكدو واش البوت دخل للغرفة الصحيحة: إما سمعنا صوت لاعب آخر (UDP 0x41)
        ولا وصلنا type 36 فيه لاعب غير البوت. على الـ edge الغالط الغرفة تبان فارغة
        (كانو يوصل غير type 9 وtype 36 فيه البوت وحدو)."""
        uid_s = str(self.voice_uid or bot_uid or "")
        end = time.monotonic() + wait
        while True:
            udp = self.udp
            if udp and udp.is_running and any(v[0] > 0 for v in list(udp.stats.values())):
                return True
            for ev in list(getattr(self, "_last_events", None) or []):
                try:
                    hdr = ev.get(1) if isinstance(ev, dict) else None
                    if isinstance(hdr, dict) and hdr.get(1) == 36:
                        ppl = ev.get(2)
                        if isinstance(ppl, str):
                            ppl = [ppl]
                        if isinstance(ppl, list) and any(str(p) != uid_s for p in ppl if p):
                            return True
                except Exception:
                    pass
            if time.monotonic() >= end:
                return False
            await asyncio.sleep(0.1)

    async def _prepare_voice_identity(self, edge: str):
        """نختارو معرف صوت فريد على نفس الـ edge: البوت الأصلي ياخذ uid العادي،
        وأي غرفة ثانية على نفس الـ edge تاخذ نفس الرقم بصفر بادئ (session مختلف)
        باش ما يطيحش صوت الغرفة القديمة. الـ edge يعتبر الـ uid نص مختلف = session جديد."""
        async with _get_voice_uid_lock():
            self.voice_edge = edge
            self.voice_uid = _alloc_voice_uid(edge, self.bot_uid, me=self)

    async def ensure_voice(self) -> bool:
        if self.voice_running:
            return True
        if not self.room_id or not self.bot_uid:
            return False
        async with self._get_lock():
            if self.voice_running:
                return True
            await self.stop_voice()
            # 1) الديسپاتشر (الطريق الرسمي)
            res = None
            try:
                res = await send_voice_server(self.room_id, self.region)
            except Exception as e:
                _err(f"voice dispatcher error: {e}")
            # 2) نجمعو كل الـ edges الحية تاع اللعبة + نتاع الديسپاتشر
            game_edges = _detect_game_voice_edges()
            candidates: List[str] = []

            def add(edge):
                e = str(edge or "").strip()
                if not e or ":" not in e or e in candidates:
                    return
                ip, port = self._parse_edge(e)
                if ip and port:
                    candidates.append(f"{ip}:{port}")

            for e in game_edges:
                add(e)
            if res and isinstance(res.get(1), str) and isinstance(res.get(2), int):
                add(f"{res[1]}:{res[2]}")
            if not candidates:
                _err(f"Could not get any voice edge (room={self.room_id})")
                return False
            _log(f"voice candidates ({len(candidates)}) room={self.room_id}: {', '.join(candidates)}")

            # 3) نجربو الكانديات واحد واحد: أول edge فيه لاعبين آخرين (peers) هو الصحيح
            for edge in candidates:
                ip, port = self._parse_edge(edge)
                if not ip or not port:
                    continue
                await self._prepare_voice_identity(f"{ip}:{port}")
                _log(f"Voice trying edge {ip}:{port} room={self.room_id} uid={self.voice_uid}")
                self._last_events = []
                self._ready = asyncio.Event()
                self.voice_task = asyncio.create_task(
                    self._run_voice_session(ip, port, self.room_id, self.voice_uid, self._ready)
                )
                try:
                    await asyncio.wait_for(self._ready.wait(), 20)
                except asyncio.TimeoutError:
                    _log(f"edge {ip}:{port} not ready in 20s")
                if self.voice_running:
                    has_peer = await self._session_has_peer(self.bot_uid, 3.5)
                    udp = self.udp
                    _log(f"edge {ip}:{port} peer={has_peer} rx={udp.rx_count if udp else 0} "
                         f"kinds={udp.rx_kinds if udp else {}}")
                    if has_peer:
                        _log(f"Voice edge selected: {ip}:{port}")
                        return True
                await self.stop_voice()
                await asyncio.sleep(0.2)

            # حتى edge ما فيه peers دوك (السكواد فارغ/اللاعبين خرجو): نبقاو على أول edge
            # (game edge) باش كي يرجعو اللاعبين للغرفة الصوت يوصل مباشرة بلا مشاكل.
            fallback = candidates[0]
            ip, port = self._parse_edge(fallback)
            if ip and port:
                await self._prepare_voice_identity(f"{ip}:{port}")
                _log(f"Voice no peers on any edge; staying on game edge {fallback} uid={self.voice_uid}")
                self._last_events = []
                self._ready = asyncio.Event()
                self.voice_task = asyncio.create_task(
                    self._run_voice_session(ip, port, self.room_id, self.voice_uid, self._ready)
                )
                try:
                    await asyncio.wait_for(self._ready.wait(), 20)
                except asyncio.TimeoutError:
                    pass
            return self.voice_running

    async def _run_voice_session(self, ip, port, chat_id, uid, ready: asyncio.Event, timeout: float = 8.0):
        region = self.region
        events: list = []
        self._last_events = events
        writer = None
        pump_task = None
        ping_task = None
        udp = None

        async def rx(reader, t=None):
            t = t or timeout
            hdr = await asyncio.wait_for(reader.readexactly(4), t)
            n = struct.unpack(">I", hdr)[0]
            if n == 0 or n > 65535:
                raise ValueError(f"bad response length: {n}")
            body = await asyncio.wait_for(reader.readexactly(n), t)
            return _decode_bin(body) if body[:4] == b"\xfe\xff\xff\x7f" else _decode_full(body)

        async def rx_event(reader):
            hdr = await asyncio.wait_for(reader.readexactly(4), 180)
            n = struct.unpack(">I", hdr)[0]
            if n == 0 or n > 65535:
                raise ValueError(f"bad response length: {n}")
            body = await asyncio.wait_for(reader.readexactly(n), timeout)
            return _decode_bin(body) if body[:4] == b"\xfe\xff\xff\x7f" else _decode_full(body)

        async def tx(w, pkt):
            w.write(pkt[:4])
            await w.drain()
            w.write(pkt[4:])
            await w.drain()

        now_stamp = lambda: int(time.time() * 1000) & 0xFFFFFFFF

        try:
            _log(f"Voice connecting {ip}:{port} | room={chat_id} | uid={uid}")
            reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, int(port)), timeout)

            await tx(writer, built_voice_auth_packet(chat_id, uid, region))
            auth = await rx(reader)
            st_obj = auth.get(1) if isinstance(auth.get(1), dict) else {}
            session = auth.get(3)
            udp_port = auth.get(2)
            if not isinstance(session, int) or not isinstance(udp_port, int):
                _err(f"Invalid voice AUTH response: {auth}")
                return
            _log(f"Voice status={st_obj.get(2)} session={session} udp_port={udp_port}")

            async def pump():
                try:
                    while True:
                        ev = await rx_event(reader)
                        events.append(ev)
                        try:
                            _log(f"voice event: {json.dumps(ev, ensure_ascii=False, default=str)[:320]}")
                        except Exception:
                            pass
                        if len(events) > 200:
                            del events[:100]
                except (asyncio.CancelledError, asyncio.IncompleteReadError, asyncio.TimeoutError):
                    pass
                except Exception as e:
                    _log(f"Voice reader error: {e}")

            pump_task = asyncio.create_task(pump())

            def seen(typ):
                return any(isinstance(e, dict) and isinstance(e.get(1), dict) and e[1].get(1) == typ for e in events)

            async def wait_type(typ, t):
                end = time.time() + t
                while time.time() < end:
                    if seen(typ):
                        return True
                    await asyncio.sleep(0.05)
                return False

            await tx(writer, built_voice_ping_packet(session, region))
            await asyncio.sleep(0.1)
            await tx(writer, built_voice_bin_packet(session, uid, chat_id, ip, int(port), now_stamp(), region))

            udp = VoiceUDP(ip, udp_port, session, idle_silence=True)
            udp.silence = await opus_silence_frames(400)
            if not udp.silence:
                udp.silence = [UDP_SILENCE]
            hello_ok = await udp.hello()
            _log(f"UDP hello ok={hello_ok} remote={ip}:{udp_port}")
            await asyncio.sleep(1.5)

            burst = (
                built_voice_type30_packet(session, chat_id, value=udp.start_ts, region=region)
                + built_voice_join_batch(session, uid, chat_id, region)
                + built_voice_all_packet(session, chat_id, region)
            )
            await tx(writer, burst)

            udp.start_stream()
            self.udp = udp

            ok_1f = await wait_type(0x1F, 4.0)
            ok_24 = await wait_type(0x24, 4.0)
            ok_38 = await wait_type(0x38, 4.0)
            _log(f"Voice ready acks: 0x1f={ok_1f} 0x24={ok_24} 0x38={ok_38}")
            await tx(writer, built_voice_bin_packet(session, uid, chat_id, ip, int(port), now_stamp(), region))

            self.last_active = time.monotonic()
            ready.set()
            _log("Voice active! Keep-alive ping running (5s).")

            async def ping_loop():
                try:
                    tick = 0
                    while not writer.is_closing():
                        await asyncio.sleep(5)
                        await tx(writer, built_voice_ping_packet(session, region))
                        tick += 1
                        if tick % 12 == 0 and udp is self.udp:
                            peers = {k: v for k, v in udp.stats.items() if v[0] > 0}
                            _log(f"voice diag: rx={udp.rx_count} kinds={udp.rx_kinds} peers={len(peers)} "
                                 f"popped={udp.popped} queued={len(udp.queue)} mode={self.mode} paused={self.paused}")
                        # ⚠️ حيّدنا مراقبة "Game voice edge changed" اللي كانت تعاود تربط البوت
                        # كل 20 ثانية (reconnect loop) وتقطع الصوت على السكواد.
                except asyncio.CancelledError:
                    pass
                except Exception as e:
                    _log(f"Voice ping error: {e}")

            ping_task = asyncio.create_task(ping_loop())
            while not pump_task.done():
                await asyncio.sleep(1)
                if udp.queue:
                    self.last_active = time.monotonic()
                elif self.mode == "off" and time.monotonic() - self.last_active > IDLE_DISCONNECT_SECONDS:
                    _log("Voice idle for too long - leaving the voice channel")
                    break
            _log("Voice connection closed.")
        except asyncio.CancelledError:
            pass
        except Exception as e:
            _err(f"Voice session error: {type(e).__name__}: {e}")
        finally:
            ready.set()
            if ping_task:
                ping_task.cancel()
            if udp:
                if self.udp is udp:
                    self.udp = None
                await udp.stop()
            if pump_task:
                pump_task.cancel()
            if writer:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass
            _log(f"Voice session stats: rx={udp.rx_count if udp else 0}")
            self.now_playing = None

    def _save_state(self):
        if not getattr(self, "_persist", True):
            return
        try:
            data = {k: getattr(self, k) for k in ("volume", "mode", "paused", "current", "queue_next",
                                                  "history", "pos", "room_id", "region")}
            with open(STATE_FILE + ".tmp", "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(STATE_FILE + ".tmp", STATE_FILE)
        except Exception as e:
            _err(f"save state: {e}")

    def _load_state(self):
        if not getattr(self, "_persist", True):
            return
        try:
            with open(STATE_FILE, encoding="utf-8-sig") as f:
                for k, v in json.load(f).items():
                    setattr(self, k, v)
        except FileNotFoundError:
            pass
        except Exception as e:
            _err(f"load state: {e}")

    def _start_engine(self):
        if self._engine_task is None or self._engine_task.done():
            self._engine_task = self._spawn(self._engine())

    def _interrupt(self):
        self._gen += 1
        if self.udp:
            self.udp.queue.clear()

    def _drop_files(self):
        if self._prefetch and not self._prefetch.done():
            self._prefetch.cancel()
        self._prefetch = None
        if self._next_file:
            _remove_path(self._next_file[1])
            self._next_file = None
        if self.track_path and self.mode != "loop":
            _remove_path(self.track_path)
        self.track_path = None
        self.stream_url = None

    async def _engine(self):
        fails = 0
        while self.mode != "off" or self.overlay:
            try:
                active = self.mode != "off" and not self.paused
                if not active and not self.overlay:
                    await asyncio.sleep(0.2)
                    continue
                # ما نحمّلوش ونحاولوش نشغّلوا الموسيقى قبل ما يكون البوت داخل سكواد
                if not self.room_id or not self.bot_uid:
                    await asyncio.sleep(1)
                    continue
                if active and not await self._ensure_file():
                    if self.mode == "off" and not self.overlay:
                        break
                    fails += 1
                    await asyncio.sleep(min(5 * fails, 30))
                    continue
                if not await self.ensure_voice():
                    await asyncio.sleep(2)
                    continue
                if self.overlay:
                    await self._play_overlay()
                    continue
                if not (self.mode != "off" and not self.paused and (self.track_path or self.stream_url)):
                    continue
                if self.mode == "radio":
                    self._start_prefetch()
                gen, start = self._gen, self.pos
                vol = self.volume / 100.0
                filters = f"volume={vol:.3f},alimiter=limit=0.95:level=false"
                if self._fade_in:
                    filters = f"volume={vol:.3f},afade=t=in:st=0:d={FADE_SECONDS},alimiter=limit=0.95:level=false"
                    self._fade_in = False
                ended, sent = await self._stream(
                    self._track_input(start),
                    ["-af", filters], gen, track=True)
                _log(f"stream ended: ended={ended} sent={sent} start={start:.1f}")
                if not ended:
                    continue
                if sent == 0 and start == 0:
                    if self.stream_url and self._fast_retry < 2:
                        self._fast_retry += 1
                        _log(f"fast stream failed (try {self._fast_retry}); re-resolving with another client")
                        ok = await self._reresolve_fast()
                        if not ok:
                            fails += 1
                            await asyncio.sleep(min(5 * fails, 20))
                        continue
                    if self.stream_url:
                        _log("fast streams all failed; switching to local download")
                        self.stream_url = None
                        self.stream_headers = {}
                        self._fast_retry = 0
                        continue
                    fails += 1
                    _err("this audio could not be decoded")
                    await asyncio.sleep(min(10 * fails, 60))
                else:
                    fails = 0
                self._finish_track()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                _err(f"engine: {e}")
                await asyncio.sleep(1)

    def _finish_track(self):
        self.pos = 0.0
        if self.mode == "radio":
            _remove_path(self.track_path)
            self.track_path = None
            self.stream_url = None
            self.stream_headers = {}
            self._fast_retry = 0
            self.current = None
        self._save_state()

    async def _stream(self, in_args, out_args, gen, track=False, keep=False):
        udp = self.udp
        if not udp:
            return False, 0
        proc = await asyncio.create_subprocess_exec(
            _ffmpeg_exe(), "-loglevel", "error", "-nostdin", *in_args, "-vn", *out_args,
            # بروفيل الصوت تاع Free Fire: Opus SILK WB (TOC 0x48) 20ms.
            # مهم: libopus مع 24k+ على الموسيقى يتحول لـ CELT-WB (0xb8) واللعبة ما تفكّوش
            # مزيان -> ضجيج. 22k VBR مع voip يبقى 100% SILK-WB 0x48.
            "-ac", "1", "-ar", "48000", "-c:a", "libopus", "-application", "voip",
            "-frame_duration", "20", "-b:a", "22k", "-vbr", "on", "-compression_level", "10",
            "-cutoff", "8000", "-page_duration", "20000", "-f", "ogg", "pipe:1",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        if not keep:
            udp.queue.clear()
        buffered = len(udp.queue)
        base, sent, packets, part, non_silk = udp.popped + buffered, 0, 0, b"", 0
        silence_frame = next((f for f in (udp.silence or []) if f and (f[0] & 0xF8) == 0x48), UDP_SILENCE)
        start = self.pos
        saved = time.monotonic()

        def alive():
            return gen == self._gen and udp is self.udp and udp.is_running

        def mark():
            nonlocal saved
            if track:
                self.pos = start + max(0, udp.popped - base) * FRAME_SEC
                if time.monotonic() - saved > 5:
                    saved = time.monotonic()
                    self._save_state()

        try:
            while alive():
                try:
                    head = await proc.stdout.readexactly(27)
                    seg = await proc.stdout.readexactly(head[26])
                    body = await proc.stdout.readexactly(sum(seg))
                except asyncio.IncompleteReadError:
                    break
                p = 0
                for size in seg:
                    part += body[p:p + size]
                    p += size
                    if size < 255:
                        packets += 1
                        if packets > 2 and alive():
                            # حماية إضافية: أي إطار ماشي SILK-WB (0x48) نبدلوه بصمت نظيف
                            if part and (part[0] & 0xF8) == 0x48:
                                udp.queue.append(part)
                            else:
                                non_silk += 1
                                udp.queue.append(silence_frame)
                            sent += 1
                        part = b""
                while alive() and len(udp.queue) > 50:
                    mark()
                    await asyncio.sleep(0.1)
                mark()
            while alive() and udp.queue:
                mark()
                await asyncio.sleep(0.1)
            if non_silk:
                _err(f"[AUDIO] replaced {non_silk} non-SILK frames")
            return alive(), sent
        finally:
            if proc.returncode is None:
                proc.kill()
            await proc.communicate()

    def _track_input(self, start: float = 0.0) -> List[str]:
        """وسائط ffmpeg لإدخال الأغنية: ملف محلي أو رابط بث مباشر من يوتيوب."""
        src = self.track_path or self.stream_url
        if src and src.startswith(("http://", "https://")):
            out = [
                "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "2",
            ]
            hdrs = self.stream_headers or {}
            if hdrs:
                # لازم نفس User-Agent/الهيدرات اللي استعملهم yt-dlp وإلا googlevideo يرد 403
                hdr_txt = "".join(f"{k}: {v}\r\n" for k, v in hdrs.items() if v)
                out += ["-headers", hdr_txt]
            elif "googlevideo.com" in src or "youtube.com" in src:
                out += ["-headers", "Referer: https://www.youtube.com/\r\nUser-Agent: Mozilla/5.0\r\n"]
            else:
                out += ["-headers", "User-Agent: Mozilla/5.0\r\n"]
            if start > 0:
                out += ["-ss", f"{start:.2f}"]
            return out + ["-i", src]
        pre = ["-ss", f"{start:.2f}"] if start > 0 else []
        return (pre + ["-i", src]) if src else []

    async def _play_overlay(self):
        path, temp = self.overlay
        dur = await _duration(path)
        gen = self._gen
        if self.mode == "loop" and not self.paused and self.track_path:
            if not self._fade_in:
                buffered = len(self.udp.queue) * FRAME_SEC
                self.pos += buffered
                vol = self.volume / 100.0
                ok, _ = await self._stream(
                    ["-ss", f"{self.pos:.2f}", "-i", self.track_path],
                    ["-af", f"volume={vol:.3f},afade=t=out:st=0:d={FADE_SECONDS},alimiter=limit=0.95:level=false", "-t", str(FADE_SECONDS)],
                    gen, track=False, keep=True)
                if not ok:
                    self.pos -= buffered
                    return
                self.pos += FADE_SECONDS
                self._fade_in = True
                self._save_state()
            ended, _ = await self._stream(["-i", path], ["-af", "alimiter=limit=0.95:level=false"], gen)
        elif self.mode != "off" and not self.paused and (self.track_path or self.stream_url) and dur:
            vol = self.volume / 100.0 * DUCK_LEVEL
            graph = (f"[0:a]volume={vol:.3f}[m];[1:a]aformat=channel_layouts=mono,volume=0.95[v];"
                     f"[m][v]amix=inputs=2:normalize=0:dropout_transition=0,alimiter=limit=0.95:level=false")
            ended, _ = await self._stream(
                self._track_input(self.pos) + ["-i", path],
                ["-filter_complex", graph, "-t", f"{dur:.2f}"], gen, track=True)
        else:
            ended, _ = await self._stream(["-i", path], ["-af", "alimiter=limit=0.95:level=false"], gen)
        if ended:
            self.overlay = None
            if temp:
                _remove_path(path)

    async def _ensure_file(self) -> bool:
        if self.mode == "loop":
            self.track_path = os.path.join(_HERE, AMBIENT_FILE)
            if os.path.isfile(self.track_path):
                return True
            self.track_path = None
            return False
        if self.track_path and os.path.isfile(self.track_path):
            return True
        if self.mode == "radio" and self.stream_url and self.current:
            return True
        token = self._play_token
        if not self.current:
            if not self.queue_next:
                await self._fill_queue()
            if not self.queue_next or token != self._play_token:
                if (self.mode == "radio" and not self.current and not self.queue_next
                        and token == self._play_token):
                    _log("[AUTO] no relevant next track - stopping radio")
                    self.mode = "off"
                    self._save_state()
                return False
            self.current = self.queue_next.pop(0)
            self.history = (self.history + [self.current["id"]])[-60:]
            self.pos = 0.0
        track = self.current
        if self._prefetch and not self._prefetch.done():
            await asyncio.wait([self._prefetch])
        path = None
        if self._next_file and self._next_file[0] == track["id"]:
            path, self._next_file = self._next_file[1], None
        if not path:
            path = await self.download_audio(track["url"], title=track["title"],
                                             expected_duration=track.get("duration"))
        if token != self._play_token or self.current is not track:
            if path:
                _remove_path(path)
            return False
        if not path:
            self.current = None
            return False
        self.track_path = path
        self._save_state()
        if self._reply:
            try:
                await self._reply(_m(TH.ok(
                     f"نشغّل دوك: [38BDF8]{_clean_track_title(track['title'], 22)} ⏱ {int(track.get('duration') or 0)//60}:{int(track.get('duration') or 0)%60:02d}")))
            except Exception:
                pass
        return True

    def _start_prefetch(self):
        if self._next_file or (self._prefetch and not self._prefetch.done()):
            return

        async def job():
            token = self._play_token
            if not self.queue_next:
                await self._fill_queue()
            if not self.queue_next or token != self._play_token:
                return
            nxt = self.queue_next[0]
            # وقت التشغيل المباشر ما نحمّلوش محلياً (yt-dlp محجوب على Render ويستهلك CPU على الفارغ)
            path = await self.download_audio(nxt["url"], title=nxt["title"],
                                             allow_local=not bool(_remote_cfg()),
                                             expected_duration=nxt.get("duration"))
            if path and token == self._play_token:
                self._next_file = (nxt["id"], path)
            elif path:
                _remove_path(path)

        self._prefetch = self._spawn(job())

    def _related_results(self, seed_query: str, title: str, results: List[Dict]) -> List[Dict]:
        """نقبلو غير النتائج اللي عندها علاقة حقيقية بالأغنية/الفنان (باش ما نلعبوش أغاني غريبة)."""
        base = _clean_remote_title(str(seed_query or ""), 60) or _clean_remote_title(str(title or ""), 60)
        # radio: ما نربطوش الأغاني غير بكلمات قصيرة/عامة (علي، شيخ، شاب...) باش ما نلعبوش أغاني غريبة
        generic = {"live", "لايف", "حفل", "حفله", "حفلة", "ريمكس", "remix", "ثنائي", "رائع"}
        refs = []
        for x in (seed_query, title):
            for tok in _track_token_list(str(x or "")):
                for v in _token_variants(tok):
                    if len(v) < 4 or v.isdigit() or v in generic or v in _BAD_VARIANT_WORDS:
                        continue
                    if v not in refs:
                        refs.append(v)
        out = []
        for r in results:
            if r.get("live"):
                continue
            rt = str(r.get("title") or "")
            if base and _is_relevant_result(base, rt):
                out.append(r)
                continue
            tv = [_token_variants(t) for t in _track_token_list(rt)]
            if refs and any(_variants_hit({qv}, x) for qv in refs for x in tv):
                out.append(r)
        return _rank_results(base, out) if base else out

    async def _fill_queue(self):
        if not self.history:
            return
        seed = self.history[-1]
        # مع السيرفر البديل/الهيلبر (Render محجوب من يوتيوب) نتخطاو youtubei mix ونستعمل البحث عبر السيرفر مباشرة
        found = [] if (_remote_cfg() or _helper_cfg() or str(seed).startswith("sc")) else await _youtube_mix(seed)
        title = _clean_remote_title((self.current or {}).get("title") or "", 60)
        seed_text = _clean_remote_title(str(self.seed_title or ""), 60)
        if found:
            # حتى نتائج youtube mix نفلتروهم باش ما يتسربوش أغاني غريبة للـ radio
            found = self._related_results(seed_text or title, title, found)
        if not found:
            queries = []
            for base in (seed_text, title[:40]):
                if base:
                    q = re.sub(r"[_\s]+", " ", f"{base} similar songs").strip()
                    if q not in queries:
                        queries.append(q)
            for q in queries[:2]:
                res = [r for r in await self.search_youtube(q) if not r["live"]]
                found = self._related_results(seed_text or title, title, res)
                if found:
                    break
        fresh = [r for r in found if r["id"] not in self.history
                 and (r["duration"] is None or 60 <= r["duration"] <= 600)]
        if not fresh and len(self.history) > 1:
            self.history = self.history[-1:]
        self.queue_next = fresh[:10]

    def stop_audio(self) -> bool:
        was = self.mode != "off" or bool(self.overlay)
        self._play_token += 1
        self._drop_files()
        if self.overlay and self.overlay[1]:
            _remove_path(self.overlay[0])
        self.overlay = None
        self._fade_in = False
        self.stream_headers = {}
        self._fast_retry = 0
        self.mode, self.paused, self.current, self.pos = "off", False, None, 0.0
        self.queue_next, self.history = [], []
        self._interrupt()
        self._save_state()
        return was

    async def welcome_after_join(self, squad_id):
        fp = os.path.join(_HERE, WELCOME_FILE)
        await asyncio.sleep(WELCOME_DELAY)
        if squad_id != self.squad_id or not self.room_id or self.paused or not os.path.isfile(fp):
            return
        self.overlay = (fp, False)
        if self.mode == "loop":
            self._gen += 1
        else:
            self._interrupt()
        self._start_engine()

    async def cmd_pause(self, reply):
        if self.mode == "off" or self.paused:
            await reply(_m(TH.err("ما كاين حتى شي أغنية تخدم.")))
            return
        self.paused = True
        self._interrupt()
        self._save_state()
        await reply(_m(TH.ok("توقفت مؤقتاً. [F8FAFC]اكتب [38BDF8]/resume [F8FAFC]باش نكمل. ⏸️")))

    async def cmd_resume(self, reply):
        if not self.paused:
            await reply(_m(TH.err("ما كاين حتى شي أغنية موقوفة.")))
            return
        self.paused = False
        self._save_state()
        self._start_engine()
        await reply(_m(TH.ok("كمّلنا التشغيل. ▶️")))

    async def cmd_volume(self, pct: Optional[int], reply):
        if pct is not None:
            self.volume = max(0, min(100, int(pct)))
            self._save_state()
            if not self.overlay:
                self._interrupt()
        filled = self.volume // 10
        bar = "█" * filled + "░" * (10 - filled)
        await reply(_m(TH.ok(f"الصوت: [34D399]{self.volume}% [94A3B8]({bar})")))

    async def cmd_ambient(self, reply):
        if not os.path.isfile(os.path.join(_HERE, AMBIENT_FILE)):
            await reply(_m(TH.err(f"الملف {AMBIENT_FILE} ما نلقاوهش في السيرفر.")))
            return
        if not self.room_id:
            await reply(_m(TH.err("استدعيني للسكواد الأول.")))
            return
        self.stop_audio()
        self.mode, self._reply = "loop", None
        self._save_state()
        self._start_engine()
        await reply(_m(TH.ok(f"نشغّل صوت {BOT_NAME} بلا توقف. [38BDF8]للإيقاف: /stop 2")))

    async def _remote_search(self, query: str, cfg: Dict) -> List[Dict]:
        import aiohttp
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=35)) as ses:
                async with ses.get(cfg["url"] + "/search", params={"q": query.strip()},
                                   headers={"X-Key": cfg["key"]}) as r:
                    if r.status != 200:
                        _err(f"[YT SERVER] search HTTP {r.status}")
                        if cfg.get("helper"):
                            _mark_helper_bad(cfg["url"])
                        return []
                    data = await r.json()
            if cfg.get("helper"):
                _HELPER_BAD["url"] = ""
                _HELPER_BAD["until"] = 0.0
            raw = data.get("results", []) if isinstance(data, dict) else []
            results = []
            for it in (raw if isinstance(raw, list) else []):
                if not isinstance(it, dict):
                    continue
                vid = str(it.get("id") or "").strip()
                if len(vid) != 11:      # نحيّدو القنوات/القوائم (IDs طويلة بحال UC...)
                    continue
                dur = it.get("duration")
                if not isinstance(dur, (int, float)):
                    dur = None
                results.append({
                    "id": vid,
                    "title": str(it.get("title") or "أغنية"),
                    "url": str(it.get("url") or f"https://www.youtube.com/watch?v={vid}"),
                    "duration": int(dur) if dur is not None else None,
                    "live": bool(it.get("live")),
                })
            return results
        except Exception as e:
            _err(f"[YT SERVER] search failed: {e}")
            if cfg.get("helper"):
                _mark_helper_bad(cfg["url"])
            return []

    async def _remote_fetch_variant(self, cfg: Dict, url: str, vt: str,
                                    expected_duration=None, on_progress=None,
                                    timeout_total: Optional[float] = None,
                                    allow_search: bool = True) -> Optional[str]:
        """تحميل نسخة وحدة من السيرفر البديل + التحقق من مدتها (رفض الـpreview/الأغنية الغالطة)."""
        import aiohttp
        timeout = aiohttp.ClientTimeout(total=timeout_total or (DOWNLOAD_TIMEOUT_SECONDS + 120))
        label = "helper" if cfg.get("helper") else "remote"
        tmp_dir = tempfile.mkdtemp(prefix="MASJON_music_")
        got = 0
        try:
            params = {"url": url, "title": vt, "fallback": "1" if allow_search else "0"}
            if expected_duration:
                try:
                    params["dur"] = str(int(float(expected_duration)))
                except Exception:
                    pass
            async with aiohttp.ClientSession(timeout=timeout) as ses:
                async with ses.get(cfg["url"] + "/audio", params=params,
                                   headers={"X-Key": cfg["key"]}) as r:
                    if r.status != 200:
                        body = (await r.text())[:150].replace("\n", " ")
                        _log(f"[YT SERVER] audio try failed ({label}): HTTP {r.status} title={vt!r} | {body}"[:220])
                        shutil.rmtree(tmp_dir, ignore_errors=True)
                        return None
                    ext = re.sub(r"[^a-z0-9]", "", (r.headers.get("X-Ext") or "m4a").lower()) or "m4a"
                    total = int(r.headers.get("Content-Length") or 0)
                    path = os.path.join(tmp_dir, f"track.{ext}")
                    meta = {}
                    try:
                        if r.headers.get("X-Video-Id"):
                            meta["id"] = str(r.headers.get("X-Video-Id")).strip()
                        if r.headers.get("X-Duration"):
                            meta["duration"] = int(float(r.headers.get("X-Duration")))
                        for hk, mk in (("X-Title-B64", "title"), ("X-Url-B64", "url")):
                            raw_h = r.headers.get(hk) or ""
                            if raw_h:
                                pad = "=" * (-len(raw_h) % 4)
                                meta[mk] = base64.urlsafe_b64decode(raw_h + pad).decode("utf-8", "replace")
                    except Exception:
                        meta = {}
                    last_pct = -1
                    with open(path, "wb") as f:
                        async for chunk in r.content.iter_chunked(65536):
                            f.write(chunk)
                            got += len(chunk)
                            if total and on_progress:
                                step = (int(got * 100 / total) // 10) * 10
                                if last_pct < step <= 100:
                                    last_pct = step
                                    await on_progress(step)
            if got == 0:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                return None
            dur = await _probe_audio_duration(path)
            if not _duration_ok(dur, expected_duration):
                _log(f"[YT SERVER] rejected wrong audio title={vt!r} dur={dur} expected={expected_duration}")
                shutil.rmtree(tmp_dir, ignore_errors=True)
                return None
            self._last_download_duration = dur
            if meta.get("id") and meta.get("title"):
                if not meta.get("duration") and dur:
                    meta["duration"] = int(dur)
                self._last_download_meta = meta
                _log(f"[YT SERVER] audio meta ({label}) id={meta['id']!r} title={str(meta['title'])[:60]!r} dur={meta.get('duration')}")
            _log(f"[YT SERVER] audio OK ({label}) title={vt!r} size={got} dur={dur}")
            return path
        except asyncio.CancelledError:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise
        except Exception as e:
            _err(f"[YT SERVER] download failed ({label}) title={vt!r}: {e}")
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return None

    async def _remote_download_server(self, cfg: Dict, url: str, title: str, on_progress=None,
                                      extra_titles=None, expected_duration=None,
                                      allow_search: bool = True) -> Optional[str]:
        variants = _remote_title_variants(title, extra_titles) or [""]
        is_helper = bool(cfg.get("helper"))
        if is_helper:
            # الهيلبر (PC المالك) كي ياخذ رابط يوتيوب حقيقي يستعملوه مباشرة؛ variant واحد يكفي
            variants = variants[:1]
        last_info = ""
        for vt in variants:
            path = await self._remote_fetch_variant(
                cfg, url, vt, expected_duration, on_progress,
                timeout_total=(150 if is_helper else None),
                allow_search=allow_search)
            if path:
                return path
            last_info = f"title={vt!r}"
        if last_info:
            _err(f"[YT SERVER] all audio attempts failed ({'helper' if is_helper else 'remote'}) | {last_info[:150]}")
        return None

    async def _remote_download(self, cfg: Dict, url: str, title: str, on_progress=None,
                               extra_titles=None, expected_duration=None,
                               allow_search: bool = True) -> Optional[str]:
        self._last_download_duration = None
        self._last_download_meta = None
        servers: List[Dict] = []
        helper = _helper_cfg()
        if helper:
            servers.append(helper)
        if cfg and not any(s.get("url") == cfg.get("url") for s in servers):
            servers.append(cfg)
        if not servers:
            return None
        for srv in servers:
            path = await self._remote_download_server(srv, url, title, on_progress,
                                                      extra_titles=extra_titles,
                                                      expected_duration=expected_duration,
                                                      allow_search=allow_search)
            if path:
                return path
        return None

    async def _local_search_youtube(self, query: str) -> List[Dict]:
        is_url = bool(re.match(r"^https?://", query.strip(), re.I))
        target = query.strip() if is_url else f"ytsearch8:{query}"
        base_args = _ytdlp_cmd()
        common = ["--flat-playlist", "--no-playlist", "--no-warnings", "--socket-timeout", "15", "--retries", "2"]
        last_err = ""
        for extra in _yt_attempts():
            proc = None
            args = base_args + extra + [target, "--dump-json"] + common
            try:
                proc = await asyncio.create_subprocess_exec(
                    *args,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    env=_ytdlp_env(),
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate(), 30)
            except asyncio.TimeoutError:
                if proc is not None and proc.returncode is None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                last_err = "انتهت مهلة البحث في يوتيوب"
                continue
            except Exception as e:
                last_err = str(e)
                continue
            results = []
            for line in stdout.decode("utf-8", errors="ignore").strip().splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except Exception:
                    continue
                vid = data.get("id")
                if not vid or len(str(vid)) != 11:
                    continue
                # نتائج flat search فيها قنوات/قوائم (YoutubeTab) ما تصلحش كأغاني
                ie = data.get("ie_key")
                if ie and ie != "Youtube":
                    continue
                dur = data.get("duration")
                results.append({
                    "id": vid,
                    "title": data.get("title", "أغنية"),
                    "url": query.strip() if is_url else f"https://www.youtube.com/watch?v={vid}",
                    "duration": dur if isinstance(dur, (int, float)) else None,
                    "live": bool(data.get("is_live")) or data.get("live_status") == "is_live",
                })
            if results:
                return results
            err_txt = stderr.decode("utf-8", errors="ignore").strip()
            last_err = err_txt[:200] or last_err
            if not _is_bot_block(err_txt):
                break
        if last_err:
            _err(f"[YT SEARCH] ما لقيناش نتائج. {last_err[:150]}")
        return []

    async def search_youtube(self, query: str) -> List[Dict]:
        query = (query or "").strip()
        if not query:
            return []
        # سيرفر المالك (PC) أولاً = نفس نتائج البحث تاع البوت القديم، ثم السيرفر البديل
        helper = _helper_cfg()
        if helper:
            results = await self._remote_search(query, helper)
            if results:
                _log(f"[YT SERVER] search OK helper ({len(results)} results) q={query[:40]!r}")
                return results
            _log("سيرفر الهيلبر ما لقاش نتائج - نجرب السيرفر البديل")
        cfg = _remote_cfg()
        if cfg:
            results = await self._remote_search(query, cfg)
            if results:
                _log(f"[YT SERVER] search OK ({len(results)} results) q={query[:40]!r}")
                return results
            _log("السيرفر البديل ما لقاش نتائج - نجرب البحث المحلي")
        return await self._local_search_youtube(query)

    async def _download_once(self, target: str, extra: List[str], on_progress=None):
        tmp_dir = tempfile.mkdtemp(prefix="MASJON_music_")
        out_tmpl = os.path.join(tmp_dir, "track.%(ext)s")
        last_pct = -1
        tail: List[str] = []
        try:
            proc = await asyncio.create_subprocess_exec(
                *_ytdlp_cmd(), *extra, "-f", "bestaudio/best", "-o", out_tmpl, "--no-playlist",
                "--newline", "--progress", "--no-warnings",
                "--socket-timeout", "15", "--retries", "2", "--extractor-retries", "2", target,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                env=_ytdlp_env(),
            )
            self._dl_proc = proc

            async def _read():
                nonlocal last_pct
                buffer = b""
                while True:
                    chunk = await proc.stdout.read(256)
                    if not chunk:
                        break
                    buffer += chunk
                    while b"\n" in buffer or b"\r" in buffer:
                        if b"\n" in buffer:
                            line, buffer = buffer.split(b"\n", 1)
                        else:
                            line, buffer = buffer.split(b"\r", 1)
                        text = line.decode("utf-8", errors="ignore").strip()
                        if text and not text.startswith("[download]"):
                            tail.append(text)
                            del tail[:-4]
                        mm = re.search(r"(\d+(?:\.\d+)?)%", text)
                        if mm and on_progress:
                            step = (int(float(mm.group(1))) // 10) * 10
                            if last_pct < step <= 100:
                                last_pct = step
                                await on_progress(step)

            await asyncio.wait_for(_read(), DOWNLOAD_TIMEOUT_SECONDS)
            await proc.wait()
            files = [f for f in glob.glob(os.path.join(tmp_dir, "track.*"))
                     if not f.endswith((".part", ".ytdl"))]
            if proc.returncode != 0 or not files:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                return None, " / ".join(tail)[-400:]
            return files[0], ""
        except Exception as e:
            try:
                if self._dl_proc is not None and self._dl_proc.returncode is None:
                    self._dl_proc.kill()
            except Exception:
                pass
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return None, str(e)
        finally:
            self._dl_proc = None

    async def download_audio(self, url: str, on_progress=None, title: str = "",
                             use_remote: bool = True, extra_titles=None,
                             allow_local: bool = True, expected_duration=None) -> Optional[str]:
        token = self._play_token
        last_err = ""
        blocked = False
        remote_tried = False
        # 0) سيرفر المالك (helper) ثم السيرفر البديل (MASJON_YT_API_URL/KEY): Render محجوب من يوتيوب
        cfg = (_helper_cfg() or _remote_cfg()) if use_remote else None
        if cfg and token == self._play_token:
            remote_tried = True
            _log(f"[YT SERVER] downloading via remote server: {title or url}"[:160])
            path = await self._remote_download(cfg, url, title, on_progress,
                                               extra_titles=extra_titles,
                                               expected_duration=expected_duration)
            if path:
                try:
                    _log(f"[YT SERVER] download OK size={os.path.getsize(path)}")
                except Exception:
                    pass
                return path
            if not allow_local:
                return None
            _log("السيرفر البديل فشل في التحميل - نجرب التحميل المحلي")
        # 1) الطريق السريع: رابط يوتيوب مباشر قابل للبث ثم تحميل مجزّأ Range
        yt_target = ""
        m_yt = re.match(r"^https?://", url or "") and ("youtube.com" in url or "youtu.be" in url)
        if m_yt:
            yt_target = url
        elif title:
            res = await self._local_search_youtube(title)
            res = _select_best_results(title, res)
            cand = next((r for r in res if not r.get("live")
                         and (r.get("duration") is None or r["duration"] <= MAX_TRACK_SECONDS)), None)
            if cand:
                yt_target = f"https://www.youtube.com/watch?v={cand['id']}"
        if yt_target and token == self._play_token:
            fast = await self._resolve_youtube_direct(yt_target, tries=3, budget=13.0)
            if token != self._play_token:
                return None
            if fast:
                path = await self._chunk_download(fast["direct"], fast.get("headers") or {}, on_progress)
                if path:
                    return path
                last_err = "فشل التحميل المجزّأ من يوتيوب"
                if token != self._play_token:
                    return None
        attempts = _yt_attempts()
        primary, rest = attempts[:2], attempts[2:]
        sc_tried = False

        async def _try_soundcloud():
            nonlocal last_err, sc_tried
            if sc_tried or not title or token != self._play_token:
                return None
            sc_tried = True
            _log("فشل التحميل من يوتيوب - نجرب البحث في ساوندكلاود")
            path, err = await self._download_once(f"scsearch1:{title}", [], on_progress)
            if not path:
                last_err = err or last_err
            return path

        # 1) يوتيوب عبر yt-dlp (احتياطي)
        for extra in primary:
            if token != self._play_token:
                return None
            path, err = await self._download_once(url, extra, on_progress)
            if path:
                return path
            last_err = err or last_err
            if token != self._play_token:
                return None
            if _is_bot_block(err):
                blocked = True
                break
        # 2) ساوندكلاود كبديل سريع قبل ما نكملو باقي عملاء يوتيوب
        path = await _try_soundcloud()
        if path:
            return path
        # 3) باقي عملاء يوتيوب إذا ماكانش حظر
        if not blocked and token == self._play_token:
            for extra in rest:
                if token != self._play_token:
                    return None
                path, err = await self._download_once(url, extra, on_progress)
                if path:
                    return path
                last_err = err or last_err
                if token != self._play_token:
                    return None
                if _is_bot_block(err):
                    blocked = True
                    break
        if blocked and not _cookies_file():
            _err("[YT DOWNLOAD] يوتيوب يحظر هذا الاتصال. الحل: صدّر كوكيز يوتيوب (Netscape) "
                 "إلى ملف MASJON_cookies.txt بجانب main.py ثم نفّذ: pip install -U yt-dlp")
        cfg = ((_helper_cfg() or _remote_cfg())) if (use_remote and not remote_tried) else None
        if cfg and token == self._play_token:
            _log("فشل التحميل المحلي - نجرب السيرفر البديل")
            path = await self._remote_download(cfg, url, title, on_progress, extra_titles=extra_titles,
                                               expected_duration=expected_duration)
            if path:
                return path
        _err(f"[YT DOWNLOAD] فشلت كل محاولات التحميل | {last_err}")
        return None

    async def _resolve_direct_soundcloud(self, query: str) -> Optional[Dict]:
        """بحث + استخراج رابط بث مباشر من ساوندكلاود (بديل كي يوتيوب يحظر: Sign in to confirm)."""
        q = (query or "").strip()
        if not q:
            return None
        is_url = bool(re.match(r"^https?://", q, re.I))
        if is_url and "soundcloud.com" not in q.lower():
            return None
        target = q if is_url else f"scsearch1:{q}"
        args = _ytdlp_cmd() + [
            target,
            "-f", "bestaudio/best",
            "-g", "--no-playlist", "--no-warnings",
            "--socket-timeout", "10", "--retries", "1",
            "--print", "%(id)s\t%(title)s\t%(duration)s\t%(webpage_url)s",
            "--print", "%(http_headers)j",
        ]
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                env=_ytdlp_env())
            stdout, stderr = await asyncio.wait_for(proc.communicate(), 22)
        except asyncio.TimeoutError:
            if proc is not None and proc.returncode is None:
                try:
                    proc.kill()
                except Exception:
                    pass
            _err("[SC FAST] انتهت مهلة البحث السريع في ساوندكلاود")
            return None
        except Exception as e:
            _err(f"[SC FAST] {e}")
            return None
        lines = [l.strip() for l in stdout.decode("utf-8", errors="ignore").splitlines() if l.strip()]
        direct = next((l for l in lines if l.startswith("http")), None)
        if not direct:
            _err(f"[SC FAST] {stderr.decode('utf-8', errors='ignore')[:150]}")
            return None
        meta = next((l for l in lines if "\t" in l), None)
        headers = {}
        hdr_line = next((l for l in lines if l.startswith("{")), None)
        if hdr_line:
            try:
                hd = json.loads(hdr_line)
                if isinstance(hd, dict):
                    headers = {str(k): str(v) for k, v in hd.items() if v}
            except Exception:
                headers = {}
        if not headers.get("User-Agent"):
            headers["User-Agent"] = "Mozilla/5.0"
        vid, title, dur, web_url = None, "أغنية", None, None
        if meta:
            parts = meta.split("\t")
            vid = parts[0].strip() if parts and parts[0].strip() else None
            if len(parts) > 1 and parts[1].strip():
                title = parts[1].strip()
            if len(parts) > 2:
                try:
                    dur = float(parts[2])
                except Exception:
                    dur = None
            if len(parts) > 3 and parts[3].strip().startswith("http"):
                web_url = parts[3].strip()
        if dur is not None and dur > MAX_TRACK_SECONDS:
            return None
        if not vid:
            return None
        return {
            "id": f"sc{vid}",
            "title": title,
            "duration": int(dur) if dur is not None else None,
            "url": web_url or target,
            "direct": direct,
            "headers": headers,
            "source": "soundcloud",
        }

    async def _probe_stream(self, url: str, headers: Dict[str, str]) -> bool:
        """يتأكد أن رابط googlevideo يقبل طلب مفتوح (بلا Range). بعض الروابط ترد 403
        على الطلب المفتوح بينما تسمح بجزء صغير فقط — هذيك ما تصلحش للبث المباشر مع ffmpeg."""
        import aiohttp
        try:
            h = {str(k): str(v) for k, v in (headers or {}).items() if v}
            timeout = aiohttp.ClientTimeout(total=6)
            async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as ses:
                async with ses.get(url, headers=h) as r:
                    ok = r.status in (200, 206)
                    r.close()
                    return ok
        except Exception:
            return False

    async def _chunk_download(self, url: str, headers: Dict[str, str], on_progress=None) -> Optional[str]:
        """تحميل رابط صوت مباشر (googlevideo) إلى ملف مؤقت بطلبات Range 1MB."""
        import aiohttp
        tmp_dir = tempfile.mkdtemp(prefix="MASJON_music_")
        dest = os.path.join(tmp_dir, "track.m4a")
        hdrs = {str(k): str(v) for k, v in (headers or {}).items() if v}
        if not hdrs.get("User-Agent"):
            hdrs["User-Agent"] = "Mozilla/5.0"
        chunk = 1024 * 1024
        total = None
        pos = 0
        ok = False
        try:
            timeout = aiohttp.ClientTimeout(total=DOWNLOAD_TIMEOUT_SECONDS, sock_read=15)
            async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as ses:
                with open(dest, "wb") as f:
                    while True:
                        h = dict(hdrs)
                        h["Range"] = f"bytes={pos}-{pos + chunk - 1}"
                        async with ses.get(url, headers=h) as r:
                            if r.status not in (200, 206):
                                _err(f"[CHUNK] HTTP {r.status} at {pos}")
                                raise RuntimeError(f"HTTP {r.status}")
                            full_body = (r.status == 200)
                            cr = r.headers.get("Content-Range") or ""
                            if "/" in cr:
                                try:
                                    total = int(cr.rsplit("/", 1)[1])
                                except Exception:
                                    pass
                            elif full_body and r.headers.get("Content-Length"):
                                try:
                                    total = int(r.headers["Content-Length"])
                                except Exception:
                                    pass
                            while True:
                                data = await r.content.read(64 * 1024)
                                if not data:
                                    break
                                f.write(data)
                                pos += len(data)
                        if on_progress and total:
                            try:
                                await on_progress(min(100, int(pos * 100 / total)))
                            except Exception:
                                pass
                        if full_body and pos > 0:
                            ok = True
                            break
                        if total is None or pos == 0 or pos >= total:
                            ok = bool(pos > 0 and total is not None and pos >= total)
                            break
        except asyncio.CancelledError:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise
        except Exception as e:
            _err(f"[CHUNK] {e}")
        if not ok:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return None
        return dest

    async def _oembed_title(self, video_id: str) -> Optional[str]:
        import aiohttp
        try:
            timeout = aiohttp.ClientTimeout(total=5)
            async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as ses:
                async with ses.get("https://www.youtube.com/oembed",
                                   params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"}) as r:
                    if r.status == 200:
                        data = await r.json(content_type=None)
                        t = str(data.get("title") or "").strip()
                        return t or None
        except Exception:
            pass
        return None

    async def _resolve_youtube_direct(self, target: str, tries: int = 4, budget: float = 16.0) -> Optional[Dict]:
        """استخراج رابط صوت مباشر من يوتيوب (yt-dlp -g) مع التحقق أن الرابط يقبل البث فعلاً.
        الروابط تطلع أحياناً 403 على الطلب المفتوح، فكل نداء جديد يعطي رابط جديد ونعاودو داخل مهلة محددة."""
        base = _ytdlp_cmd()
        all_attempts = _yt_attempts()
        last_err = ""
        is_url = bool(re.match(r"^https?://", target, re.I))
        mvid = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{6,})", target) if is_url else None
        if mvid:
            self._last_yt_id = mvid.group(1)
        self._last_yt_title = None
        deadline = time.monotonic() + max(6.0, budget)
        definitive = False
        for ai, attempt in enumerate(all_attempts[:3]):
            if definitive:
                break
            n = max(1, tries) if ai == 0 else 1
            for k in range(n):
                remain = deadline - time.monotonic()
                if remain < 3.0:
                    break
                proc = None
                args = base + attempt + [
                    target,
                    "-f", "bestaudio[ext=m4a]/bestaudio/best",
                    "-g", "--no-playlist", "--no-warnings",
                    "--socket-timeout", "10", "--retries", "1",
                    "--print", "%(id)s\t%(title)s\t%(duration)s",
                    "--print", "%(http_headers)j",
                ]
                try:
                    proc = await asyncio.create_subprocess_exec(
                        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                        env=_ytdlp_env())
                    stdout, stderr = await asyncio.wait_for(proc.communicate(), min(12.0, remain))
                except asyncio.TimeoutError:
                    if proc is not None and proc.returncode is None:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                    last_err = "انتهت مهلة البحث السريع في يوتيوب"
                    break
                except Exception as e:
                    last_err = str(e)
                    break
                lines = [l.strip() for l in stdout.decode("utf-8", errors="ignore").splitlines() if l.strip()]
                direct = next((l for l in lines if l.startswith("http")), None)
                if not direct:
                    err_txt = stderr.decode("utf-8", errors="ignore")
                    last_err = err_txt[:150]
                    mid = re.search(r"\[youtube\]\s+([A-Za-z0-9_-]{6,})", err_txt)
                    if mid:
                        self._last_yt_id = mid.group(1)
                    low = err_txt.lower()
                    if "video is unavailable" in low or "private video" in low or "video has been removed" in low:
                        definitive = True
                    break
                meta = next((l for l in lines if "\t" in l), None)
                headers = {}
                hdr_line = next((l for l in lines if l.startswith("{")), None)
                if hdr_line:
                    try:
                        hd = json.loads(hdr_line)
                        if isinstance(hd, dict):
                            headers = {str(kk): str(vv) for kk, vv in hd.items() if vv}
                    except Exception:
                        headers = {}
                vid, title, dur = None, "أغنية", None
                if meta:
                    parts = meta.split("\t")
                    vid = parts[0].strip() if parts else None
                    if len(parts) > 1 and parts[1].strip():
                        title = parts[1].strip()
                    if len(parts) > 2:
                        try:
                            dur = float(parts[2])
                        except Exception:
                            dur = None
                if dur is not None and dur > MAX_TRACK_SECONDS:
                    return None
                if not vid:
                    vid = self._last_yt_id or f"q{abs(hash(target))}"
                self._last_yt_id = vid
                if title and title != "أغنية":
                    self._last_yt_title = title
                if not await self._probe_stream(direct, headers):
                    last_err = "رابط يوتيوب رفض الطلب المفتوح (403)"
                    _log(f"[YT FAST] stream probe failed (try {k + 1}/{n}) - re-resolving")
                    continue
                return {
                    "id": vid,
                    "title": title,
                    "duration": int(dur) if dur is not None else None,
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "direct": direct,
                    "headers": headers,
                    "source": "youtube",
                }
        if last_err:
            _err(f"[YT FAST] {last_err[:150]}")
        return None

    async def _resolve_direct(self, query: str, attempt_offset: int = 0) -> Optional[Dict]:
        """بحث سريع (flat) ~3s نجيب بيه id+title، ثم استخراج رابط صوت مباشر قابل للبث (مع تحقق)، ثم ساوندكلاود."""
        q = (query or "").strip()
        if not q:
            return None
        is_url = bool(re.match(r"^https?://", q, re.I))
        is_sc_url = is_url and "soundcloud.com" in q.lower()
        hint_title = None
        candidates: List[Dict] = []
        if not is_sc_url:
            if is_url:
                m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})", q)
                if m:
                    candidates.append({"id": m.group(1), "title": None, "duration": None})
            else:
                results = await self._local_search_youtube(q)
                results = _select_best_results(q, results)
                for r in results:
                    if r.get("live"):
                        continue
                    if r.get("duration") is not None and r["duration"] > MAX_TRACK_SECONDS:
                        continue
                    candidates.append(r)
                    if len(candidates) >= 3:
                        break
            yt_deadline = time.monotonic() + 20.0
            for ci, cand in enumerate(candidates):
                remain = yt_deadline - time.monotonic()
                if remain < 5.0:
                    break
                yt = await self._resolve_youtube_direct(
                    f"https://www.youtube.com/watch?v={cand['id']}",
                    tries=4 if ci == 0 else 2, budget=remain)
                if yt:
                    if cand.get("title"):
                        yt["title"] = cand["title"]
                        if cand.get("duration") is not None:
                            yt["duration"] = int(cand["duration"])
                    return yt
                if ci == 0:
                    # حتى لو فشل استخراج الفيديو الأول، عنوانو يفيدنا نلقاو نفس الأغنية في ساوندكلاود
                    hint_title = cand.get("title") or self._last_yt_title
                    if not hint_title:
                        hint_title = await self._oembed_title(cand["id"])
        # يوتيوب ما قدرش (حظر/كوكيز/DRM/روابط 403) → ساوندكلاود مباشرة (نفس الطريق السريع)
        sc_queries: List[str] = []
        if hint_title and not is_url:
            sc_queries.append(hint_title)
        sc_queries.append(q)
        for sq in sc_queries:
            t_sc = time.monotonic()
            sc = await self._resolve_direct_soundcloud(sq)
            if sc:
                _log(f"fast resolve OK (soundcloud) in {time.monotonic() - t_sc:.1f}s: {sc['id']} q={sq[:40]!r}")
                return sc
        return None

    async def _reresolve_fast(self) -> bool:
        q = self.seed_title or (self.current or {}).get("title") or ""
        if not q:
            return False
        try:
            fast = await self._resolve_direct(q, attempt_offset=self._fast_retry)
        except Exception as e:
            _err(f"re-resolve failed: {e}")
            return False
        if not fast:
            return False
        _log(f"re-resolved fast stream: {fast['id']}")
        if (self.current or {}).get("id") != fast["id"]:
            self.current = {"id": fast["id"], "title": fast["title"], "url": fast["url"],
                            "duration": fast["duration"], "live": False}
            self.history = (self.history + [fast["id"]])[-60:]
        self.stream_url = fast["direct"]
        self.stream_headers = fast.get("headers") or {}
        self._save_state()
        return True

    async def cmd_play(self, query: str, reply):
        if not _ffmpeg_exe():
            await reply(_m(TH.err("ffmpeg ناقص! [F8FAFC]ثبّتو بهاد الأمر: [38BDF8]pip install imageio-ffmpeg")))
            return
        if not self.room_id:
            await reply(_m(TH.err("استدعيني للسكواد الأول، ومن بعد استعمل [FFD166]/play")))
            return

        self.stop_audio()
        token = self._play_token
        await reply(_m(TH.info(f"نبحث في يوتيوب على: [F8FAFC]«{_clean_track_title(query, 30)}»...")))
        # ── الطريق السريع: بحث + استخراج رابط الصوت المباشر بنداء واحد ثم بث فوري بلا تحميل ──
        # مع السيرفر البديل (Render): نتخطاو يوتيوب المحلي المحجوب ونمشيو مباشرة للبحث/التحميل عبر السيرفر
        fast = None
        if not (_remote_cfg() or _helper_cfg()):
            t_fast = time.monotonic()
            fast = await self._resolve_direct(query)
            if token != self._play_token:
                return
        if fast:
            _log(f"fast resolve OK in {time.monotonic() - t_fast:.1f}s: {fast['id']}")
            first = {"id": fast["id"], "title": fast["title"], "url": fast["url"],
                     "duration": fast["duration"], "live": False}
            self.seed_title, self._reply = query, reply
            self.current, self.pos, self.history = first, 0.0, [first["id"]]
            self.mode = "radio"
            self.track_path = None
            self.stream_url = fast["direct"]
            self.stream_headers = fast.get("headers") or {}
            self._fast_retry = 0
            self._save_state()
            await reply(_m(TH.ok(f"نشغّل دوك: [38BDF8]{_clean_track_title(first['title'], 22)} ⏱ {int(first.get('duration') or 0)//60}:{int(first.get('duration') or 0)%60:02d}")))
            self._start_engine()
            return
        # ── الطريق الاحتياطي: بحث عادي ثم تحميل الملف ──
        cfg = _helper_cfg() or _remote_cfg()
        is_url_q = bool(re.match(r"^https?://", query.strip(), re.I))

        def _playable(items):
            return [r for r in items if not r.get("live")
                    and len(str(r.get("id") or "")) == 11
                    and (r.get("duration") is None or r["duration"] <= MAX_TRACK_SECONDS)]

        def _apply_meta(base: Dict, meta) -> Dict:
            if not meta or not meta.get("id"):
                return base
            cid = str(meta["id"]).strip()
            url = str(meta.get("url") or "").strip()
            if not url:
                url = f"https://www.youtube.com/watch?v={cid}" if len(cid) == 11 else base.get("url", "")
            dur = meta.get("duration") or base.get("duration")
            try:
                dur = int(dur) if dur else None
            except Exception:
                dur = base.get("duration")
            return {"id": cid, "title": str(meta.get("title") or base.get("title") or "أغنية"),
                    "url": url, "duration": dur, "live": False}

        raw_results = await self.search_youtube(query)
        valid = _playable(raw_results)
        # نختارو غير النتائج اللي فيها اسم الأغنية/الفنان اللي طلبو المستخدم (ماشي أول نتيجة على العميان)
        matched = valid if is_url_q else _select_best_results(query, valid)
        if not matched and not is_url_q:
            for alt_q in _song_query_alt(query):
                if token != self._play_token:
                    return
                _log(f"[YT SERVER] weak results; retry search q={alt_q[:50]!r}")
                more = _playable(await self.search_youtube(alt_q))
                matched = _select_best_results(alt_q, more) or _select_best_results(query, more)
                if matched:
                    break
        if token != self._play_token:
            return
        self.seed_title, self._reply = query, reply
        first = None
        path = None
        if cfg:
            # matched: نتائج مؤكدة فيها كلمات الطلب. نجربوهم واحد واحد، والهيلبر كي يفشل رابط
            # يعاود يقلب على نفس العنوان في يوتيوب ويجيب أفضل نتيجة قابلة للتحميل.
            for cand in matched[:5]:
                if token != self._play_token:
                    return
                _log(f"[YT SERVER] try matched id={cand.get('id')} title={str(cand.get('title'))[:70]!r}")
                p = await self._remote_download(cfg, cand["url"], query,
                                                expected_duration=cand.get("duration"),
                                                allow_search=False)
                if p:
                    cand = _apply_meta(cand, getattr(self, "_last_download_meta", None))
                    first, path = cand, p
                    break
                _log(f"[YT SERVER] candidate failed id={cand.get('id')} q={query[:30]!r}")
            if not path and not matched and not is_url_q:
                # ما نستعملوش أول نتيجة غير مطابقة! نطلبو من الهيلبر يبحث بالعنوان مباشرة
                # وهو يتحقق من تطابق العنوان قبل ما يرجع أي ملف.
                fallback_url = "https://www.youtube.com/watch?v=AAAAAAAAAAA"
                _log(f"[YT SERVER] no matching title; direct title search q={query[:60]!r}")
                p = await self._remote_download(cfg, fallback_url, query, expected_duration=None)
                if p:
                    meta = getattr(self, "_last_download_meta", None)
                    dur = getattr(self, "_last_download_duration", None)
                    base = {"id": "q" + hashlib.md5(query.encode("utf-8")).hexdigest()[:10],
                            "title": query.strip(), "url": fallback_url,
                            "duration": int(dur) if dur else None, "live": False}
                    first = _apply_meta(base, meta)
                    path = p
            if token != self._play_token:
                if path:
                    _remove_path(path)
                return
            if not path:
                self.mode = "off"
                self.current = None
                self._save_state()
                if not matched and not is_url_q:
                    await reply(_m(TH.err(
                        f"ما لقيناش «{_clean_track_title(query, 30)}» بالضبط. جرّب تكتب اسم الأغنية + اسم الفنان.")))
                else:
                    await reply(_m(TH.err("ما قدرناش نحمّلوا الأغنية دابا. جرّب مرة أخرى أو أغنية أخرى.")))
                return
        if not path:
            if first is None:
                pool = matched or valid
                if not pool:
                    self.mode = "off"
                    self.current = None
                    self._save_state()
                    await reply(_m(TH.err("ما لقيناش نتيجة قابلة للتشغيل. جرّب اسم أغنية آخر.")))
                    return
                first = pool[0]
            path = await self.download_audio(first["url"], title=first["title"],
                                             use_remote=False, extra_titles=[query],
                                             expected_duration=first.get("duration"))
        if token != self._play_token:
            if path:
                _remove_path(path)
            return
        if not path:
            self.mode = "off"
            self.current = None
            self._save_state()
            await reply(_m(TH.err("ما قدرناش نحمّلوا الأغنية من يوتيوب. جرّب مرة أخرى أو اسم أغنية آخر.")))
            return
        actual_dur = getattr(self, "_last_download_duration", None)
        if actual_dur:
            first["duration"] = int(actual_dur)
        self.current, self.pos, self.history = first, 0.0, [first["id"]]
        self.mode = "radio"
        self.track_path = path
        self._save_state()
        d_s = int(first.get("duration") or 0)
        extra_dur = f" ⏱ {d_s // 60}:{d_s % 60:02d}" if d_s > 0 else ""
        await reply(_m(TH.ok(f"نشغّل دوك: [38BDF8]{_clean_track_title(first['title'], 22)}{extra_dur}")))
        self._start_engine()

    async def cmd_say(self, text: str, reply):
        if not self.room_id:
            await reply(_m(TH.err("استدعيني للسكواد الأول، ومن بعد استعمل [FFD166]/say")))
            return
        mp3 = await generate_tts_audio(text)
        if not mp3:
            await reply(_m(TH.err("فشل توليد الصوت!")))
            return
        self.overlay = (mp3, True)
        self._interrupt()
        self._start_engine()

    def status_text(self) -> str:
        if self.mode == "off":
            return "متوقف" if self.room_id else "ماشي في السكواد"
        if self.paused:
            return "موقوف مؤقتاً"
        if self.mode == "loop":
            return "صوت MASJON (تكرار)"
        return f"نشغّل: {_clean_track_title((self.current or {}).get('title') or 'الأغنية الجاية', 22)}"


def _remove_path(path: str):
    try:
        if path and os.path.exists(path):
            os.remove(path)
        parent = os.path.dirname(path)
        if os.path.basename(parent).startswith("MASJON_music_"):
            shutil.rmtree(parent, ignore_errors=True)
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════
# Public API used by MASJON_bot.py
# ═══════════════════════════════════════════════════════════════
_CMD_RE = re.compile(r"^/(play|say|speak)(\s|$)", re.I)
_VOL_RE = re.compile(r"^(?:/vol(?:ume)?\s+|[+\-]\s*)(\d{1,3})\s*%?$", re.I)

# جلسة افتراضية (قبل الانضمام لأي سكواد / تحفظ الإعدادات)
player = MusicPlayer()

# ── دعم عدة سكوادات في نفس الوقت ──
# كل غرفة صوتية (room_id) عندها MusicPlayer خاص بيها (صوت + أغنية + محرك).
# كي البوت يتبدل من سكواد لسكواد، الجلسة القديمة تبقى تخدم وتكمّل الأغنية في
# السكواد القديم، والجلسة الجديدة تشد غرفة السكواد الجديد.
_sessions: Dict[str, MusicPlayer] = {}   # room_id -> MusicPlayer
_squad_rooms: Dict[str, str] = {}        # str(squad_id/chat_id) -> room_id
_room_squad: Dict[str, object] = {}      # room_id -> squad_id
_last_room: Optional[str] = None
_bot_uid_global: Optional[int] = None
_region_global: str = "BD"


def _all_sessions() -> List[MusicPlayer]:
    seen, out = set(), []
    for s in [player, *_sessions.values()]:
        if id(s) not in seen:
            seen.add(id(s))
            out.append(s)
    return out


_voice_uid_lock = None


def _get_voice_uid_lock():
    global _voice_uid_lock
    if _voice_uid_lock is None:
        _voice_uid_lock = asyncio.Lock()
    return _voice_uid_lock


def _alloc_voice_uid(edge: str, bot_uid, me=None) -> str:
    base = str(bot_uid).strip() if bot_uid else ""
    if not base:
        return base
    used = set()
    for s in _all_sessions():
        if s is me:
            continue
        if getattr(s, "voice_edge", None) != edge:
            continue
        vu = getattr(s, "voice_uid", None)
        if vu:
            used.add(str(vu))
    if base not in used:
        return base
    for k in range(1, 32):
        cand = ("0" * k) + base
        if cand not in used:
            return cand
    return base


def _new_session(room, region, bot_uid, persist=False) -> MusicPlayer:
    s = MusicPlayer(persist=persist)
    s.region = str(region or _region_global or "BD").upper()
    s.bot_uid = int(bot_uid) if bot_uid else _bot_uid_global
    s.room_id = room
    return s


def _session_for_room(room, create=True, region=None, bot_uid=None, persist=False):
    s = _sessions.get(room)
    if s is not None:
        return s
    if not create:
        return None
    # أول غرفة: نستعملو الجلسة الأساسية player باش نحافظو على الإعدادات المحفوظة
    if not _sessions and player.room_id is None:
        s = player
        s.region = str(region or s.region or _region_global or "BD").upper()
        if bot_uid:
            s.bot_uid = int(bot_uid)
        s.room_id = room
    else:
        s = _new_session(room, region or _region_global, bot_uid or _bot_uid_global, persist=persist)
    _sessions[room] = s
    return s


def resolve_session(chat_id=None, chat_type=0, sender=None) -> MusicPlayer:
    """نختارو جلسة الموسيقى المناسبة للرسالة: حسب السكواد (chat_id)، ثم الغرفة، poi آخر غرفة."""
    key = str(chat_id) if chat_id is not None else ""
    # 1) حسب squad_id/chat_id المسجل (المفتاح المستخدم عند الانضمام للسكواد)
    if chat_type != 2 and key in _squad_rooms:
        room = _squad_rooms[key]
        s = _sessions.get(room) or _session_for_room(room, create=False)
        if s:
            return s
    # 2) حسب الغرفة مباشرة
    if chat_type != 2 and key in _sessions:
        return _sessions[key]
    # 3) محاولة تطبيع المعرف ومقارنته بغرف الجلسات المسجلة
    if chat_type != 2 and key:
        normalized = _normalize_room(key, _region_global)
        if normalized and normalized in _sessions:
            return _sessions[normalized]
    # 4) آخر غرفة معروفة (آخر fallback)
    if _last_room and _last_room in _sessions:
        return _sessions[_last_room]
    return player


def on_squad_joined(squad_id, chat_code, region, bot_uid):
    global _last_room, _bot_uid_global, _region_global
    try:
        _region_global = str(region or _region_global or "BD").upper()
        if bot_uid:
            _bot_uid_global = int(bot_uid)
        room = _normalize_room(chat_code, _region_global)
        if not room:
            return
        existed = room in _sessions
        sess = _session_for_room(room, create=True, region=_region_global, bot_uid=_bot_uid_global)
        sess.region = _region_global
        if _bot_uid_global:
            sess.bot_uid = _bot_uid_global
        sess.squad_id = squad_id
        sess.room_id = room
        _squad_rooms[str(chat_code)] = room
        if squad_id is not None:
            _squad_rooms[str(squad_id)] = room
        _room_squad[room] = squad_id
        _last_room = room
        _log(f"on_squad_joined: squad={squad_id} chat_code={chat_code} room={room} "
             f"existing={existed} sessions={len(_sessions)} mode={sess.mode}")
        # ترحيب صوتي أول مرة فقط داخل كل غرفة (الجلسات القديمة ما تتأثرش)
        try:
            if (squad_id is not None and sess.room_id != sess._welcomed_squad
                    and os.path.isfile(os.path.join(_HERE, WELCOME_FILE))):
                sess._welcomed_squad = sess.room_id
                sess._spawn(sess.welcome_after_join(squad_id))
        except Exception as e:
            _err(f"welcome schedule: {e}")
        if sess.mode != "off":
            sess._start_engine()
        elif sess.bot_uid:
            # تسخين اتصال الصوت مسبقاً باش أول /play يبدا الصوت فوراً
            sess._spawn(sess._prewarm_voice())
    except Exception as e:
        _err(f"on_squad_joined: {e}")


_music_initialized = False


def on_bot_online(bot_uid, region):
    global _bot_uid_global, _region_global, _last_room, _music_initialized
    _bot_uid_global, _region_global = int(bot_uid), str(region or "BD").upper()
    # كل مرة يسجل البوت الدخول من جديد (بداية عملية جديدة أو إعادة تسجيل بعد انقطاع طويل):
    # اتصالات الصوت القديمة ولّت ميتة، ننظفوها ونعاودو نبنيو الجلسات حسب السكوادات الجديدة.
    for s in _all_sessions():
        try:
            s._gen += 1
            s._spawn(s.stop_voice())
        except Exception:
            pass
    _sessions.clear()
    _squad_rooms.clear()
    _room_squad.clear()
    _last_room = None
    _music_initialized = True
    player.bot_uid, player.region = _bot_uid_global, _region_global
    player.room_id = None
    player.squad_id = None
    player._welcomed_squad = None
    if player.mode != "off":
        player._start_engine()


def on_kicked(chat_code=None, squad_id=None, room=None, stop_music=False):
    """البوت خرج من سكواد (طرد/نقل لسكواد آخر).

    - stop_music=False (الافتراضي): الجلسة تبقى حية والصوت يكمّل في السكواد القديم
      حتى لو البوت انضم/تنقل لسكواد ثاني (كل غرفة عندها MusicPlayer خاص بيها).
    - stop_music=True: خروج مقصود من اللاعب (/exit) => نوقف موسيقى ذلك السكواد فقط.
    """
    try:
        rid = room
        if not rid and chat_code is not None:
            rid = _normalize_room(chat_code, _region_global)
        if not rid and squad_id is not None:
            rid = _squad_rooms.get(str(squad_id))
        if not rid and squad_id is not None:
            for _r, _sq in list(_room_squad.items()):
                if str(_sq) == str(squad_id) and _r in _sessions:
                    rid = _r
                    break
        if not rid:
            rid = _last_room
        if not rid:
            # ما لقيش غرفة معروفة: ما نوقفوش الصوت على الجلسة الأساسية، نتركها تواصل
            player._save_state()
            return
        sess = _sessions.get(rid)
        if sess is None:
            return
        if stop_music:
            # خروج مقصود: نوقف الصوت والموسيقى تاع هذه الغرفة فقط
            try:
                sess.stop_audio()
            except Exception:
                pass
            try:
                sess._gen += 1
                sess._spawn(sess.stop_voice())
            except Exception:
                pass
            _log(f"on_kicked: stopped session room={rid} (explicit leave)")
            return
        # لا نمسحو الجلسة من _sessions ولا من _squad_rooms، وما نلمسوش _gen:
        # الأغنية الحالية تكمّل بلا انقطاع في السكواد القديم.
        sess._save_state()
        _log(f"on_kicked: kept voice session room={rid} (music continues)")
    except Exception as e:
        _err(f"on_kicked: {e}")


async def cached_voice(name: str, text: str) -> Optional[str]:
    path = os.path.join(_HERE, f"MASJON_voice_{name}_{hashlib.md5(text.encode()).hexdigest()[:8]}.mp3")
    if os.path.isfile(path) and os.path.getsize(path) > 500:
        return path
    if edge_tts is None:
        return None
    try:
        await edge_tts.Communicate(text, "ar-SA-ZariyahNeural", rate="-5%").save(path + ".part")
        os.replace(path + ".part", path)
        return path
    except Exception as e:
        _err(f"[TTS] {e}")
        return None


def _speak(p: MusicPlayer, path: str, temp: bool = False):
    if p is None:
        p = player
    # نقل مؤقت: الصوت يتقرا فوق الموسيقى في نفس الجلسة (نفس الغرفة)
    if p.mode != "off" and not p.paused:
        # نوقف مؤقتاً تيار الموسيقى الحالي (يخلي الأغنية واقفة في مكانها) باش الصوت يوصل واضح
        pass
    p.overlay = (path, temp)
    if p.mode == "loop":
        p._gen += 1
    else:
        p._interrupt()
    p._start_engine()


async def say_goodbye(session=None):
    p = session or player
    if not p.room_id:
        return
    own = os.path.join(_HERE, "MASJON_bye.mp3")
    path = own if os.path.isfile(own) else await cached_voice("bye", TEXTS.BYE_TEXT)
    if not path:
        return
    _speak(p, path)
    for _ in range(150):
        await asyncio.sleep(0.1)
        if not p.overlay or p.overlay[0] != path:
            break


_fun_running = False


async def _fun(kind: str, name: str, reply, session=None):
    global _fun_running
    p = session or player
    if _fun_running:
        return
    _fun_running = True
    try:
        if kind == "love":
            lines, colour = TEXTS.LOVE_LINES, "FF69B4"
        else:
            lines, colour = random.sample(TEXTS.GALI_LINES, 5), "FFA500"
        name = name.replace("[", "(").replace("]", ")")[:20]
        lines = [" ".join(x.format(name=name).split()) for x in lines]
        if p.room_id:
            speech = re.sub(r"[^\u0600-\u06FF\w\s,.!?،؛-]", "", " ".join(lines))
            path = await cached_voice(kind, speech)
            if path:
                _speak(p, path)
        icon = "💖" if kind == "love" else "😄"
        for line in lines:
            await reply(_m(f"[{colour}]{icon} [F8FAFC]{line}"))
            await asyncio.sleep(1.5)
    finally:
        _fun_running = False


async def _leave_voice_after_stop(session=None):
    p = session or player
    await asyncio.sleep(1.0)
    if p.mode == "off" and not p.overlay:
        await p.stop_voice()


VOICE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice2")
_PACK_RE = re.compile(r"^/play ?(\d{1,4})$")


def _pack_number(low: str) -> int:
    m = _PACK_RE.match(low)
    return int(m[1]) if m and int(m[1]) >= 3 else 0


async def _play_pack(number: int, reply, session=None):
    p = session or player
    found = None
    if os.path.isdir(VOICE_DIR):
        for f in os.listdir(VOICE_DIR):
            if re.fullmatch(rf"MASJON[ _-]*0*{number}\.mp3", f, re.I):
                found = os.path.join(VOICE_DIR, f)
    if not found:
        await reply(_m(TH.err(f"الملف MASJON{number}.mp3 ما نلقاوهش في مجلد voice2.")))
    elif not p.room_id:
        await reply(_m(TH.err("استدعيني للسكواد الأول.")))
    else:
        _speak(p, found)
        await reply(_m(TH.ok(f"نشغّل الصوت رقم [FFD166]{number} 🔊")))


async def _ai(question: str, reply, session=None):
    p = session or player
    answer = await MASJON_ai.ask(question)
    answer = answer.replace("[", "(").replace("]", ")")
    if p.room_id:
        intro = "MASJON راه يجيب على السؤال تاعك. " if question else ""
        mp3 = await generate_tts_audio(intro + answer)
        if mp3:
            _speak(p, mp3, temp=True)
    chunk, chunks = "", []
    for word in answer.split():
        if chunk and len(chunk) + len(word) > 90:
            chunks.append(chunk)
            chunk = ""
        chunk = f"{chunk} {word}".strip()
    chunks.append(chunk)
    for part in chunks[:5]:
        await reply(_m(f"[B][C][22D3EE]🤖 [FFD166]MASJON AI [94A3B8]│ [F8FAFC]{part}"))
        await asyncio.sleep(1.2)


def is_music_command(message: str) -> bool:
    low = " ".join((message or "").lower().split())
    return (low.split()[:1] in (["/love"], ["/gali"], ["/ai"], ["/say"], ["/speak"]) or bool(_pack_number(low))
            or low in ("/play2", "/stop2", "/stop 2", "/stop", "/music", "/pause", "/resume", "/vol", "/volume")
            or bool(_CMD_RE.match(low)) or bool(_VOL_RE.match(low)))


async def handle_command(message: str, reply, session=None, chat_id=None, chat_type=0, sender=None):
    p = session or resolve_session(chat_id, chat_type, sender)
    cmd = (message or "").strip()
    low = " ".join(cmd.lower().split())

    if low.split()[:1] == ["/ai"]:
        p._spawn(_guard(_ai(" ".join(cmd.split()[1:]), reply, p), reply))
        return

    if _pack_number(low):
        p._spawn(_guard(_play_pack(_pack_number(low), reply, p), reply))
        return

    if low in ("/play 2", "/play2"):
        p._spawn(_guard(p.cmd_ambient(reply), reply))
        return

    if low in ("/stop", "/stop 2", "/stop2"):
        stopped = p.stop_audio()
        p._spawn(_leave_voice_after_stop(p))
        if stopped:
            await reply(_m(TH.ok("وقّفنا الموسيقى. ⏹️")))
        else:
            await reply(_m(TH.err("ما كاين حتى شي حاجة تخدم دوك.")))
        return

    if low.split()[:1] in (["/love"], ["/gali"]):
        name = " ".join(cmd.split()[1:]) or ("حبيبي" if low.startswith("/love") else "خويا")
        p._spawn(_guard(_fun(low.split()[0][1:], name, reply, p), reply))
        return

    if low == "/pause":
        p._spawn(_guard(p.cmd_pause(reply), reply))
        return

    if low == "/resume":
        p._spawn(_guard(p.cmd_resume(reply), reply))
        return

    if low in ("/vol", "/volume"):
        p._spawn(_guard(p.cmd_volume(None, reply), reply))
        return

    mv = _VOL_RE.match(low)
    if mv:
        if low[0] in "+-" and not p.room_id:
            return
        p._spawn(_guard(p.cmd_volume(int(mv.group(1)), reply), reply))
        return

    if low == "/music":
        n_rooms = len(_sessions)
        info_lines = []
        if n_rooms > 1:
            info_lines.append(TH.label_value("السكوادات النشطة", str(n_rooms), TH.CYAN))
        await reply(TH.msg(
            TH.title("MASJON MUSIC", icon="🎵"),
            TH.section("الموسيقى والصوت", icon="🎧"),
            TH.item("/play <اسم الأغنية>", "بحث في يوتيوب وتشغيل فوري"),
            TH.item("/pause", "إيقاف مؤقت للموسيقى"),
            TH.item("/resume", "إكمال تشغيل الموسيقى"),
            TH.item("/stop", "وقف الموسيقى"),
            TH.item("/play 2", "تشغيل صوت MASJON (تكرار)"),
            TH.item("+50 / -50", "رفع أو خفض مستوى الصوت"),
            TH.item("/say <نص>", "البوت يقرأ النص بصوته"),
            TH.item("/ai <سؤال>", "اسأل الذكاء الاصطناعي"),
            TH.footer(n=18),
            TH.label_value("الحالة", p.status_text(), TH.GREEN),
            TH.label_value("مستوى الصوت", f"{p.volume}%", TH.GREEN),
            *info_lines,
        ))
        return

    m = _CMD_RE.match(low)
    if not m:
        return
    name = m.group(1)
    arg = cmd[m.end(1):].strip()

    if name == "play":
        if not arg:
            await reply(_m(TH.info("الطريقة: [FFD166]/play [F8FAFC]<اسم الأغنية>")))
            return
        p._spawn(_guard(p.cmd_play(arg, reply), reply))
    else:
        if not arg:
            await reply(_m(TH.info("الطريقة: [FFD166]/say [F8FAFC]<النص>")))
            return
        await reply(_m(TH.ok(f"راه يهدر: [38BDF8]{_clean_track_title(arg, 40)}")))
        p._spawn(_guard(p.cmd_say(arg, reply), reply))


async def _guard(coro, reply):
    try:
        await coro
    except asyncio.CancelledError:
        raise
    except Exception as e:
        _err(f"command error: {e}")
        try:
            await reply(_m(TH.err("صرا مشكل في الموسيقى! عاود جرّب.")))
        except Exception:
            pass
