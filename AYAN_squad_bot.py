"""
AYAN SQUAD BOT
==============
Telegram  ->  just send a UID  ->  game accounts make 5-player squads and
send squad invites to that UID: ONE invite every second, one account after
another (serial), for 60 seconds. After 60 seconds it stops by itself
(or earlier with /stop <uid>).

All accounts stay online, but only a small WINDOW of them (default 7) is
"active" - standing in a ready 5-player squad - at any moment. They invite
one after another, one per second. The moment the first account has invited,
the next account in the line starts getting ready, and the account that just
invited leaves its squad and goes to the END of the line. So the line keeps
moving: account 1, 2, 3 ... 60, then account 1 again.

Start with:  python main.py
"""

import asyncio
import html
import json
import os
import re
import sys
import time
from collections import deque

import aiohttp
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

import AYAN_core as login_engine
from AYAN_xC4 import OpEnSq_new, cHSq_new, SEnd_InV_new, ExiT

HERE = os.path.dirname(os.path.abspath(__file__))
ROUNDS = 5000000                 # rounds per run; every round = 1 invite from each server, max 2
ROUND_GAP = 1.0            # seconds between rounds (5 rounds = 10 seconds)
MAX_PER_RUN = 5000000000000           # hard limit of invites per run
UID_LOCK_SECONDS = 1    # same UID only once per hour
LOCK_FILE = os.path.join(HERE, "uid_locks.json")
CONFIG_FILE = os.path.join(HERE, "YOUR_UID_AND_PASSWORD.json")
USERS_FILE = os.path.join(HERE, "bot_users.json")      # everybody who used the bot (+ ban list)

SESSION_MAX_SECONDS = 7 * 60 * 60   # re-login every 7h (token refresh)
QUEUE_TIMEOUT = 90                  # max seconds a request waits for a free account
INVITE_INTERVAL = 1                 # one new invite every second (config can change it)
AUTO_SECONDS = 60                   # auto invite stops by itself after this many seconds
UID_COOLDOWN = 30                   # after a run ends by itself, the same UID must wait this long
MAX_SESSIONS_PER_USER = 300909007655433467           # how many UIDs one Telegram user can keep running at once
BUSY_MSG = "All accounts are busy."
OFFLINE_MSG = "No game account is online right now."
PENDING_TTL = 120                   # seconds the bot waits for the UID after a bare /5
LOGIN_STAGGER = 0.4                 # seconds between starting each account's login
LOGIN_PARALLEL = 6                  # how many accounts may log in at the same time
READY_REFRESH = 300                 # a ready squad that waited this long is rebuilt
ACTIVE_WINDOW = 7                   # how many accounts are kept ready (active) in front of the line
PREPARE_STEP = 1.2                  # seconds the bot waits after each squad packet while getting ready


def log(tag, msg):
    print(f"[{time.strftime('%H:%M:%S')}] [{tag}] {msg}", flush=True)


# ═══════════════════════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════════════════════

def _is_placeholder(value):
    return not value or str(value).strip().upper().startswith("PASTE")


def _admin_ids(raw):
    ids = set()
    for x in (raw if isinstance(raw, list) else [raw]):
        try:
            ids.add(int(str(x).strip()))
        except (TypeError, ValueError):
            pass
    return ids


def _channel_name(raw):
    name = str(raw or "").strip()
    for prefix in ("https://t.me/", "http://t.me/", "t.me/", "@"):
        if name.lower().startswith(prefix):
            name = name[len(prefix):]
    return name.strip("/ ")


def load_config(need_token=True):
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except FileNotFoundError:
        raise RuntimeError("YOUR_UID_AND_PASSWORD.json not found.")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON in YOUR_UID_AND_PASSWORD.json: {exc}")

    default_region = str(cfg.get("region", "BD")).strip() or "BD"
    login_mode = str(cfg.get("login_mode", "auto")).strip().lower()
    if login_mode not in ("auto", "main", "alt"):
        login_mode = "auto"

    raw_accounts = list(cfg.get("accounts") or [])
    env_accounts = os.environ.get("ACCOUNTS_JSON", "").strip()      # e.g. on Railway: keeps passwords out of GitHub
    if env_accounts:
        try:
            parsed = json.loads(env_accounts)
            raw_accounts = list(parsed.get("accounts", []) if isinstance(parsed, dict) else parsed)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"ACCOUNTS_JSON variable is not valid JSON: {exc}")
    # old single-account format still works
    if not raw_accounts and cfg.get("uid"):
        raw_accounts = [{"uid": cfg.get("uid"), "pass": cfg.get("pass")}]

    accounts, seen = [], set()
    for item in raw_accounts:
        uid = str(item.get("uid", "")).strip()
        pw = str(item.get("pass") or item.get("password") or "").strip()
        if _is_placeholder(uid) or _is_placeholder(pw):
            continue
        if uid in seen:
            continue
        seen.add(uid)
        region = str(item.get("region") or default_region).strip() or "BD"
        accounts.append((uid, pw, region))

    if not accounts:
        raise RuntimeError("No account found. Put your UID/password in YOUR_UID_AND_PASSWORD.json -> accounts.")

    token = os.environ.get("TELEGRAM_BOT_TOKEN") or str(cfg.get("telegram_token", "")).strip()
    if need_token and _is_placeholder(token):
        raise RuntimeError("Telegram bot token missing. Put it in YOUR_UID_AND_PASSWORD.json -> telegram_token.")

    def _num(key, default, lo, hi):
        try:
            return max(lo, min(hi, float(cfg.get(key, default))))
        except (TypeError, ValueError):
            return default

    remotes = []
    for r in cfg.get("remote_servers") or []:
        url = str(r.get("url", "")).strip().rstrip("/")
        secret = str(r.get("secret", "")).strip()
        if _is_placeholder(url) or _is_placeholder(secret):
            continue
        if not url.lower().startswith("http"):
            url = "http://" + url
        remotes.append({"name": str(r.get("name") or f"Server {len(remotes) + 2}"), "url": url, "secret": secret})

    try:
        worker_port = int(os.environ.get("PORT") or os.environ.get("SERVER_PORT") or cfg.get("worker_port", 8080))
    except (TypeError, ValueError):
        worker_port = 8080

    settings = {
        "remotes": remotes,
        "worker_secret": (os.environ.get("WORKER_SECRET") or str(cfg.get("worker_secret", ""))).strip(),
        "worker_port": worker_port,
        "interval": _num("invite_interval_seconds", INVITE_INTERVAL, 0.5, 60),
        "duration": _num("auto_invite_seconds", AUTO_SECONDS, 5, 3600),
        "cooldown": _num("uid_cooldown_seconds", UID_COOLDOWN, 0, 3600),
        "per_user": int(_num("max_sessions_per_user", MAX_SESSIONS_PER_USER, 1, 20)),
        "login_parallel": int(_num("login_parallel", LOGIN_PARALLEL, 1, 20)),
        "window": int(_num("active_window", ACTIVE_WINDOW, 2, 30)),
        "admins": _admin_ids(cfg.get("admin_ids")),
        "channel": _channel_name(cfg.get("channel", "ayan_talha07")),
        "force_join": bool(cfg.get("force_join", True)),
        "step": _num("prepare_step_seconds", PREPARE_STEP, 0.4, 3),
    }
    return accounts, login_mode, token, settings


