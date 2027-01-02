# -*- coding: utf-8 -*-
"""MASJON join-request ("حجز") spam engine.

Sends Free Fire squad join requests (packet cmd 33 / "request_join_with_badge")
to a target UID from a pool of dedicated guest accounts, over both the online
and chat TCP sockets, like the original BoT.py engine but using the current
OB56 TCP auth handshake (build_online_auth / build_chat_auth).

Protocole summary (verified live):
  * login: AYAN_core.do_login(uid, pass, region) -> bot_uid, token, ts, key, iv,
    online_ip/port, chat_ip/port
  * online socket: auth 73 15 <uid:16hex> <ts:8hex> 00000000 <ts:8hex> <enclen:8hex> <enc>
    + keepalive 0215 every ~3.3s
  * chat socket:   auth 92 15 <uid:16hex> <ts:8hex> <enclen:8hex> <enc>
    + keepalive 0215 every ~8s
  * join request: encrypted 0515 packet, protobuf field 1 = 33, target in 2.1 / 2.13
  * per session: send up to `burst_limit` packets every `interval`s, then reconnect.
"""

import asyncio
import base64
import gzip
import json
import os
import random
import time
from collections import Counter

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

import AYAN_core

# ---------------------------------------------------------------------------
#  protobuf tiny encoder/decoder
# ---------------------------------------------------------------------------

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


def _pb_encode(fields):
    p = bytearray()
    for f, v in fields.items():
        if isinstance(v, bool):
            p += _varint((f << 3) | 0) + _varint(1 if v else 0)
        elif isinstance(v, int):
            p += _varint((f << 3) | 0) + _varint(v)
        elif isinstance(v, str):
            d = v.encode("utf-8")
            p += _varint((f << 3) | 2) + _varint(len(d)) + d
        elif isinstance(v, (bytes, bytearray)):
            d = bytes(v)
            p += _varint((f << 3) | 2) + _varint(len(d)) + d
        elif isinstance(v, dict):
            d = _pb_encode(v)
            p += _varint((f << 3) | 2) + _varint(len(d)) + d
    return bytes(p)


def _pb_decode_top(data):
    """Decode top-level protobuf fields -> {field: int | bytes} (best effort)."""
    out = {}
    i, n = 0, len(data)
    while i < n:
        try:
            key, shift = 0, 0
            while True:
                c = data[i]; i += 1
                key |= (c & 0x7F) << shift
                if not c & 0x80:
                    break
                shift += 7
                if shift > 63:
                    return out
            fn, wt = key >> 3, key & 7
            if fn <= 0:
                return out
            if wt == 0:
                v, shift = 0, 0
                while True:
                    c = data[i]; i += 1
                    v |= (c & 0x7F) << shift
                    if not c & 0x80:
                        break
                    shift += 7
                    if shift > 63:
                        return out
                out[fn] = v
            elif wt == 2:
                ln, shift = 0, 0
                while True:
                    c = data[i]; i += 1
                    ln |= (c & 0x7F) << shift
                    if not c & 0x80:
                        break
                    shift += 7
                    if shift > 63:
                        return out
                if ln < 0 or i + ln > n:
                    return out
                out[fn] = bytes(data[i:i + ln]); i += ln
            elif wt == 5:
                out[fn] = bytes(data[i:i + 4]); i += 4
            elif wt == 1:
                out[fn] = bytes(data[i:i + 8]); i += 8
            else:
                return out
        except Exception:
            return out
    return out


# ---------------------------------------------------------------------------
#  protocol helpers
# ---------------------------------------------------------------------------

def _kb(v):
    if isinstance(v, (bytes, bytearray)):
        return bytes(v)
    if isinstance(v, str):
        try:
            return bytes.fromhex(v)
        except Exception:
            return v.encode()
    return bytes(v or b"")


def _region_suffix(region):
    reg = str(region or "ME").upper()
    return "19" if reg in ("ID", "BD") else "14" if reg == "IND" else "15"


def build_online_auth(uid, token, ts, key, iv, region="ME"):
    enc = AES.new(_kb(key), AES.MODE_CBC, _kb(iv)).encrypt(pad(str(token).encode("utf-8"), 16))
    return bytes.fromhex(
        f"73{_region_suffix(region)}{int(uid):016x}{int(ts):08x}00000000{int(ts):08x}{len(enc):08x}{enc.hex()}"
    )


def build_chat_auth(uid, token, ts, key, iv, region="ME"):
    enc = AES.new(_kb(key), AES.MODE_CBC, _kb(iv)).encrypt(pad(str(token).encode("utf-8"), 16))
    return bytes.fromhex(
        f"92{_region_suffix(region)}{int(uid):016x}{int(ts):08x}{len(enc):08x}{enc.hex()}"
    )


