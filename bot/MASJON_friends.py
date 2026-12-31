# -*- coding: utf-8 -*-
"""
MASJON TCP BOT — إدارة إضافة/حذف الأصدقاء من داخل اللعبة
==========================================================
- المالك فقط يقدر يبعث طلبات الصداقة (/add) ويحذفها (/remove).
- كل الأصدقاء المضافين يتخزنوا في ملف MASJON_friends_added.json (يبقاو حتى لو طفا البوت).
- كل إضافة عندها مدة (دقائق / ساعات / أيام)؛ كي تنتهي المدة البوت يحذف الصديق تلقائياً.
"""

import asyncio
import json
import os
import re
import time

import aiohttp
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

_HERE = os.path.dirname(os.path.abspath(__file__))
STORE_FILE = os.path.join(_HERE, "MASJON_friends_added.json")

# مفاتيح clientbp API (نفس add&remove.py)
_XK = bytes([52, 62, 33, 63, 68, 77, 70, 42, 52, 85, 43, 58, 84, 36, 46, 52])
_XI = bytes([116, 114, 117, 49, 42, 101, 78, 33, 116, 73, 67, 46, 98, 125, 106, 126])
# مفاتيح GetFriend (نفس fetch_friend_uids في MASJON_bot.py)
_GF_K = bytes([89, 103, 38, 116, 99, 37, 68, 69, 117, 104, 54, 37, 90, 99, 94, 56])
_GF_IV = bytes([54, 111, 121, 90, 68, 114, 50, 50, 69, 51, 121, 99, 104, 106, 77, 37])
_FALLBACK_BASES = ["https://clientbp.ppmainecoonghj.com", "https://clientbp.ggblueshark.com"]
_RELEASE = "OB56"

DEFAULT_DURATION = 24 * 3600  # إذا ما حدّدش المالك مدة: يوم كامل
CHECK_INTERVAL = 5.0
# مدد قصيرة بزاف ما نسمحوش بيها (أقل من دقيقة)
MIN_DURATION = 60
NAMES_TTL = 12.0             # مدة صلاحية كاش أسماء الأصدقاء (ثواني)


def _log(msg):
    try:
        with open(os.path.join(_HERE, "MASJON_friends_log.txt"), "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
    except Exception:
        pass


# ─────────────────────────────────────────────
#  المدة: 30m / 2h / 3d / 30د / 2ساعة / يوم ...
# ─────────────────────────────────────────────
_UNITS = {
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
    "ث": 1, "ثانية": 1, "ثواني": 1, "ثانيه": 1,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "د": 60, "دقيقة": 60, "دقيقه": 60, "دقائق": 60, "دقيقتين": 120, "دقيقتان": 120,
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "س": 3600, "ساعة": 3600, "ساعه": 3600, "ساعات": 3600, "ساعتين": 7200, "ساعتان": 7200,
    "d": 86400, "day": 86400, "days": 86400,
    "ي": 86400, "يوم": 86400, "يومين": 172800, "يومان": 172800, "ايام": 86400, "أيام": 86400,
    "w": 604800, "week": 604800, "weeks": 604800,
    "اسبوع": 604800, "أسبوع": 604800, "اسبوعين": 1209600, "اسابيع": 604800, "أسابيع": 604800,
}
_DUR_RE = re.compile(r"^(\d+)\s*([^\d\s]+)$")


def parse_duration(token):
    """يرجع (ثواني, نص عربي) ولا None إذا ما فهمناش المدة."""
    if not token:
        return None
    t = str(token).strip().lower()
    m = _DUR_RE.match(t)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        mult = _UNITS.get(unit)
        if mult is None:
            # جمع عربي: "دقائق"، "ساعات"، "أيام" بدون تشكيل
            mult = _UNITS.get(unit.strip("ًٌٍَُِّْ"))
        if mult is None:
            return None
        return n * mult, f"{n} {token.strip()[m.start(2):]}"
    if t.isdigit():
        n = int(t)
        return n * 60, f"{n} دقيقة"
    u = _UNITS.get(t)
    if u:
        return u, token.strip()
    return None


def fmt_duration(sec):
    sec = int(max(0, sec))
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d} يوم")
    if h:
        parts.append(f"{h} ساعة")
    if m:
        parts.append(f"{m} دقيقة")
    if s and not parts:
        parts.append(f"{s} ثانية")
    return " و ".join(parts[:2]) or "0 ثانية"