# ═══════════════════════════════════════════════════════════════
# AUTH PACKETS (same format as the main bot)
# ═══════════════════════════════════════════════════════════════

def _suffix(region):
    reg = str(region or "BD").upper()
    return "19" if reg in ("ID", "BD") else "14" if reg == "IND" else "15"


def _kb(v):
    if isinstance(v, str):
        try:
            return bytes.fromhex(v)
        except Exception:
            return v.encode()
    return v


def build_online_auth(uid, token, ts, key, iv, region):
    enc = AES.new(_kb(key), AES.MODE_CBC, _kb(iv)).encrypt(pad(token.encode("utf-8"), 16))
    return bytes.fromhex(
        f"73{_suffix(region)}{int(uid):016x}{int(ts):08x}00000000{int(ts):08x}{len(enc):08x}{enc.hex()}"
    )


def build_chat_auth(uid, token, ts, key, iv, region):
    enc = AES.new(_kb(key), AES.MODE_CBC, _kb(iv)).encrypt(pad(token.encode("utf-8"), 16))
    return bytes.fromhex(
        f"92{_suffix(region)}{int(uid):016x}{int(ts):08x}{len(enc):08x}{enc.hex()}"
    )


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


def _proto_top(payload):
    """فك top-level protobuf fields → {field: value} (varint int / bytes)."""
    out = {}
    i, n = 0, len(payload)
    while i < n:
        try:
            key, i = _read_varint(payload, i)
        except Exception:
            break
        fn, wt = key >> 3, key & 7
        if fn <= 0:
            break
        try:
            if wt == 0:
                v, i = _read_varint(payload, i)
            elif wt == 1:
                if i + 8 > n:
                    break
                v = payload[i:i + 8]
                i += 8
            elif wt == 2:
                ln, i = _read_varint(payload, i)
                if ln < 0 or i + ln > n:
                    break
                v = bytes(payload[i:i + ln])
                i += ln
            elif wt == 5:
                if i + 4 > n:
                    break
                v = payload[i:i + 4]
                i += 4
            else:
                break
        except Exception:
            break
        if fn not in out:
            out[fn] = v
    return out


async def keepalive(writer, region, interval):
    ka = bytes.fromhex("02" + _suffix(region))
    try:
        while not writer.is_closing():
            writer.write(ka)
            await writer.drain()
            await asyncio.sleep(interval)
    except (asyncio.CancelledError, Exception):
        return


# ═══════════════════════════════════════════════════════════════
# ONE GAME ACCOUNT
# ═══════════════════════════════════════════════════════════════

_LOGIN_SEM = None