def build_enc_packet(proto_bytes, packet_type, key, iv):
    enc = AES.new(_kb(key), AES.MODE_CBC, _kb(iv)).encrypt(pad(proto_bytes, 16)).hex()
    ln = len(enc) // 2
    hl = format(ln, "x")
    if len(hl) == 2:
        hdr = "000000"
    elif len(hl) == 3:
        hdr = "00000"
    elif len(hl) == 4:
        hdr = "0000"
    elif len(hl) == 5:
        hdr = "000"
    else:
        hdr = "00000"
    return bytes.fromhex(packet_type + hdr + hl + enc)


AVATARS = [
    902050001, 902050002, 902050003, 902039016, 902050004,
    902047011, 902047010, 902049015, 902050006, 902049020,
]
BADGES = [1048576, 32768, 2048, 64, 11233, 262144]


def build_join_packet(bot_uid, target_uid, key, iv, region="ME", name="MASJON", badge=None):
    """cmd 33 = request to join target's squad (same layout as request_join_with_badge)."""
    if badge is None:
        badge = random.choice(BADGES)
    fields = {
        1: 33,
        2: {
            1: int(target_uid),
            2: str(region or "ME").upper(),
            3: 1, 4: 1,
            5: bytes([1, 7, 9, 10, 11, 18, 25, 26, 32]),
            6: f"iG:[C][B][FFD166] {name}"[:32],
            7: 330, 8: 1000,
            10: str(region or "ME").upper(),
            11: b"1ac4b80ecf0478a44203bf8fac6120f5",
            12: 1,
            13: int(target_uid),
            14: {
                1: 2203434355, 2: 8,
                3: bytes([0x10, 0x15, 0x08, 0x0A, 0x0B, 0x13, 0x0C, 0x0F, 0x11,
                          0x04, 0x07, 0x02, 0x03, 0x0D, 0x0E, 0x12, 0x01, 0x05, 0x06]),
            },
            16: 1, 17: 1, 18: 312, 19: 46,
            23: bytes([16, 1, 24, 1]),
            24: random.choice(AVATARS),
            26: {}, 27: {1: 11, 2: int(bot_uid), 3: 1000}, 28: {},
            31: {1: 1, 2: int(badge)}, 32: int(badge),
            34: {
                1: int(target_uid), 2: 8,
                3: bytes([0x0F, 0x06, 0x15, 0x08, 0x0A, 0x0B, 0x13, 0x0C,
                          0x11, 0x04, 0x0E, 0x14, 0x07, 0x02, 0x01, 0x05,
                          0x10, 0x03, 0x0D, 0x12]),
            },
        },
        10: "en",
        13: {2: 1, 3: 1},
    }
    return build_enc_packet(_pb_encode(fields), "0515", key, iv)


# ---------------------------------------------------------------------------
#  account helpers / loading
# ---------------------------------------------------------------------------

def normalize_account_list(data):
    if isinstance(data, dict):
        if isinstance(data.get("accounts"), list):
            data = data["accounts"]
        else:
            return [{"uid": str(k), "pass": str(v)} for k, v in data.items()
                    if isinstance(v, (str, int)) and str(k).strip() and str(v).strip()]
    if not isinstance(data, list):
        return []
    return [it for it in data if isinstance(it, dict)]


def _norm_accounts(raw):
    out, seen = [], set()
    for it in raw:
        uid = str(it.get("uid") or "").strip()
        pw = str(it.get("pass") or it.get("password") or "").strip()
        if not uid or not pw or uid in seen:
            continue
        seen.add(uid)
        region = str(it.get("region") or "ME").strip().upper() or "ME"
        out.append({"uid": uid, "pass": pw, "region": region,
                    "name": str(it.get("name") or it.get("login_name") or uid)})
    return out


def _decode_env_b64(val):
    txt = str(val or "").strip()
    if not txt:
        return None
    raw = base64.b64decode(txt)
    try:
        raw = gzip.decompress(raw)
    except Exception:
        pass
    return json.loads(raw.decode("utf-8"))