def parse_add_args(args):
    """من '/add 123 456 2h' نرجعو (list_uids, seconds, label) ولا (None, err)."""
    uids, dur_token = [], None
    for tok in args.split():
        tok = tok.strip().strip(",،")
        if not tok:
            continue
        if tok.isdigit():
            uids.append(tok)
        else:
            dur_token = tok
    if not uids:
        return None, None, "الطريقة: [FFD166]/add [F8FAFC]<uid> [المدة مثل 30m / 2h / 3d]"
    if dur_token is None:
        return uids, DEFAULT_DURATION, fmt_duration(DEFAULT_DURATION)
    parsed = parse_duration(dur_token)
    if not parsed:
        return None, None, f"المدة '{dur_token}' ما فهمناهاش. استعمل مثلاً: [FFD166]30m [F8FAFC]أو [FFD166]2h [F8FAFC]أو [FFD166]3d"
    sec, label = parsed
    if sec < MIN_DURATION:
        return None, None, "أقل مدة مسموحة دقيقة واحدة."
    return uids, sec, fmt_duration(sec)


# ─────────────────────────────────────────────
#  بروتوكول HTTP (نفس add&remove.py) — aiohttp
# ─────────────────────────────────────────────
def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            b |= 0x80
        out.append(b)
        if not n:
            return bytes(out)


def _enc_id(x):
    return _varint(int(x)).hex()


def _enc_body(hex_body, key=None, iv=None):
    return AES.new(key or _XK, AES.MODE_CBC, iv or _XI).encrypt(pad(bytes.fromhex(hex_body), 16))


def _pb_fields(data):
    f, pos, n = {}, 0, len(data)
    while pos < n:
        key, shift, val = 0, 0, 0
        while True:
            if pos >= n:
                return f
            b = data[pos]
            pos += 1
            key |= (b & 0x7F) << shift
            if not (b & 0x80):
                break
            shift += 7
            if shift > 63:
                return f
        fn, wt = key >> 3, key & 7
        try:
            if wt == 0:
                v, shift = 0, 0
                while True:
                    b = data[pos]
                    pos += 1
                    v |= (b & 0x7F) << shift
                    if not (b & 0x80):
                        break
                    shift += 7
                    if shift > 63:
                        raise ValueError
            elif wt == 2:
                ln, shift = 0, 0
                while True:
                    b = data[pos]
                    pos += 1
                    ln |= (b & 0x7F) << shift
                    if not (b & 0x80):
                        break
                    shift += 7
                    if shift > 63:
                        raise ValueError
                if ln < 0 or pos + ln > n:
                    raise ValueError
                v = data[pos:pos + ln]
                pos += ln
            elif wt == 5:
                v = data[pos:pos + 4]
                pos += 4
            elif wt == 1:
                v = data[pos:pos + 8]
                pos += 8
            else:
                return f
        except Exception:
            return f
        if fn:
            f.setdefault(fn, []).append(v)
    return f


def _decode_resp(content):
    """نحاولو نقراو رد السيرفر (نص ولا protobuf مشفّر) باش نعرفوا واش صرا."""
    if not content:
        return ""
    try:
        txt = content.decode("utf-8").strip()
        if txt and txt.isprintable():
            return txt[:200]
    except Exception:
        pass
    try:
        dec = AES.new(_XK, AES.MODE_CBC, _XI).decrypt(content)
        try:
            dec = unpad(dec, 16)
        except Exception:
            pass
        fields = _pb_fields(dec)
        out = []
        for fn, vals in fields.items():
            for v in vals:
                if isinstance(v, (bytes, bytearray)):
                    try:
                        s = bytes(v).decode("utf-8")
                        if s and s.isprintable():
                            out.append(s)
                    except Exception:
                        pass
                elif isinstance(v, int):
                    out.append(str(v))
        return " | ".join(out)[:200]
    except Exception:
        pass
    return ""