class Account:
    def __init__(self, uid, password, region, login_mode):
        self.cfg_uid = uid
        self.password = password
        self.cfg_region = region
        self.login_mode = login_mode

        self.online = False
        # state: idle (waiting in the line, not in a squad) -> preparing (building the squad)
        #        -> ready (5-player squad waiting) -> busy (inviting / leaving) -> idle (back of the line)
        self.state = "idle"
        self.ready_at = 0.0
        self.retry_at = 0.0
        self.last_used = 0.0
        self.last_error = "not started yet"
        self.last_prepare_error = ""
        self.last_prepare_at = 0.0
        self.last_ready_at = 0.0
        self.prepare_ok = 0
        self.prepare_failures = 0
        self.rx_frames = 0
        self.last_rx_at = 0.0
        self.last_packet_types = []
        self.last_packet_meta = []
        self.name = uid
        self.bot_uid = None
        self.region = region
        self.key = None
        self.iv = None
        self.writer = None
        self._rx = None
        self._boot = None

    # ---- login -------------------------------------------------
    async def _login(self):
        global _LOGIN_SEM
        if _LOGIN_SEM is None:
            _LOGIN_SEM = asyncio.Semaphore(LOGIN_PARALLEL)
        async with _LOGIN_SEM:
            return await self._login_inner()

    async def _login_inner(self):
        result = None
        if self.login_mode in ("auto", "main"):
            try:
                result = await login_engine.do_login(self.cfg_uid, self.password, self.cfg_region)
            except Exception as e:
                log(self.cfg_uid, f"login error: {e}")
        if not result and self.login_mode in ("auto", "alt"):
            try:
                import AYAN_login_alt
                result = await AYAN_login_alt.do_login(self.cfg_uid, self.password, self.cfg_region)
            except Exception as e:
                log(self.cfg_uid, f"alt login error: {e}")
        return result

    # ---- one online session -------------------------------------
    async def _read_loop(self, reader):
        """يقرا فريمات السيرفر [type 1B][len 4B BE][payload] ويحطهم في queue."""
        buf = bytearray()
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                buf.extend(data)
                while len(buf) >= 5:
                    ftype = buf[0]
                    flen = int.from_bytes(buf[1:5], "big")
                    if flen > 2_000_000:
                        buf.clear()
                        break
                    if len(buf) < 5 + flen:
                        break
                    payload = bytes(buf[5:5 + flen])
                    del buf[:5 + flen]
                    self.rx_frames += 1
                    self.last_rx_at = time.time()
                    if len(self.last_packet_types) < 24:
                        self.last_packet_types.append(int(ftype))
                    if len(self.last_packet_meta) < 12:
                        self.last_packet_meta.append(f"{ftype:#04x}:{flen}")
                    if self._boot is not None and (ftype == 0x1d or flen > 1000):
                        self._boot.set()
                    if self._rx is not None:
                        try:
                            self._rx.put_nowait((ftype, payload))
                        except asyncio.QueueFull:
                            try:
                                self._rx.get_nowait()
                                self._rx.put_nowait((ftype, payload))
                            except Exception:
                                pass
        except asyncio.CancelledError:
            raise
        except Exception as e:
            if self.online:
                self.last_error = f"read error: {str(e)[:60]}"

    async def _session(self):
        self.last_error = "logging in..."
        result = await self._login()
        if not result:
            self.last_error = "login failed (wrong UID/password, or the login server refused it)"
            log(self.cfg_uid, "login failed (wrong UID/password?) - retrying in 30s")
            await asyncio.sleep(30)
            return

        self.bot_uid = result["bot_uid"]
        self.region = result["region"]
        self.key, self.iv = result["key"], result["iv"]
        self.name = result.get("account_name") or self.bot_uid
        ts = int(result["timestamp"])

        chat_task = None
        ka_task = None
        reader_task = None
        writer = None
        try:
            # chat server (kept connected like the normal bot; failure is not fatal)
            try:
                chat_auth = build_chat_auth(self.bot_uid, result["token"], ts, self.key, self.iv, self.region)
                chat_task = asyncio.create_task(
                    self._hold_chat(result["chat_ip"], result["chat_port"], chat_auth))
                await asyncio.sleep(1)
            except Exception as e:
                log(self.cfg_uid, f"chat connect skipped: {e}")

            reader, writer = await asyncio.open_connection(result["online_ip"], int(result["online_port"]))
            writer.write(build_online_auth(self.bot_uid, result["token"], ts, self.key, self.iv, self.region))
            await writer.drain()
            self.writer = writer
            self._rx = asyncio.Queue(maxsize=2000)
            self._boot = asyncio.Event()
            self.rx_frames = 0
            self.last_rx_at = time.time()
            self.last_packet_types = []
            self.last_packet_meta = []
            reader_task = asyncio.create_task(self._read_loop(reader))
            ka_task = asyncio.create_task(keepalive(writer, self.region, 3.3))
            # نستنى أول config push من السيرفر قبل ما نعتبرو الحساب واجد (باش OpEnSq ما يروحش بكري)
            try:
                await asyncio.wait_for(self._boot.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                log(self.cfg_uid, "boot: no config push within 3s (continuing)")
            if reader_task.done():
                raise RuntimeError("game server closed the connection")
            self.state = "idle"
            self.online = True
            self.last_error = ""
            self.last_prepare_error = ""
            log(self.cfg_uid, f"ONLINE  uid={self.bot_uid} name={self.name} region={self.region} "
                              f"(boot_frames={len(self.last_packet_types)} rx={self.rx_frames} "
                              f"meta={self.last_packet_meta})")
            await reader_task
            self.last_error = "game server closed the connection"
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.last_error = f"session error: {str(e)[:70]}"
        finally:
            self.online = False
            self.state = "idle"
            self.writer = None
            self._rx = None
            self._boot = None
            for t in (ka_task, reader_task, chat_task):
                if t:
                    t.cancel()
            if writer is not None:
                try:
                    writer.close()
                except Exception:
                    pass
            log(self.cfg_uid, "OFFLINE (will reconnect)")

    async def _hold_chat(self, ip, port, auth):
        reader, writer = await asyncio.open_connection(ip, int(port))
        writer.write(auth)
        await writer.drain()
        ka = asyncio.create_task(keepalive(writer, self.region, 8.0))
        try:
            while True:
                data = await reader.read(9999)
                if not data:
                    break
        finally:
            ka.cancel()
            try:
                writer.close()
            except Exception:
                pass

    async def run(self):
        """Keep this account online forever."""
        while True:
            try:
                await asyncio.wait_for(self._session(), timeout=SESSION_MAX_SECONDS)
            except asyncio.TimeoutError:
                log(self.cfg_uid, "session refresh")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.last_error = f"error: {str(e)[:80]}"
                log(self.cfg_uid, f"error: {e}")
            await asyncio.sleep(8)

    def _drain_rx(self):
        if self._rx is None:
            return
        while True:
            try:
                self._rx.get_nowait()
            except Exception:
                break

    async def _wait_frame(self, pred, timeout, seen=None):
        """يستنى فريم من queue يطابق pred(ftype, payload) حتى timeout."""
        deadline = time.time() + max(0.0, float(timeout))
        while True:
            remain = deadline - time.time()
            if remain <= 0:
                return None
            if self._rx is None:
                if not self.online and self.writer is None:
                    return None
                await asyncio.sleep(min(0.05, remain))
                continue
            try:
                ft, pl = await asyncio.wait_for(self._rx.get(), timeout=min(0.25, remain))
            except asyncio.TimeoutError:
                if not self.online and self.writer is None:
                    return None
                continue
            if seen is not None and len(seen) < 16:
                try:
                    if ft == 0x05:
                        tp = _proto_top(pl)
                        seen.append(f"05:{len(pl)}:{ {k: (v if isinstance(v, int) else 'b' + str(len(v))) for k, v in tp.items()} }")
                    else:
                        seen.append(f"{ft:#04x}:{len(pl)}")
                except Exception:
                    seen.append(f"{ft:#04x}:{len(pl)}")
            try:
                if pred(ft, pl):
                    return ft, pl
            except Exception:
                continue

    # ---- the 5 player squad -----------------------------------
    async def _send(self, pkt):
        if not pkt or not self.writer:
            raise RuntimeError("account went offline")
        self.writer.write(pkt)
        await self.writer.drain()

    async def _prepare(self, step):
        """Open a squad (مع تأكيد رد السيرفر) ثم حوّلو لـ5 لاعبين قبل ما نعلنو ready."""
        step = float(step or 1.2)
        self.last_prepare_at = time.time()
        if not (self.online and self.writer):
            raise RuntimeError("account went offline")
        my_uid = int(self.bot_uid)

        def _is_open(ft, pl):
            if ft != 0x05:
                return False
            top = _proto_top(pl)
            return top.get(1) == my_uid and top.get(4) == 1

        opened = False
        for attempt in range(3):
            if not (self.online and self.writer):
                raise RuntimeError("account went offline")
            if attempt > 0:
                # خرج من أي سكواد قديم/معلّق قبل إعادة المحاولة
                try:
                    await self._send(await ExiT(my_uid, self.key, self.iv))
                except Exception:
                    pass
                await asyncio.sleep(0.9)
                if not (self.online and self.writer):
                    raise RuntimeError("account went offline")
            self._drain_rx()
            seen = []
            await self._send(await OpEnSq_new(self.key, self.iv, self.region))
            got = await self._wait_frame(_is_open, timeout=max(3.0, step * 2.0), seen=seen)
            if got is not None:
                opened = True
                break
            if self.prepare_failures < 2:
                log(self.cfg_uid, f"OpEnSq attempt {attempt + 1} no open: seen={seen} "
                                  f"rx={self.rx_frames} last_rx_age={time.time() - (self.last_rx_at or 0):.1f}s")
            await asyncio.sleep(0.6)
        if not opened:
            self.prepare_failures += 1
            self.last_prepare_error = "squad create failed: no server confirmation (OpEnSq)"
            self.state = "idle"
            self.retry_at = time.time() + 4
            raise RuntimeError(self.last_prepare_error)

        # السكواد راه موجود → نحوّلوه لـ5 لاعبين (مع انتظار رد السيرفر)
        self._drain_rx()
        await self._send(await cHSq_new(5, my_uid, self.key, self.iv, self.region))
        await self._wait_frame(
            lambda ft, pl: ft == 0x05 and _proto_top(pl).get(1) == my_uid
            and _proto_top(pl).get(4) in (1, 18),
            timeout=max(1.5, step * 1.3))
        if not (self.online and self.writer):
            raise RuntimeError("account went offline")
        self.state = "ready"
        self.ready_at = time.time()
        self.last_ready_at = self.ready_at
        self.last_prepare_error = ""
        self.prepare_ok += 1
        log(self.cfg_uid, f"SQUAD ready uid={my_uid} (verified open)")

    async def send_invite(self, target_uid, tries=1):
        """Squad is already waiting -> invite (instant), then leave. The pool sets state=busy before calling."""
        if not (self.online and self.writer):
            raise RuntimeError("account went offline")
        for i in range(tries):
            await self._send(await SEnd_InV_new(5, target_uid, self.key, self.iv, self.region))
            await asyncio.sleep(0.8 if i == tries - 1 else 1.0)
        # bot leaves -> the invited player becomes captain
        await self._send(await ExiT(int(self.bot_uid), self.key, self.iv))
        await asyncio.sleep(0.7)


# ═══════════════════════════════════════════════════════════════
# ACCOUNT POOL
# ═══════════════════════════════════════════════════════════════

class Pool:
    """The line of accounts. Only the first `window` accounts of the line are kept ready."""

    def __init__(self, accounts, window=ACTIVE_WINDOW, step=PREPARE_STEP):
        self.accounts = accounts
        self.window = window
        self.step = step
        self.rotation = deque()      # the line: front = next to invite
        self.waiting = 0

    # ---- numbers for /status ----
    def counts(self):
        online = sum(1 for a in self.accounts if a.online)
        busy = sum(1 for a in self.accounts if a.online and a.state == "busy")
        return online, busy, len(self.accounts)

    def ready_count(self):
        return sum(1 for a in self.accounts if a.online and a.state == "ready")

    def preparing_count(self):
        return sum(1 for a in self.accounts if a.online and a.state == "preparing")

    def error_summary(self):
        """{reason: how many accounts have it} — offline errors + online accounts failing to build squads."""
        out = {}
        for a in self.accounts:
            if not a.online:
                key = a.last_error or "unknown"
                out[key] = out.get(key, 0) + 1
            elif a.state == "idle" and getattr(a, "last_prepare_error", ""):
                key = a.last_prepare_error[:90]
                out[key] = out.get(key, 0) + 1
        return out

    def prepare_error_summary(self):
        out = {}
        for a in self.accounts:
            if a.online and a.state == "idle" and getattr(a, "last_prepare_error", ""):
                key = a.last_prepare_error[:90]
                out[key] = out.get(key, 0) + 1
        return out

    # ---- the line ----
    def _sync(self):
        now = time.time()
        self.rotation = deque(a for a in self.rotation if a.online)
        inline = {id(a) for a in self.rotation}
        for a in self.accounts:
            if a.online and a.state == "idle" and id(a) not in inline and now >= a.retry_at:
                self.rotation.append(a)          # new / returning accounts join at the back

    async def _prep(self, acc, refresh=False):
        try:
            if refresh:
                try:
                    await acc._send(await ExiT(int(acc.bot_uid or 0), acc.key, acc.iv))
                except Exception:
                    pass
                await asyncio.sleep(1.0)
            await acc._prepare(self.step)
        except Exception as e:
            acc.state = "idle"
            acc.retry_at = time.time() + 3
            acc.last_error = f"squad prepare failed: {str(e)[:60]}"
            log(acc.cfg_uid, f"prepare failed: {e}")
            try:
                self.rotation.remove(acc)         # a broken account must not block the front of the line
            except ValueError:
                pass

    async def pump(self):
        """Keeps the first `window` accounts of the line ready; everybody behind them waits idle."""
        while True:
            try:
                self._sync()
                now = time.time()
                for i, acc in enumerate(self.rotation):
                    if i >= self.window:
                        break
                    if acc.state == "idle":
                        acc.state = "preparing"
                        asyncio.create_task(self._prep(acc))
                    elif acc.state == "ready" and now - acc.ready_at > READY_REFRESH:
                        acc.state = "preparing"
                        asyncio.create_task(self._prep(acc, refresh=True))
            except Exception as e:
                log("POOL", f"pump error: {e}")
            await asyncio.sleep(0.1)

    async def acquire(self, timeout=QUEUE_TIMEOUT):
        """Takes the FIRST ready account of the line (serial order)."""
        deadline = time.time() + timeout
        self.waiting += 1
        try:
            while True:
                for acc in self.rotation:
                    if acc.online and acc.state == "ready":
                        self.rotation.remove(acc)     # leaves the line while it invites
                        acc.state = "busy"            # no await between check & set -> race-free
                        return acc
                if time.time() >= deadline:
                    return None
                await asyncio.sleep(0.1)
        finally:
            self.waiting -= 1

    def release(self, acc):
        """After inviting the account goes to the BACK of the line."""
        acc.last_used = time.time()
        acc.state = "idle"
        if acc.online and acc not in self.rotation:
            self.rotation.append(acc)

    async def invite(self, target_uid, tries=3, wait=QUEUE_TIMEOUT):
        """returns (ok, account_or_None, error_text)"""
        if not any(a.online for a in self.accounts):
            return False, None, OFFLINE_MSG
        acc = await self.acquire(wait)
        if not acc:
            return False, None, BUSY_MSG
        try:
            await acc.send_invite(target_uid, tries)
            return True, acc, ""
        except Exception as e:
            return False, acc, str(e)[:120]
        finally:
            self.release(acc)


# ═══════════════════════════════════════════════════════════════
# TELEGRAM FRONT-END (plain Bot API, long polling)
# ═══════════════════════════════════════════════════════════════

CMD_RE = re.compile(r"^/5(?:@\w+)?(?:\s+(\S+))?\s*$", re.IGNORECASE)
STOP_RE = re.compile(r"^/stop(?:@\w+)?(?:\s+(\S+))?\s*$", re.IGNORECASE)
UID_RE = re.compile(r"^\d{5,12}$")          # accepted after /5
PLAIN_UID_RE = re.compile(r"^\d{8,12}$")    # a message that is only a UID (no command needed)

HELP_TEXT = (
    "🎮 <b>5 Player Squad Invite Bot</b>\n\n"
    "Just send your <b>UID</b> (numbers only):\n"
    "<code>1234567890</code>\n\n"
    "Both servers invite at the same time for about 10 seconds (max 10 invites). "
    "The same UID can be used again after 1 hour.\n\n"
    "Stop early: <code>/stop 1234567890</code>\n"
    "<code>/status</code> shows accounts online and running invites."
)


# ═══════════════════════════════════════════════════════════════
# BACKENDS: this server (local pool) + optional second/third servers (workers)
# ═══════════════════════════════════════════════════════════════

class LocalBackend:
    """The accounts running inside this program."""

    def __init__(self, pool, name="Server 1"):
        self.pool = pool
        self.name = name
        self.last_used = 0.0

    def ready_count(self):
        return self.pool.ready_count()

    def stats(self):
        on, _b, tot = self.pool.counts()
        return {"online": on, "total": tot, "ready": self.pool.ready_count(),
                "preparing": self.pool.preparing_count(), "reachable": True, "error": ""}

    async def invite(self, uid):
        ok, acc, err = await self.pool.invite(uid, tries=1, wait=0)     # never waits
        return ok, (acc.name if acc else ""), (acc.bot_uid if acc else ""), err


class RemoteBackend:
    """Another server (AYAN_worker.py running on a second hosting). Same Telegram bot calls it over HTTP."""

    def __init__(self, name, url, secret):
        self.name = name
        self.url = url
        self.secret = secret
        self.last_used = 0.0
        self.reachable = False
        self.online = 0
        self.total = 0
        self.ready = 0
        self.preparing = 0
        self.error = "not checked yet"
        self._http = None
        self._warned = False

    def _client(self):
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8),
                                               headers={"X-Secret": self.secret})
        return self._http

    async def _get(self, path):
        async with self._client().get(self.url + path) as r:
            return r.status, await r.json(content_type=None)

    async def _post(self, path, payload):
        async with self._client().post(self.url + path, json=payload) as r:
            return r.status, await r.json(content_type=None)

    def ready_count(self):
        return self.ready if self.reachable else 0

    def stats(self):
        return {"online": self.online, "total": self.total, "ready": self.ready_count(),
                "preparing": self.preparing, "reachable": self.reachable, "error": self.error}

    async def poll(self):
        """Asks the worker for its numbers every second (also tells us if it is down)."""
        while True:
            try:
                code, d = await self._get("/status")
                if code == 401:
                    raise RuntimeError("wrong secret")
                if code != 200:
                    raise RuntimeError(f"HTTP {code}")
                self.online = int(d.get("online", 0))
                self.total = int(d.get("total", 0))
                self.ready = int(d.get("ready", 0))
                self.preparing = int(d.get("preparing", 0))
                if not self.reachable:
                    log("REMOTE", f"{self.name} is reachable: online {self.online}/{self.total}")
                self.reachable = True
                self.error = ""
                self._warned = False
            except asyncio.CancelledError:
                raise
            except Exception as e:
                if self.reachable or not self._warned:
                    log("REMOTE", f"{self.name} unreachable: {str(e)[:80]}")
                    self._warned = True
                self.reachable = False
                self.ready = self.online = 0
                self.error = str(e)[:60] or "no answer"
            await asyncio.sleep(1.0)

    async def invite(self, uid):
        self.ready = max(0, self.ready - 1)        # reserve it so the next tick does not pick the same slot
        try:
            code, d = await self._post("/invite", {"uid": uid})
        except Exception as e:
            log("REMOTE", f"{self.name} invite call failed: {str(e)[:80]}")
            self.reachable = False
            self.ready = 0
            return False, "", "", BUSY_MSG
        if code == 401:
            log("REMOTE", f"{self.name}: wrong secret")
            return False, "", "", BUSY_MSG
        if "ready" in d:
            self.ready = int(d["ready"])
        return bool(d.get("ok")), str(d.get("account", "")), str(d.get("bot_uid", "")), str(d.get("error", ""))