def load_join_accounts(jcfg, main_accounts=None, exclude_uids=None):
    """Load dedicated join-spam accounts.

    Priority:
      1. JOINSPAM_ACCOUNTS_B64  (gzip+base64 JSON, same style as ACCOUNTS_B64)
      2. JOINSPAM_ACCOUNTS_JSON (raw JSON)
      3. join_spam.accounts_file / JOINSPAM_ACCOUNTS_FILE
      4. main accounts whose `source` is in join_spam.account_sources
         (default chatspam / joinspam) or uid listed in JOINSPAM_UIDS
    Optional JOINSPAM_UIDS filter applies on top.
    """
    env_b64 = os.environ.get("JOINSPAM_ACCOUNTS_B64")
    env_json = os.environ.get("JOINSPAM_ACCOUNTS_JSON")
    accs = []
    try:
        if env_b64:
            accs = _norm_accounts(normalize_account_list(_decode_env_b64(env_b64)))
        elif env_json and env_json.strip():
            accs = _norm_accounts(normalize_account_list(json.loads(env_json)))
    except Exception:
        accs = []
    if not accs:
        path = (os.environ.get("JOINSPAM_ACCOUNTS_FILE") or jcfg.get("accounts_file") or "").strip()
        if path:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    txt = f.read().strip()
                if txt.startswith("["):
                    data = json.loads(txt)
                elif txt.startswith("{"):
                    data = json.loads(txt)
                else:
                    data = [json.loads(l) for l in txt.splitlines() if l.strip()]
                accs = _norm_accounts(normalize_account_list(data))
            except Exception:
                accs = []
    if not accs and main_accounts:
        wanted_sources = jcfg.get("account_sources") or ["chatspam", "joinspam"]
        wanted_sources = {str(s).lower() for s in wanted_sources}
        env_uids = {u.strip() for u in (os.environ.get("JOINSPAM_UIDS") or "").split(",") if u.strip()}
        picked = []
        for a in main_accounts:
            src = str(a.get("source") or "").lower()
            if src in wanted_sources or str(a.get("uid")) in env_uids:
                picked.append(a)
        accs = _norm_accounts(picked)
    env_uids = {u.strip() for u in (os.environ.get("JOINSPAM_UIDS") or "").split(",") if u.strip()}
    if env_uids and accs:
        by_uid = {a["uid"]: a for a in accs}
        # if env uids point into main_accounts, allow that too
        if main_accounts:
            for a in main_accounts:
                u = str(a.get("uid") or "")
                if u in env_uids and u not in by_uid:
                    by_uid[u] = a
        accs = _norm_accounts([by_uid[u] for u in env_uids if u in by_uid])
    excl = {str(x).strip() for x in (exclude_uids or set()) if str(x).strip()}
    if excl:
        accs = [a for a in accs if a["uid"] not in excl]
    mx = int(jcfg.get("max_accounts") or 0)
    if mx > 0:
        accs = accs[:mx]
    return accs


# ---------------------------------------------------------------------------
#  engine
# ---------------------------------------------------------------------------

class JoinAccount:
    def __init__(self, rec):
        self.cfg_uid = rec["uid"]
        self.password = rec["pass"]
        self.region = rec.get("region") or "ME"
        self.name = rec.get("name") or rec["uid"]
        self.lock = asyncio.Lock()
        self.last_error = ""
        self.sent = 0
        self.acked = 0
        self.sessions = 0
        self.active_sockets = 0
        self.last_used = 0.0