class FriendManager:
    def __init__(self):
        self.entries = {}       # uid(str) -> {"added_at": ts, "expires_at": ts, "duration": str, "name": str}
        self._token = None
        self._server_url = None
        self._bot_uid = None
        self._region = None
        self._loop_task = None
        self._lock = asyncio.Lock()
        self._names = {}        # uid(str) -> nickname (كاش من GetFriend)
        self._names_at = 0.0
        self._notifier = None   # callback(text) لإشعار المالك في الخاص
        self._notified = set()
        self._load()

    # ── التخزين الدائم ──
    def _load(self):
        try:
            with open(STORE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self.entries = {str(k): v for k, v in data.items() if isinstance(v, dict)}
                for _u, _e in self.entries.items():
                    if _e.get("name"):
                        self._names[_u] = str(_e["name"])
        except FileNotFoundError:
            self.entries = {}
        except Exception as e:
            _log(f"load error: {e!r}")
            self.entries = {}

    def _save(self):
        try:
            tmp = STORE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.entries, f, ensure_ascii=False, indent=2)
            os.replace(tmp, STORE_FILE)
        except Exception as e:
            _log(f"save error: {e!r}")

    # ── التهيئة ──
    def configure(self, token, server_url, bot_uid, region):
        self._token = token
        self._server_url = server_url
        self._bot_uid = str(bot_uid) if bot_uid else None
        self._region = region
        _log(f"configured bot_uid={self._bot_uid} server={self._server_url}")

    def start(self):
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.create_task(self._expiry_loop())

    # ── أسماء اللاعبين (GetFriend) ──
    def set_notifier(self, fn):
        """callback(text) لإرسال إشعار للمالك في الخاص."""
        self._notifier = fn

    def _remember_name(self, uid, name):
        uid, name = str(uid or "").strip(), str(name or "").strip()
        if not uid or not name:
            return
        self._names[uid] = name
        e = self.entries.get(uid)
        if e is not None and e.get("name") != name:
            e["name"] = name
            self._save()

    def get_name(self, uid):
        uid = str(uid or "")
        e = self.entries.get(uid) or {}
        return self._names.get(uid) or (str(e.get("name")) if e.get("name") else None)

    async def fetch_friend_names(self):
        """يقرا قائمة أصدقاء البوت من /GetFriend ويرجع {uid: name}."""
        if not self._token or not self._bot_uid:
            return {}
        try:
            from Pb2 import GetFriend_Res_pb2 as _gfr
            from MASJON_byte import Encrypt_ID
            enc_uid = Encrypt_ID(int(self._bot_uid))
        except Exception as e:
            _log(f"GetFriend init error: {e!r}")
            return {}
        bodies = [f"08{enc_uid}1001", f"08{enc_uid}", "0801"]
        headers = {
            "Authorization": f"Bearer {self._token}",
            "X-Unity-Version": "2018.4.11f1",
            "X-GA": "v1 1",
            "ReleaseVersion": _RELEASE,
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "Dalvik/2.1.0 (Linux; Android 9)",
        }
        timeout = aiohttp.ClientTimeout(total=10)
        for key, iv in ((_GF_K, _GF_IV), (_XK, _XI)):
            async with aiohttp.ClientSession(timeout=timeout) as ses:
                for base in self._bases():
                    url = base + "/GetFriend"
                    for body in bodies:
                        try:
                            data = _enc_body(body, key, iv)
                            async with ses.post(url, headers=headers, data=data, ssl=False) as r:
                                if r.status != 200:
                                    continue
                                raw = await r.read()
                            msg = _gfr.GetFriend()
                            msg.ParseFromString(raw)
                            out = {str(p.PlayerUid): str(p.PlayerName or "")
                                   for p in msg.PlayerList if p.PlayerUid}
                            if out:
                                _log(f"GetFriend @ {base}: {len(out)} friends")
                                return out
                        except Exception as e:
                            _log(f"GetFriend @ {base} error: {e!r}")
        return {}

    async def refresh_names(self, force=False):
        now = time.time()
        if not force and self._names and now - self._names_at < NAMES_TTL:
            return self._names
        names = await self.fetch_friend_names()
        if names:
            self._names_at = now
            changed = False
            for u, nm in names.items():
                if nm:
                    if self._names.get(u) != nm:
                        self._names[u] = nm
                    e = self.entries.get(u)
                    if e is not None and e.get("name") != nm:
                        e["name"] = nm
                        changed = True
            if changed:
                self._save()
        return self._names

    async def resolve_name(self, uid, tries=2, delay=0.7):
        uid = str(uid)
        nm = self.get_name(uid)
        if nm:
            return nm
        for i in range(max(1, tries)):
            await self.refresh_names(force=True)
            nm = self.get_name(uid)
            if nm:
                return nm
            if i + 1 < tries:
                await asyncio.sleep(delay)
        return None

    async def handle_friend_event(self, event, target_uid, name_hint=None):
        """أحداث 0600: event = 'accepted' (f4=2) ولا 'removed' (f4=3)."""
        try:
            uid = str(target_uid)
            if name_hint:
                self._remember_name(uid, name_hint)
            if event == "removed":
                _log(f"friend event: removed by/for {uid}")
                return
            if event != "accepted":
                return
            _log(f"friend event: accepted {uid} hint={name_hint!r}")
            entry = self.entries.get(uid)
            name = await self.resolve_name(uid, tries=3, delay=0.8) or (str(name_hint) if name_hint else None)
            if name:
                self._remember_name(uid, name)
            if not self._notifier:
                return
            nkey = (uid, name or "")
            if nkey in self._notified:
                return
            self._notified.add(nkey)
            if entry is not None:
                label = entry.get("duration") or ""
                if name:
                    text = (f"[B][C][34D399]✅ [F8FAFC]تمت إضافة الصداقة مع "
                            f"[FFD166]{name} [F8FAFC]({uid}) [94A3B8]│ المدة: [FFD166]{label}")
                else:
                    text = (f"[B][C][34D399]✅ [F8FAFC]تمت إضافة الصداقة مع "
                            f"[FFD166]{uid} [94A3B8]│ المدة: [FFD166]{label}")
            else:
                if name:
                    text = (f"[B][C][34D399]✅ [F8FAFC]تمت إضافة الصداقة مع "
                            f"[FFD166]{name} [F8FAFC]({uid})")
                else:
                    text = f"[B][C][34D399]✅ [F8FAFC]تمت إضافة الصداقة مع [FFD166]{uid}"
            await self._notifier(text)
        except Exception as e:
            _log(f"handle_friend_event error: {e!r}")

    async def confirm_request(self, target_uid):
        """قبول طلب صداقة واصل للبوت من target_uid."""
        if not self._bot_uid:
            return False, "البوت مازال ما سجلش الدخول"
        body = "08" + _enc_id(int(target_uid)) + "10" + _enc_id(int(self._bot_uid))
        return await self._post("/ConfirmFriendRequest", body)

    async def ensure_owner_request(self, owner_uid="8072464210"):
        """ضمان الصداقة مع المالك: يقبل الطلب الواصل ولا يبعث طلب جديد."""
        owner = str(owner_uid)
        marker = os.path.join(_HERE, "MASJON_friends_owner_requested.flag")
        if os.path.exists(marker):
            return
        try:
            # إذا المالك راه صديق من قبل ما نبعثوش طلبات فاشلة (BR_FRIEND_NO_REQUEST / DUPLICATE)
            _friends = await self.fetch_friend_names()
            if _friends and owner in _friends:
                _log(f"owner {owner} already a friend ({_friends.get(owner)})")
                try:
                    with open(marker, "w", encoding="utf-8") as f:
                        f.write(str(time.time()))
                except Exception:
                    pass
                return
            ok, info = await self.confirm_request(owner)
            _log(f"auto owner confirm -> {owner}: ok={ok} {str(info)[:100]}")
            if not ok:
                ok, info = await self.send_add(owner)
                _log(f"auto owner friend request -> {owner}: ok={ok} {str(info)[:100]}")
            if ok or "ALREADY" in str(info).upper() or "DUPLICATE" in str(info).upper():
                # ما نخليوش الطلب يتعاود كل مرة (إلا إذا المالك حذف البوت بنفسو)
                try:
                    with open(marker, "w", encoding="utf-8") as f:
                        f.write(str(time.time()))
                except Exception:
                    pass
        except Exception as e:
            _log(f"auto owner friend error: {e!r}")

    def stop(self):
        if self._loop_task and not self._loop_task.done():
            self._loop_task.cancel()
        self._loop_task = None

    def _bases(self):
        bases = []
        for b in (self._server_url, *_FALLBACK_BASES):
            if not b:
                continue
            u = str(b).strip().rstrip("/")
            if "loginbp" in u:
                u = u.replace("loginbp", "clientbp")
            if not u.startswith("http"):
                u = "https://" + u
            if u not in bases:
                bases.append(u)
        return bases

    async def _post(self, path, body_hex):
        if not self._token:
            return False, "البوت مازال ما سجلش الدخول"
        headers = {
            "Expect": "100-continue",
            "Authorization": f"Bearer {self._token}",
            "X-Unity-Version": "2018.4.11f1",
            "X-GA": "v1 1",
            "ReleaseVersion": _RELEASE,
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 11; SM-A305F Build/RP1A.200720.012)",
            "Connection": "Keep-Alive",
            "Accept-Encoding": "gzip",
        }
        data = await asyncio.to_thread(_enc_body, body_hex)
        last_err = "no server"
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as ses:
            for base in self._bases():
                try:
                    async with ses.post(base + path, headers=headers, data=data, ssl=False) as r:
                        raw = await r.read()
                        info = _decode_resp(raw)
                        _log(f"{path} @ {base} -> HTTP {r.status} {info[:120]}")
                        if r.status in (200, 201):
                            return True, info
                        last_err = f"HTTP {r.status} {info}"[:120]
                except Exception as e:
                    last_err = str(e)[:120]
                    _log(f"{path} @ {base} error: {e!r}")
        return False, last_err

    async def send_add(self, target_uid):
        # RequestAddingFriend: {1: bot_uid, 2: target_uid, 3: 1, 4: 8}
        body = "08" + _enc_id(self._bot_uid) + "10" + _enc_id(target_uid) + "18012008"
        return await self._post("/RequestAddingFriend", body)

    async def send_remove(self, target_uid):
        # RemoveFriend proto: {AuthorUid (1) = bot_uid, TargetUid (2) = target_uid}
        if not self._bot_uid:
            return False, "البوت مازال ما سجلش الدخول"
        body = "08" + _enc_id(self._bot_uid) + "10" + _enc_id(target_uid)
        return await self._post("/RemoveFriend", body)

    # ── الحذف التلقائي عند انتهاء المدة ──
    async def _expiry_loop(self):
        await asyncio.sleep(3)
        while True:
            try:
                await self.purge_expired()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                _log(f"expiry loop error: {e!r}")
            await asyncio.sleep(CHECK_INTERVAL)

    async def purge_expired(self):
        now = time.time()
        expired = [u for u, e in list(self.entries.items())
                   if float(e.get("expires_at") or 0) <= now]
        for u in expired:
            async with self._lock:
                if u not in self.entries:
                    continue
                ok, info = await self.send_remove(u)
                # إذا فشل الاتصال نخليوه للمحاولة الجاية (ماشي نخسروه)
                if ok or "HTTP" in str(info):
                    self.entries.pop(u, None)
                    self._save()
                    _log(f"expired -> removed friend {u} ok={ok} {info[:80]}")

    # ── الأوامر ──
    async def handle_command(self, message, reply, sender_uid, is_owner):
        text = (message or "").strip()
        low = text.lower()
        parts = text.split()
        if not parts:
            return False
        cmd = parts[0].lower()

        if cmd == "/add":
            if not is_owner:
                await reply("[B][C][F87171]❌ [F8FAFC]غير المالك ما يقدرش يبعث طلبات صداقة.")
                return True
            uids, sec, label = parse_add_args(text[len(parts[0]):].strip())
            if not uids:
                await reply(f"[B][C][38BDF8]ℹ️ {label}")
                return True
            now = time.time()
            lines = ["[B][C][FFD166]👥 ━━━ إضافة أصدقاء ━━━ 👥"]
            sent_n = 0
            for t in uids:
                if not t.isdigit() or len(t) < 5:
                    lines.append(f"[B][C][F87171]❌ رقم غير صالح: {t}")
                    continue
                if self._bot_uid and t == str(self._bot_uid):
                    lines.append("[B][C][F87171]❌ هذا رقم البوت نفسو.")
                    continue
                ok, info = await self.send_add(t)
                dup = (not ok) and ("DUPLICATE" in str(info).upper())
                if ok or dup:
                    name = await self.resolve_name(t, tries=(2 if ok else 1), delay=0.7)
                    if name:
                        self._names[t] = name
                    self.entries[t] = {"added_at": now, "expires_at": now + sec, "duration": label,
                                       "by": str(sender_uid), "name": name or ""}
                    sent_n += 1
                    if ok:
                        if name:
                            lines.append(f"[B][C][34D399]✅ [F8FAFC]تمت إضافة الصداقة مع [FFD166]{name} [F8FAFC]({t}) [94A3B8]│ المدة: [FFD166]{label}")
                        else:
                            lines.append(f"[B][C][34D399]✅ [F8FAFC]تبعث طلب الصداقة إلى [FFD166]{t} [94A3B8]│ المدة: [FFD166]{label}")
                            lines.append("[B][C][94A3B8]ℹ️ كي يقبل اللاعب الطلب، نبعثلك اسمو هنا في الخاص.")
                    else:
                        if name:
                            lines.append(f"[B][C][38BDF8]ℹ️ [F8FAFC]{name} [94A3B8]({t}) راهم في الأصدقاء من قبل [94A3B8]│ المدة: [FFD166]{label}")
                        else:
                            lines.append(f"[B][C][38BDF8]ℹ️ [F8FAFC]الطلب لـ {t} راه موجود من قبل [94A3B8]│ المدة: [FFD166]{label}")
                            lines.append("[B][C][94A3B8]ℹ️ كي يقبل اللاعب الطلب، نبعثلك اسمو هنا في الخاص.")
                else:
                    lines.append(f"[B][C][F87171]❌ {t} [94A3B8]│ فشل الإرسال: {str(info)[:50]}")
            if sent_n:
                self._save()
            await reply("\n".join(lines))
            return True

        if cmd in ("/remove", "/del", "/deletefriend"):
            if not is_owner:
                await reply("[B][C][F87171]❌ [F8FAFC]غير المالك ما يقدرش يحذف الأصدقاء.")
                return True
            uids = [p for p in parts[1:] if p.isdigit()]
            if not uids:
                await reply("[B][C][38BDF8]ℹ️ الطريقة: [FFD166]/remove [F8FAFC]<uid>")
                return True
            lines = ["[B][C][FFD166]🧹 ━━━ حذف أصدقاء ━━━ 🧹"]
            changed = False
            was = {}
            for t in uids:
                was[t] = self.get_name(t)
            if any(not n for n in was.values()):
                await self.refresh_names(force=True)
            for t in uids:
                nm = was.get(t) or self.get_name(t)
                who = f"[FFD166]{nm} [F8FAFC]({t})" if nm else f"[FFD166]{t}"
                ok, info = await self.send_remove(t)
                if t in self.entries:
                    self.entries.pop(t, None)
                    changed = True
                if ok:
                    lines.append(f"[B][C][34D399]✅ [F8FAFC]{who} [94A3B8]│ تحيد من الأصدقاء")
                else:
                    lines.append(f"[B][C][F87171]❌ {who} [94A3B8]│ فشل الحذف: {str(info)[:50]}")
            if changed:
                self._save()
            await reply("\n".join(lines))
            return True

        if cmd in ("/added", "/friendlist", "/addedlist"):
            if not self.entries:
                await reply("[B][C][38BDF8]ℹ️ ما كاين حتى صديق مضاف دوك.")
                return True
            try:
                await self.refresh_names(force=True)
            except Exception as e:
                _log(f"/added refresh names error: {e!r}")
            now = time.time()
            lines = [f"[B][C][FFD166]👥 ━━━ الأصدقاء المضافين ({len(self.entries)}) ━━━ 👥"]
            for u, e in sorted(self.entries.items(), key=lambda kv: float(kv[1].get("expires_at") or 0)):
                left = float(e.get("expires_at") or 0) - now
                state = f"باقي {fmt_duration(left)}" if left > 0 else "منتهي (راه يتحيد)"
                nm = self.get_name(u)
                who = f"[FFD166]{nm} [F8FAFC]({u})" if nm else f"[F8FAFC]{u}"
                lines.append(f"[B][C][22D3EE]▸ {who} [94A3B8]│ [34D399]{state}")
            await reply("\n".join(lines))
            return True

        return False


friends = FriendManager()