ADMIN_RE = re.compile(r"^/(users|ban|unban)(?:@\w+)?(?:\s+(.+?))?\s*$", re.IGNORECASE)


class UserDB:
    """Everybody who ever used the bot, in the order they first appeared. Saved in bot_users.json."""

    def __init__(self, path):
        self.path = path
        self.users = {}                      # "id" -> {id, username, name, first_seen, banned}
        try:
            with open(path, "r", encoding="utf-8") as f:
                self.users = json.load(f)
        except FileNotFoundError:
            pass
        except Exception as e:
            log("USERS", f"could not read {os.path.basename(path)}: {e}")

    def save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.users, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except Exception as e:
            log("USERS", f"save failed: {e}")

    def touch(self, frm):
        """Remember a Telegram user (called for every message)."""
        key = str(frm["id"])
        name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x).strip() or "-"
        username = frm.get("username") or ""
        rec = self.users.get(key)
        if rec is None:
            self.users[key] = {"id": frm["id"], "username": username, "name": name,
                               "first_seen": time.time(), "banned": False}
            self.save()
        elif rec.get("username") != username or rec.get("name") != name:
            if name != "-":
                rec["name"] = name
            rec["username"] = username
            self.save()

    def is_banned(self, user_id):
        return bool(self.users.get(str(user_id), {}).get("banned"))

    def find(self, key):
        key = key.strip().lstrip("@")
        if key.isdigit():
            return self.users.get(key)
        low = key.lower()
        for rec in self.users.values():
            if (rec.get("username") or "").lower() == low:
                return rec
        return None

    def add_stub(self, user_id):
        key = str(user_id)
        if key not in self.users:
            self.users[key] = {"id": int(user_id), "username": "", "name": "(not seen yet)",
                               "first_seen": time.time(), "banned": False}
        return self.users[key]

    def set_ban(self, user_id, banned):
        self.users[str(user_id)]["banned"] = bool(banned)
        self.save()

    def ordered(self):
        return sorted(self.users.values(), key=lambda r: r.get("first_seen", 0))