class JoinSpamEngine:
    def __init__(self, accounts, log=None, login_parallel=8, login_stagger=0.2,
                 session_refresh=1800, session_refresh_margin=300,
                 duration=60.0, interval=0.2, burst_limit=20, reconnect_delay=0.15,
                 sockets="online", start_stagger=0.05, connect_timeout=10.0,
                 login_func=None, standby_trigger=8, standby_probe_interval=2.5):
        self.accounts = [JoinAccount(a) for a in accounts]
        self.by_uid = {a.cfg_uid: a for a in self.accounts}
        self.log = log or (lambda m: None)
        self.login_parallel = max(1, int(login_parallel or 8))
        self.login_stagger = max(0.0, float(login_stagger or 0.0))
        self.session_refresh = max(120, int(session_refresh or 1800))
        self.session_refresh_margin = max(0, int(session_refresh_margin or 300))
        self.duration = max(1.0, float(duration or 60))
        self.interval = max(0.2, min(float(interval or 0.5), 60.0))
        self.burst_limit = max(1, min(int(burst_limit or 50), 1000))
        self.reconnect_delay = max(0.05, float(reconnect_delay or 0.5))
        sock_mode = str(sockets or "both").strip().lower()
        self.modes = ["online", "chat"] if sock_mode == "both" else (["chat"] if sock_mode == "chat" else ["online"])
        self.start_stagger = max(0.0, float(start_stagger or 0.0))
        self.connect_timeout = max(2.0, float(connect_timeout or 10.0))
        # كي الهدف ما يكونش قائد سكواد متاح (كود 42) ندخلو وضع انتظار خفيف:
        # حساب واحد يصيفط طلب واحد كل standby_probe_interval ثانية، والباقي يوقف،
        # وأول ما يرجع ACK نرجعو للإرسال الكامل أوتوماتيك.
        self.standby_trigger = max(3, min(int(standby_trigger or 8), 100))
        self.standby_probe_interval = max(1.0, min(float(standby_probe_interval or 2.5), 30.0))
        self._login_func = login_func
        self._login_sem = None
        self.logins = {}            # uid -> {"ld": dict, "fetched_at": ts}
        self.jobs = {}
        self.job_order = []
        self._seq = 0
        self._total_sent = 0
        self._total_acked = 0
        self._total_sessions = 0
        self._error_codes = Counter()
        self._errors = Counter()

    # ---- logging / errors ----
    def _note_error(self, key, count=1):
        k = str(key or "error")[:90]
        self._errors[k] += int(count)
        if len(self._errors) > 80:
            for kk, _ in self._errors.most_common()[:-40]:
                self._errors.pop(kk, None)

    def _note_job_error(self, job, msg):
        if job is None:
            return
        errs = job.setdefault("errors", {})
        k = str(msg or "error")[:90]
        errs[k] = errs.get(k, 0) + 1
        if len(errs) > 40:
            for kk, _ in sorted(errs.items(), key=lambda kv: kv[1])[:-20]:
                errs.pop(kk, None)
        job["last_error"] = k

    # ---- login handling ----
    async def _do_login(self, acc):
        if self._login_func is not None:
            ld = await self._login_func(acc.cfg_uid, acc.password, acc.region)
        else:
            ld = await AYAN_core.do_login(acc.cfg_uid, acc.password, acc.region)
        if not ld or not ld.get("bot_uid") or not ld.get("token"):
            raise RuntimeError("login failed (empty result)")
        for k in ("key", "iv"):
            v = ld.get(k)
            if isinstance(v, str):
                try:
                    ld[k] = bytes.fromhex(v)
                except Exception:
                    ld[k] = v.encode()
        ld["timestamp"] = int(ld.get("timestamp") or int(time.time()))
        return ld

    def _cache_fresh(self, ent, now=None):
        if not ent:
            return False
        now = now if now is not None else time.time()
        ttl = max(60, self.session_refresh - self.session_refresh_margin)
        return (now - float(ent.get("fetched_at") or 0)) < ttl

    async def _get_login(self, acc, job=None):
        ent = self.logins.get(acc.cfg_uid)
        if self._cache_fresh(ent):
            return ent["ld"], ent["fetched_at"]
        if self._login_sem is None:
            self._login_sem = asyncio.Semaphore(self.login_parallel)
        async with acc.lock:
            ent = self.logins.get(acc.cfg_uid)
            if self._cache_fresh(ent):
                return ent["ld"], ent["fetched_at"]
            async with self._login_sem:
                try:
                    ld = await asyncio.wait_for(self._do_login(acc), timeout=50.0)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    msg = f"login: {type(e).__name__}: {str(e)[:70]}"
                    acc.last_error = msg
                    self._note_error("login failed")
                    if job is not None:
                        self._note_job_error(job, msg)
                    self.log(f"login failed uid={acc.cfg_uid[-4:]}...: {type(e).__name__}: {str(e)[:80]}")
                    return None, 0.0
                now = time.time()
                self.logins[acc.cfg_uid] = {"ld": ld, "fetched_at": now}
                acc.last_error = ""
                acc.name = ld.get("account_name") or acc.name
                self.log(f"login ok uid={ld.get('bot_uid')} name={acc.name!r} (cfg ...{acc.cfg_uid[-4:]})")
                return ld, now
        return None, 0.0

    def _invalidate_login(self, uid):
        self.logins.pop(str(uid), None)

    # ---- background warm-up (pre-login so jobs send immediately) ----
    async def warmup_once(self):
        if not self.accounts:
            return 0
        async def _one(acc):
            try:
                ld, _ = await self._get_login(acc)
                return bool(ld)
            except asyncio.CancelledError:
                raise
            except Exception:
                return False
        res = await asyncio.gather(*[_one(a) for a in self.accounts], return_exceptions=True)
        return sum(1 for r in res if r is True)

    async def warmup_loop(self):
        try:
            await asyncio.sleep(0.2)
            while True:
                try:
                    await self.warmup_once()
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    self.log(f"warmup error: {type(e).__name__}: {str(e)[:80]}")
                await asyncio.sleep(45.0)
        except asyncio.CancelledError:
            raise

    # ---- small async helpers ----
    async def _wait_any(self, events, timeout):
        """Wait until one of asyncio.Event in events is set, or timeout."""
        if timeout is not None and timeout <= 0:
            return False
        tasks = [asyncio.create_task(ev.wait()) for ev in events]
        try:
            done, pending = await asyncio.wait(tasks, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            return bool(done)
        except asyncio.CancelledError:
            for t in tasks:
                if not t.done():
                    t.cancel()
            raise

    async def _sleep_or_stop(self, job, seconds):
        if seconds <= 0:
            return not job["_stop"].is_set()
        await self._wait_any([job["_stop"]], seconds)
        return not job["_stop"].is_set()

    # ---- standby: target is not an available squad leader (code 42) ----
    def _enter_standby(self, job, now=None):
        if job.get("standby"):
            return
        now = now if now is not None else time.time()
        job["standby"] = True
        job["standby_since"] = now
        job["standby_events"] = int(job.get("standby_events") or 0) + 1
        job["_resume"].clear()
        job["_standby"].set()
        self.log(f"join job standby job={job['job_id']} target={job['target']} "
                 f"code42_streak={job.get('code42_streak', 0)} acked={job['acked']} "
                 f"-> probe every {self.standby_probe_interval:.1f}s")

    def _leave_standby(self, job, reason="ack"):
        if not job.get("standby"):
            return
        job["standby"] = False
        job["standby_since"] = None
        job["standby_resumes"] = int(job.get("standby_resumes") or 0) + 1
        job["_standby"].clear()
        job["_resume"].set()
        self.log(f"join job resumed job={job['job_id']} target={job['target']} "
                 f"reason={reason} acked={job['acked']}")

    def _mark_ack(self, job, mode, acc):
        job["acked"] += 1
        job[f"acked_{mode}"] = int(job.get(f"acked_{mode}") or 0) + 1
        self._total_acked += 1
        acc.acked += 1
        job["code42_streak"] = 0
        job["last_ack_at"] = time.time()
        self._leave_standby(job, reason="ack")

    def _mark_reject(self, job, mode, code):
        job["rejected"] += 1
        job[f"rejected_{mode}"] = int(job.get(f"rejected_{mode}") or 0) + 1
        if code is None:
            job["other_frames"] = int(job.get("other_frames") or 0) + 1
            return
        code_s = str(code)
        # 42 = target is not an available squad leader (solo / not leader / no room)
        job["error_codes"][code_s] = int(job["error_codes"].get(code_s) or 0) + 1
        self._error_codes[code_s] += 1
        if code_s != "42":
            return
        now = time.time()
        job["code42_streak"] = int(job.get("code42_streak") or 0) + 1
        ref = max(float(job.get("started_at") or 0), float(job.get("last_ack_at") or 0))
        if (not job.get("standby") and job["code42_streak"] >= self.standby_trigger
                and now - ref >= 2.0):
            self._enter_standby(job, now)

    def _next_probe_account(self, job, acc):
        accs = self.accounts
        if not accs:
            return
        try:
            i = accs.index(acc)
        except ValueError:
            i = -1
        job["_probe_uid"] = accs[(i + 1) % len(accs)].cfg_uid

    async def _standby_wait(self, job, acc):
        """Light probe while target is not an available squad leader; returns True
        once standby is cleared (so the account can go back to full spam)."""
        while (job.get("standby") and not job["_stop"].is_set()
               and time.time() < job["ends_at"]):
            if job.get("_probe_uid") != acc.cfg_uid:
                # نوقظو الخدم كل ثانيتين باش الدوران بين الحسابات يخدم بلا deadlock
                remain = max(0.1, job["ends_at"] - time.time())
                await self._wait_any([job["_stop"], job["_resume"]], min(remain, 2.0))
                if job["_stop"].is_set():
                    return False
                continue
            wait = float(job.get("_probe_next_at") or 0.0) - time.time()
            if wait > 0:
                if not await self._sleep_or_stop(job, min(wait, 5.0)):
                    return False
                continue
            ld, fetched_at = await self._get_login(acc, job=job)
            if not ld:
                self._next_probe_account(job, acc)
                job["_probe_next_at"] = time.time() + self.standby_probe_interval
                continue
            ttl = max(60, self.session_refresh - self.session_refresh_margin)
            deadline = min(job["ends_at"], fetched_at + ttl)
            try:
                await self._run_socket_session(job, acc, ld, self.modes[0], deadline, probe=True)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._note_job_error(job, f"probe: {type(e).__name__}: {str(e)[:60]}")
            if job["_stop"].is_set():
                return False
            job["_probe_next_at"] = time.time() + self.standby_probe_interval
            self._next_probe_account(job, acc)
        return not job["_stop"].is_set() and time.time() < job["ends_at"]

    # ---- one socket connection burst ----
    async def _run_socket_session(self, job, acc, ld, mode, deadline, probe=False):
        if job["_stop"].is_set() or time.time() >= deadline:
            return "stopped"
        if mode == "chat":
            host, port = ld.get("chat_ip"), int(ld.get("chat_port") or 0)
        else:
            host, port = ld.get("online_ip"), int(ld.get("online_port") or 0)
        if not host or port <= 0:
            self._note_job_error(job, f"{mode}: missing server address")
            return "bad_addr"
        region = ld.get("region") or acc.region or "ME"
        bot_uid = ld.get("bot_uid")
        try:
            if mode == "chat":
                auth = build_chat_auth(bot_uid, ld["token"], ld["timestamp"], ld["key"], ld["iv"], region)
            else:
                auth = build_online_auth(bot_uid, ld["token"], ld["timestamp"], ld["key"], ld["iv"], region)
        except Exception as e:
            self._note_job_error(job, f"{mode} auth: {type(e).__name__}: {str(e)[:60]}")
            return "bad_addr"
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=self.connect_timeout)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self._note_job_error(job, f"{mode} connect: {type(e).__name__}")
            return "connect_error"
        try:
            sock = writer.get_extra_info("socket")
            if sock is not None:
                import socket as _socket
                try:
                    sock.setsockopt(_socket.IPPROTO_TCP, _socket.TCP_NODELAY, 1)
                except Exception:
                    pass
                try:
                    sock.setsockopt(_socket.SOL_SOCKET, _socket.SO_KEEPALIVE, 1)
                except Exception:
                    pass

            dead = asyncio.Event()
            boot = asyncio.Event()
            resp = asyncio.Event()   # أول رد 0x05 على طلب (ACK ولا خطأ) — للـprobe
            stats = {"frames": 0}

            async def _reader_loop():
                buf = bytearray()
                try:
                    while True:
                        data = await reader.read(65536)
                        if not data:
                            break
                        buf.extend(data)
                        while len(buf) >= 5:
                            ft = buf[0]
                            fl = int.from_bytes(buf[1:5], "big")
                            if fl > 2_000_000:
                                buf.clear()
                                break
                            if len(buf) < 5 + fl:
                                break
                            pl = bytes(buf[5:5 + fl])
                            del buf[:5 + fl]
                            stats["frames"] += 1
                            job["frames"] += 1
                            if ft in (0x1D, 0xB1):
                                boot.set()
                            if ft == 0x05:
                                top = _pb_decode_top(pl)
                                if top.get(4) == 33:
                                    self._mark_ack(job, mode, acc)
                                else:
                                    # 0x05 non-ACK frames carrying field 3 = server error
                                    # (42 = target is not an available squad leader: solo / not leader / no room)
                                    self._mark_reject(job, mode, top.get(3))
                                resp.set()
                            elif ft == 0x0B:
                                # background/notification frames, not a rejection of our request
                                job["bg_frames"] = int(job.get("bg_frames") or 0) + 1
                except asyncio.CancelledError:
                    raise
                except Exception:
                    pass
                finally:
                    dead.set()

            async def _keepalive_loop():
                ka = bytes.fromhex("02" + _region_suffix(region))
                period = 8.0 if mode == "chat" else 3.3
                try:
                    while not dead.is_set():
                        try:
                            await asyncio.wait_for(dead.wait(), timeout=period)
                        except asyncio.TimeoutError:
                            pass
                        if dead.is_set():
                            break
                        writer.write(ka)
                        await writer.drain()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    pass

            reader_task = asyncio.create_task(_reader_loop())
            ka_task = asyncio.create_task(_keepalive_loop())
            job["sessions"] += 1
            job["_online_sockets"] += 1
            acc.sessions += 1
            acc.active_sockets += 1
            acc.last_used = time.time()
            self._total_sessions += 1
            try:
                writer.write(auth)
                await writer.drain()
                # wait for server boot push (or short fallback)
                await self._wait_any([boot, dead, job["_stop"]], 1.2)
                if dead.is_set() and stats["frames"] == 0:
                    self._note_job_error(job, f"{mode} auth rejected/closed")
                    return "auth_fail"
                if job["_stop"].is_set() or time.time() >= deadline:
                    return "stopped"
                if dead.is_set():
                    return "closed"
                await self._sleep_or_stop(job, 0.25)
                if dead.is_set():
                    return "closed"
                if job["_stop"].is_set() or time.time() >= deadline:
                    return "stopped"
                # server dedups repeated identical join requests (same badge), so
                # rotate badges per packet to keep each request fresh
                badge_order = list(BADGES)
                random.shuffle(badge_order)
                sent_here = 0
                limit = 1 if probe else self.burst_limit
                while (sent_here < limit and not job["_stop"].is_set()
                       and not dead.is_set() and (probe or not job["_standby"].is_set())
                       and time.time() < deadline):
                    badge = badge_order[sent_here % len(badge_order)]
                    pkt = build_join_packet(bot_uid, job["target"], ld["key"], ld["iv"],
                                            region=region, name="MASJON", badge=badge)
                    try:
                        writer.write(pkt)
                        await writer.drain()
                    except Exception:
                        return "closed"
                    sent_here += 1
                    job["sent"] += 1
                    job[f"sent_{mode}"] = int(job.get(f"sent_{mode}") or 0) + 1
                    acc.sent += 1
                    self._total_sent += 1
                    if probe:
                        # طلب واحد فقط + انتظار الرد (ACK 33 ولا كود 42) قبل تسكير الجلسة
                        await self._wait_any([resp, dead, job["_stop"]], 1.8)
                        return "probe"
                    if sent_here >= limit:
                        break
                    woke = await self._wait_any([job["_stop"], dead], job["interval"])
                    if job["_stop"].is_set():
                        return "stopped"
                    if dead.is_set():
                        return "closed"
                    if job["_standby"].is_set():
                        return "standby"
                    if time.time() >= deadline:
                        return "stopped"
                if (not probe) and job["_standby"].is_set():
                    return "standby"
                return "burst_done" if sent_here >= limit else "stopped"
            finally:
                job["_online_sockets"] = max(0, int(job.get("_online_sockets") or 0) - 1)
                acc.active_sockets = max(0, acc.active_sockets - 1)
                for t in (reader_task, ka_task):
                    if t is not None and not t.done():
                        t.cancel()
                for t in (reader_task, ka_task):
                    if t is not None:
                        try:
                            await asyncio.gather(t, return_exceptions=True)
                        except Exception:
                            pass
                try:
                    writer.close()
                except Exception:
                    pass
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self._note_job_error(job, f"{mode} session: {type(e).__name__}: {str(e)[:60]}")
            return "error"

    # ---- account worker ----
    async def _account_worker(self, job, acc, start_delay=0.0):
        if start_delay > 0:
            if not await self._sleep_or_stop(job, start_delay):
                return
        modes = self.modes
        while not job["_stop"].is_set() and time.time() < job["ends_at"]:
            if job["_standby"].is_set():
                if not await self._standby_wait(job, acc):
                    return
                continue
            ld, fetched_at = await self._get_login(acc, job=job)
            if not ld:
                if not await self._sleep_or_stop(job, 2.0):
                    return
                continue
            ttl = max(60, self.session_refresh - self.session_refresh_margin)
            deadline = min(job["ends_at"], fetched_at + ttl)
            relogin = asyncio.Event()

            async def _mode_loop(mode):
                first = True
                while (not job["_stop"].is_set() and not relogin.is_set()
                       and not job["_standby"].is_set() and time.time() < deadline):
                    if not first:
                        job["reconnects"] += 1
                    first = False
                    try:
                        reason = await self._run_socket_session(job, acc, ld, mode, deadline)
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        self._note_job_error(job, f"{mode}: {type(e).__name__}: {str(e)[:60]}")
                        reason = "error"
                    if job["_standby"].is_set():
                        return
                    if reason == "auth_fail":
                        relogin.set()
                        return
                    if reason in ("stopped", "bad_addr"):
                        return
                    pause = 0.15 if reason == "burst_done" else self.reconnect_delay
                    if reason == "connect_error":
                        pause = min(2.0, max(self.reconnect_delay, 0.8))
                    if not await self._sleep_or_stop(job, pause):
                        return
                    if relogin.is_set() or time.time() >= deadline:
                        return

            tasks = [asyncio.create_task(_mode_loop(m)) for m in modes]
            try:
                remain = max(0.1, deadline - time.time())
                await asyncio.wait(tasks, timeout=remain, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for t in tasks:
                    if not t.done():
                        t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            if relogin.is_set():
                self._invalidate_login(ld.get("bot_uid"))
                self._invalidate_login(acc.cfg_uid)
                if not await self._sleep_or_stop(job, 0.8):
                    return
            elif job["_stop"].is_set() or time.time() >= job["ends_at"]:
                return
            else:
                if job["_standby"].is_set():
                    continue
                # one socket mode ended early (e.g. missing addr); brief pause and retry
                if not await self._sleep_or_stop(job, min(1.0, self.reconnect_delay + 0.3)):
                    return

    # ---- job management ----
    def _active_jobs(self):
        return [j for j in self.jobs.values() if j.get("running")]

    @staticmethod
    def public_job(j):
        return {k: j.get(k) for k in (
            "job_id", "target", "duration", "interval", "running", "accounts",
            "sent", "acked", "frames", "rejected", "error_codes", "bg_frames",
            "sessions", "reconnects", "standby", "standby_since",
            "standby_events", "standby_resumes", "code42_streak", "last_ack_at",
            "online_sessions", "started_at", "ends_at", "finished_at",
            "last_error", "error")}

    def _new_job_id(self):
        self._seq += 1
        return f"j{int(time.time() * 1000)}-{self._seq}"

    def start_job(self, target, duration=None, interval=None):
        target = str(target).strip()
        for j in self._active_jobs():
            if str(j.get("target")) == target:
                return j, True
            raise RuntimeError(f"join spam already running for target {j.get('target')}")
        if not self.accounts:
            raise RuntimeError("no join-spam accounts configured")
        dur = self.duration if duration is None else float(duration)
        dur = max(1.0, min(dur, 24 * 3600.0))
        iv = self.interval if interval is None else float(interval)
        iv = max(0.2, min(iv, 60.0))
        now = time.time()
        jid = self._new_job_id()
        job = {
            "job_id": jid, "target": target, "duration": dur, "interval": iv,
            "running": True, "accounts": len(self.accounts),
            "sent": 0, "acked": 0, "frames": 0, "rejected": 0,
            "error_codes": {}, "bg_frames": 0, "other_frames": 0,
            "sent_online": 0, "acked_online": 0, "sent_chat": 0, "acked_chat": 0,
            "rejected_online": 0, "rejected_chat": 0,
            "sessions": 0, "reconnects": 0, "online_sessions": 0,
            "standby": False, "standby_since": None, "standby_events": 0,
            "standby_resumes": 0, "code42_streak": 0, "last_ack_at": None,
            "errors": {}, "last_error": None, "error": None,
            "started_at": now, "ends_at": now + dur, "finished_at": None,
            "_stop": asyncio.Event(), "_task": None, "_workers": [],
            "_online_sockets": 0,
            "_standby": asyncio.Event(), "_resume": asyncio.Event(),
            "_probe_uid": self.accounts[0].cfg_uid if self.accounts else None,
            "_probe_next_at": 0.0,
        }
        self.jobs[jid] = job
        self.job_order.append(jid)
        if len(self.job_order) > 80:
            for old in self.job_order[:-80]:
                j = self.jobs.get(old)
                if j and not j.get("running"):
                    self.jobs.pop(old, None)
            self.job_order = self.job_order[-80:]
        job["_task"] = asyncio.create_task(self._job_loop(job))
        return job, False

    async def _job_loop(self, job):
        try:
            workers = []
            for i, acc in enumerate(self.accounts):
                delay = min(2.5, i * self.start_stagger) if self.start_stagger else 0.0
                t = asyncio.create_task(self._account_worker(job, acc, delay))
                workers.append(t)
                job["_workers"].append(t)
            remain = max(0.0, job["ends_at"] - time.time())
            try:
                await asyncio.wait_for(job["_stop"].wait(), timeout=remain)
            except asyncio.TimeoutError:
                pass
        except asyncio.CancelledError:
            pass
        except Exception as e:
            job["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        finally:
            job["_stop"].set()
            workers = list(job.get("_workers") or [])
            for t in workers:
                if not t.done():
                    t.cancel()
            if workers:
                try:
                    await asyncio.wait_for(
                        asyncio.gather(*workers, return_exceptions=True), timeout=4.0)
                except Exception:
                    pass
            job["running"] = False
            job["standby"] = False
            job["standby_since"] = None
            job["_standby"].clear()
            job["_resume"].set()
            job["finished_at"] = time.time()
            job["online_sessions"] = 0
            self.log(f"join job finished job={job['job_id']} target={job['target']} "
                     f"sent={job['sent']} acked={job['acked']} frames={job['frames']} "
                     f"rejected={job['rejected']} bg={job.get('bg_frames', 0)} "
                     f"err_codes={dict(job.get('error_codes') or {})} sessions={job['sessions']} "
                     f"standby_events={job.get('standby_events', 0)} "
                     f"standby_resumes={job.get('standby_resumes', 0)} "
                     f"reconnects={job['reconnects']} elapsed={job['finished_at'] - job['started_at']:.1f}s "
                     f"online={job.get('sent_online', 0)}/{job.get('acked_online', 0)} "
                     f"chat={job.get('sent_chat', 0)}/{job.get('acked_chat', 0)}")

    def stop_job(self, job_id=None, target=None, stop_all=False):
        stopped = []
        if job_id:
            jobs = [self.jobs.get(str(job_id))]
        elif target:
            jobs = [j for j in self._active_jobs() if str(j.get("target")) == str(target)]
        else:
            jobs = list(self._active_jobs())
        for j in jobs:
            if j and j.get("running"):
                j["_stop"].set()
                stopped.append(j["job_id"])
        return stopped

    async def run_once(self, target):
        """Start a tiny job (1 send per socket/account) and wait for it to finish."""
        job, existed = self.start_job(target, duration=1.0, interval=max(0.2, self.interval))
        t = job.get("_task")
        if t is not None:
            try:
                await asyncio.wait_for(asyncio.shield(t), timeout=30)
            except Exception:
                pass
        return self.public_job(job)

    async def shutdown(self):
        for j in list(self._active_jobs()):
            j["_stop"].set()
        for j in list(self.jobs.values()):
            t = j.get("_task")
            if t is not None and not t.done():
                try:
                    await asyncio.wait_for(asyncio.shield(t), timeout=2.0)
                except Exception:
                    t.cancel()
        self.logins.clear()

    # ---- status ----
    def pool_status(self):
        now = time.time()
        fresh = sum(1 for a in self.accounts if self._cache_fresh(self.logins.get(a.cfg_uid), now))
        active = self._active_jobs()
        online = sum(int(j.get("_online_sockets") or 0) for j in active)
        errs = {}
        for a in self.accounts:
            if a.last_error:
                errs[a.last_error[:80]] = errs.get(a.last_error[:80], 0) + 1
        return {
            "enabled": True, "total": len(self.accounts),
            "accounts": len(self.accounts), "logins_cached": fresh,
            "active_jobs": len(active), "online_sessions": online,
            "standby_jobs": sum(1 for j in active if j.get("standby")),
            "errors": dict(sorted(errs.items(), key=lambda kv: -kv[1])[:10]),
        }

    def status(self):
        st = self.pool_status()
        st["enabled"] = bool(self.accounts) or st.get("enabled", False)
        active = self._active_jobs()
        if active:
            j = active[0]
            st.update({
                "current_job_id": j["job_id"], "current_target": j["target"],
                "sent": j["sent"], "acked": j["acked"], "frames": j["frames"],
                "rejected": j["rejected"], "error_codes": dict(j.get("error_codes") or {}),
                "bg_frames": int(j.get("bg_frames") or 0),
                "last_error": j.get("last_error"),
                "online_sessions": int(j.get("_online_sockets") or 0),
                "standby": bool(j.get("standby")),
                "standby_since": j.get("standby_since"),
                "standby_events": int(j.get("standby_events") or 0),
                "standby_resumes": int(j.get("standby_resumes") or 0),
            })
        st["sent_total"] = self._total_sent
        st["acked_total"] = self._total_acked
        st["sessions_total"] = self._total_sessions
        st["error_codes_total"] = dict(self._error_codes)
        return st