def user_label(rec):
    name = html.escape(str(rec.get("name") or "-"))
    uname = f" (@{html.escape(rec['username'])})" if rec.get("username") else ""
    return f"{name}{uname} — <code>{rec['id']}</code>"


class Session:
    def __init__(self, uid, chat_id, user_id):
        self.uid = uid
        self.chat_id = chat_id
        self.user_id = user_id
        self.count = 0
        self.stop = False
        self.reason = ""
        self.task = None
        self.ev = asyncio.Event()      # set -> wakes the loop immediately when stopped


class Telegram:
    def __init__(self, token, pool, settings):
        self.api = f"https://api.telegram.org/bot{token}"
        self.pool = pool
        self.interval = settings["interval"]
        self.duration = settings["duration"]
        self.cooldown = settings["cooldown"]
        self.cooldown_until = {}   # uid -> time until a new run is allowed (saved on disk)
        try:
            with open(LOCK_FILE, "r", encoding="utf-8") as f:
                self.cooldown_until = json.load(f)
        except (OSError, ValueError):
            pass
        self.per_user = settings["per_user"]
        self.http = None
        self.offset = 0
        self.pending = {}          # (chat_id, user_id) -> time (waiting for UID after bare /5)
        self.sessions = {}         # uid -> Session (auto invite running)
        self.backends = [LocalBackend(pool)] + [RemoteBackend(**r) for r in settings.get("remotes", [])]
        self.admins = set(settings["admins"])
        self.channel = settings["channel"]
        self.force_join = settings["force_join"] and bool(self.channel)
        self.db = UserDB(USERS_FILE)
        self.member_ok = {}        # user_id -> time until the "is in channel" answer is trusted

    async def call(self, method, **params):
        try:
            async with self.http.post(f"{self.api}/{method}", json=params) as r:
                return await r.json()
        except Exception as e:
            log("TG", f"{method} failed: {e}")
            return None

    async def say(self, chat_id, text, reply_to=None, markup=None):
        params = dict(chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview=True)
        if markup:
            params["reply_markup"] = markup
        if reply_to:
            params["reply_to_message_id"] = reply_to
            params["allow_sending_without_reply"] = True
        return await self.call("sendMessage", **params)

    def fleet(self):
        """Numbers of ALL servers together."""
        tot = {"online": 0, "total": 0, "ready": 0, "preparing": 0}
        for b in self.backends:
            st = b.stats()
            for k in tot:
                tot[k] += st[k]
        return tot

    def lock_uid(self, uid):
        now = time.time()
        self.cooldown_until = {u: t for u, t in self.cooldown_until.items() if t > now}
        self.cooldown_until[uid] = now + UID_LOCK_SECONDS
        try:
            with open(LOCK_FILE, "w", encoding="utf-8") as f:
                json.dump(self.cooldown_until, f)
        except OSError as e:
            log("LOCK", f"save failed: {e}")

    # ---- one run: each round, both servers invite at the same moment ----
    async def run_session(self, sess, msg_id):
        uid = sess.uid
        errors = []
        try:
            for n in range(ROUNDS):
                if sess.stop:
                    break
                ready = [b for b in self.backends if b.ready_count() > 0]
                ready = ready[:MAX_PER_RUN - sess.count]
                results = await asyncio.gather(*(b.invite(uid) for b in ready), return_exceptions=True)
                for b, res in zip(ready, results):
                    if isinstance(res, BaseException):
                        errors.append(str(res)[:80])
                    elif res[0]:
                        sess.count += 1
                        log("INVITE", f"uid={uid} #{sess.count} from {b.name} / {res[2]}")
                    else:
                        errors.append(res[3])
                if n < ROUNDS - 1:
                    try:
                        await asyncio.wait_for(sess.ev.wait(), timeout=ROUND_GAP)
                    except asyncio.TimeoutError:
                        pass
        except asyncio.CancelledError:
            pass
        finally:
            if self.sessions.get(uid) is sess:
                del self.sessions[uid]
            note = f"\nLast problem: {html.escape(errors[-1])}" if errors else ""
            await self.say(sess.chat_id, f"⏹ Done for <code>{uid}</code>. Invites sent: <b>{sess.count}</b>{note}", msg_id)

    async def start_invites(self, chat_id, user_id, msg_id, uid):
        if uid in self.sessions:
            await self.say(chat_id, f"🔁 Invites are already running for <code>{uid}</code>.\n"
                                    f"Stop: <code>/stop {uid}</code>", msg_id)
            return
        wait = self.cooldown_until.get(uid, 0) - time.time()
        if wait > 0:
            await self.say(chat_id, f"⏱ <code>{uid}</code> was used recently. Please wait {int(wait // 60) + 1} min.", msg_id)
            return
        mine = sum(1 for x in self.sessions.values() if x.user_id == user_id)
        if mine >= self.per_user:
            await self.say(chat_id, f"❌ You already have {mine} running. Use /stop first.", msg_id)
            return
        fl = self.fleet()
        online, total, ready = fl["online"], fl["total"], fl["ready"]
        if not online:
            await self.say(chat_id, "❌ No game account is online right now. Try again soon.", msg_id)
            return
        sess = Session(uid, chat_id, user_id)
        self.sessions[uid] = sess
        self.lock_uid(uid)
        note = ""
        if online < total * 0.5:
            note = f"\n⚠️ Only {online} of {total} accounts are online yet (still logging in), so invites can be slower."
        elif ready == 0:
            note = "\n⏳ Accounts are getting ready, the first invite may take a few seconds."
        await self.say(chat_id, f"⏳ Sending invite to <code>{uid}</code> ...{note}", msg_id)
        sess.task = asyncio.create_task(self.run_session(sess, msg_id))

    async def stop_invites(self, chat_id, user_id, msg_id, arg):
        if arg:
            sess = self.sessions.get(arg)
            if not sess:
                await self.say(chat_id, f"ℹ️ No auto invite is running for <code>{arg}</code>.", msg_id)
                return
            sess.stop = True
            sess.reason = "stopped"
            sess.ev.set()
            return
        mine = [x for x in self.sessions.values() if x.user_id == user_id]
        if not mine:
            await self.say(chat_id, "ℹ️ You have no running invites. Use <code>/stop &lt;uid&gt;</code>.", msg_id)
            return
        for x in mine:
            x.stop = True
            x.reason = "stopped"
            x.ev.set()

    # ---- admin / channel helpers ----
    def is_admin(self, user_id):
        return user_id in self.admins

    async def is_member(self, user_id, fresh=False):
        """True / False, or None when Telegram could not answer."""
        now = time.time()
        if not fresh and self.member_ok.get(user_id, 0) > now:
            return True
        r = await self.call("getChatMember", chat_id="@" + self.channel, user_id=user_id)
        if not r or not r.get("ok"):
            log("TG", f"getChatMember failed: {(r or {}).get('description', 'no answer')}")
            return None
        res = r["result"]
        ok = res.get("status") in ("creator", "administrator", "member") or \
            (res.get("status") == "restricted" and res.get("is_member"))
        if ok:
            self.member_ok[user_id] = now + 300
        else:
            self.member_ok.pop(user_id, None)
        return ok

    async def join_prompt(self, chat_id, msg_id):
        markup = {"inline_keyboard": [
            [{"text": "📢 Join Channel", "url": f"https://t.me/{self.channel}"}],
            [{"text": "✅ I've joined", "callback_data": "verify"}],
        ]}
        await self.say(chat_id, "📢 <b>Please join our channel first</b> to use this bot.\n"
                                "After joining, press <b>✅ I've joined</b>.", msg_id, markup)

    async def admin_command(self, chat_id, msg_id, cmd, arg):
        if cmd == "users":
            users = self.db.ordered()
            banned = sum(1 for u in users if u.get("banned"))
            if not users:
                await self.say(chat_id, "👥 No users yet.", msg_id)
                return
            chunk = f"👥 <b>Total users: {len(users)}</b> (banned: {banned})\n"
            for i, rec in enumerate(users, 1):
                line = f"{i}. {user_label(rec)}{' 🚫' if rec.get('banned') else ''}\n"
                if len(chunk) + len(line) > 3800:
                    await self.say(chat_id, chunk)
                    chunk = ""
                chunk += line
            if chunk:
                await self.say(chat_id, chunk)
            return

        if not arg:
            await self.say(chat_id, f"Use: <code>/{cmd} &lt;user id or @username&gt;</code>", msg_id)
            return
        key = arg.split()[0]
        rec = self.db.find(key)
        if rec is None and cmd == "ban" and key.lstrip("@").isdigit():
            rec = self.db.add_stub(key.lstrip("@"))           # ban an ID that never wrote to the bot yet
        if rec is None:
            await self.say(chat_id, "❓ User not found. Use the numeric ID, or the @username of someone who used the bot.", msg_id)
            return
        if cmd == "ban":
            if int(rec["id"]) in self.admins:
                await self.say(chat_id, "❌ You cannot ban an admin.", msg_id)
                return
            self.db.set_ban(rec["id"], True)
            for sess in list(self.sessions.values()):          # stop whatever this user has running
                if sess.user_id == rec["id"]:
                    sess.stop = True
                    sess.reason = "stopped (user banned)"
                    sess.ev.set()
            await self.say(chat_id, f"🚫 <b>Banned:</b> {user_label(rec)}", msg_id)
        else:
            self.db.set_ban(rec["id"], False)
            await self.say(chat_id, f"✅ <b>Unbanned:</b> {user_label(rec)}", msg_id)

    async def handle_callback(self, cq):
        frm = cq.get("from") or {}
        if frm.get("id") is not None and not frm.get("is_bot"):
            self.db.touch(frm)
        if cq.get("data") != "verify":
            await self.call("answerCallbackQuery", callback_query_id=cq["id"])
            return
        if self.db.is_banned(frm.get("id")) and not self.is_admin(frm.get("id")):
            await self.call("answerCallbackQuery", callback_query_id=cq["id"],
                            text="🚫 You are banned from using this bot.", show_alert=True)
            return
        ok = await self.is_member(frm["id"], fresh=True)
        if ok:
            await self.call("answerCallbackQuery", callback_query_id=cq["id"], text="✅ Verified!")
            chat = (cq.get("message") or {}).get("chat", {}).get("id", frm["id"])
            await self.say(chat, "✅ <b>Verified!</b> Now send your UID (numbers only) to get the invite.")
        elif ok is None:
            await self.call("answerCallbackQuery", callback_query_id=cq["id"],
                            text="Could not check right now. Try again in a moment.", show_alert=True)
        else:
            await self.call("answerCallbackQuery", callback_query_id=cq["id"],
                            text="❌ You have not joined the channel yet.", show_alert=True)

    async def handle_message(self, m):
        text = (m.get("text") or "").strip()
        chat_id = m["chat"]["id"]
        frm = m.get("from") or {}
        if frm.get("is_bot"):
            return
        user_id = frm.get("id", chat_id)
        msg_id = m.get("message_id")
        if not text:
            return
        if frm.get("id") is not None:
            self.db.touch(frm)
        admin = self.is_admin(user_id)

        # admin only: /users /ban /unban
        am = ADMIN_RE.match(text)
        if am:
            if not admin:
                await self.say(chat_id, "⛔ Admin only.", msg_id)
                return
            await self.admin_command(chat_id, msg_id, am.group(1).lower(), am.group(2))
            return

        # ignore everything that is not meant for this bot
        asked = self.pending.get((chat_id, user_id))
        pending_uid = bool(asked and time.time() - asked < PENDING_TTL and UID_RE.match(text))
        mine = text.lower().startswith(("/start", "/help", "/status", "/stop", "/5")) \
            or PLAIN_UID_RE.match(text) or pending_uid
        if not mine:
            return

        # banned users are blocked completely
        if not admin and self.db.is_banned(user_id):
            await self.say(chat_id, "🚫 You are banned from using this bot.", msg_id)
            return

        # channel membership (everything except /start and /help needs it)
        if self.force_join and not admin and not text.lower().startswith(("/start", "/help")):
            member = await self.is_member(user_id)
            if member is None:
                await self.say(chat_id, "⚠️ Could not check your channel membership right now. Try again in a moment.", msg_id)
                return
            if not member:
                await self.join_prompt(chat_id, msg_id)
                return

        low = text.lower()
        if low.startswith(("/start", "/help")):
            extra = ""
            if admin:
                extra = ("\n\n👑 <b>Admin:</b>\n<code>/users</code> list all users\n"
                         "<code>/ban &lt;id or @username&gt;</code>\n<code>/unban &lt;id or @username&gt;</code>")
            await self.say(chat_id, HELP_TEXT + extra, msg_id)
            if self.force_join and not admin and not self.db.is_banned(user_id) \
                    and await self.is_member(user_id) is not True:
                await self.join_prompt(chat_id, None)
            return
        if low.startswith("/status"):
            fl = self.fleet()
            lines = [f"📊 Accounts online: <b>{fl['online']}/{fl['total']}</b>",
                     f"Ready in front of the line: <b>{fl['ready']}</b> (getting ready: {fl['preparing']})",
                     f"Auto invites running: <b>{len(self.sessions)}</b>"]
            if len(self.backends) > 1:
                for b in self.backends:
                    st = b.stats()
                    if st["reachable"]:
                        lines.append(f"🖥 {b.name}: online {st['online']}/{st['total']}, ready {st['ready']}")
                    else:
                        lines.append(f"🖥 {b.name}: ❌ not reachable ({html.escape(st['error'])})")
            errs = self.pool.error_summary()
            if errs:
                lines.append("\n⚠️ <b>Not online:</b>")
                for why, n in sorted(errs.items(), key=lambda kv: -kv[1])[:6]:
                    lines.append(f"• {n} × {why}")
            await self.say(chat_id, "\n".join(lines), msg_id)
            return

        stop = STOP_RE.match(text)
        if stop:
            await self.stop_invites(chat_id, user_id, msg_id, stop.group(1))
            return

        uid = None
        match = CMD_RE.match(text)
        if match:                                   # /5 <uid>  (still works)
            arg = match.group(1)
            if not arg:
                self.pending[(chat_id, user_id)] = time.time()
                await self.say(chat_id, "📝 Send your UID now (numbers only).", msg_id)
                return
            if not UID_RE.match(arg):
                await self.say(chat_id, "❌ Invalid UID. Numbers only.", msg_id)
                return
            uid = arg
            self.pending.pop((chat_id, user_id), None)
        elif PLAIN_UID_RE.match(text):              # just a UID -> invite
            uid = text
            self.pending.pop((chat_id, user_id), None)
        else:
            asked = self.pending.get((chat_id, user_id))
            if asked and time.time() - asked < PENDING_TTL and UID_RE.match(text):
                uid = text
                self.pending.pop((chat_id, user_id), None)
            else:
                return

        await self.start_invites(chat_id, user_id, msg_id, uid)

    async def poll(self):
        timeout = aiohttp.ClientTimeout(total=45)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            self.http = session
            for b in self.backends:
                if isinstance(b, RemoteBackend):
                    asyncio.create_task(b.poll())
            me = await self.call("getMe")
            if not me or not me.get("ok"):
                raise RuntimeError("Telegram token is wrong (getMe failed).")
            log("TG", f"Telegram bot ready: @{me['result'].get('username')}")
            while True:
                data = await self.call("getUpdates", offset=self.offset, timeout=30,
                                       allowed_updates=["message", "callback_query"])
                if not data or not data.get("ok"):
                    await asyncio.sleep(3)
                    continue
                for upd in data.get("result", []):
                    self.offset = upd["update_id"] + 1
                    msg = upd.get("message")
                    cbq = upd.get("callback_query")
                    try:
                        if msg:
                            await self.handle_message(msg)
                        elif cbq:
                            await self.handle_callback(cbq)
                    except Exception as e:
                        log("TG", f"handler error: {e}")


# ═══════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════

async def start_accounts(accounts):
    for i, acc in enumerate(accounts):
        if i:
            await asyncio.sleep(LOGIN_STAGGER)      # login one by one
        asyncio.create_task(acc.run())


async def status_loop(pool):
    """Prints one line every 10 seconds so you can see how many accounts are really online/ready."""
    while True:
        await asyncio.sleep(10)
        on, _b, tot = pool.counts()
        log("STATUS", f"online={on}/{tot}  ready={pool.ready_count()}  preparing={pool.preparing_count()}")


async def amain():
    try:
        creds, login_mode, token, settings = load_config()
    except RuntimeError as e:
        log("ERROR", str(e))
        await asyncio.sleep(10)
        raise SystemExit(1)

    global LOGIN_PARALLEL
    LOGIN_PARALLEL = settings["login_parallel"]
    accounts = [Account(u, p, r, login_mode) for (u, p, r) in creds]
    log("BOT", f"{len(accounts)} account(s) loaded")
    pool = Pool(accounts, settings["window"], settings["step"])

    asyncio.create_task(pool.pump())
    asyncio.create_task(start_accounts(accounts))
    asyncio.create_task(status_loop(pool))
    await Telegram(token, pool, settings).poll()


if __name__ == "__main__":
    try:
        asyncio.run(amain())
    except KeyboardInterrupt:
        print("\nStopped.")
        sys.exit(0)
