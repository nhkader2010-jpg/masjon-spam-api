"""MASJON SPAM API
=================
Unified HTTP API (aiohttp) for the two Free Fire "spam" tools:

  1) Friend-request spam  (adapted from COOONT1 sp.py)
        POST /api/friend/start      {"uid": "...", "duration": 60, "delay": 1}
        POST /api/friend/stop       {"job_id": "..."} | {"target": "..."} | {}
        GET  /api/friend/stats/<id> | /api/friend/jobs
        POST /api/friend/once       {"uid": "..."}
     + compatibility aliases: /api/spam/start, /api/spam/stop/<id>,
       /api/spam/stats/<id>, /api/spam/all, /api/spam/once

  2) Squad invite spam    (adapted from AYAN squad bot / worker)
        POST /api/invite/start      {"uid": "...", "duration": 60, "interval": 1}
        POST /api/invite/stop       {"job_id": "..."} | {"target": "..."} | {}
        GET  /api/invite/stats/<id> | /api/invite/jobs | /api/invite/pool
        POST /api/invite/one        {"uid": "...", "tries": 1, "wait": 3}
     + AYAN worker compatibility: GET /status, GET/POST /invite

  Common:
        GET  /                      (public service banner)
        GET  /health                (public health check)
        GET  /api/status            (full status)
        GET  /api/accounts          (account counts only)

Authentication (everything except / and /health):
    header  X-API-Key: <secret>   (or X-Secret: <secret>, or Authorization: Bearer <secret>)

Run:  python spam_api.py
Config: spam_config.json (or env PORT / API_SECRET / ACCOUNTS_JSON / ...)
"""

import asyncio
import hmac
import json
import os
import secrets
import sys
import time
import traceback

# Windows consoles / redirected files are often cp1252 and choke on the emoji
# printed by the AYAN logger.  Force UTF-8 before importing the AYAN modules.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# Make local imports work no matter the current working directory.
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# Local Windows setups often carry a system proxy env that breaks direct game HTTP.
if os.environ.get("KEEP_PROXY_ENV", "") != "1":
    for _k in list(os.environ):
        if _k.upper() in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            os.environ.pop(_k, None)

from aiohttp import web  # noqa: E402

import AYAN_squad_bot as B  # noqa: E402
from friend_spam import FriendSpamEngine, jwt_exp  # noqa: E402
from join_spam import JoinSpamEngine, load_join_accounts  # noqa: E402

SERVICE_NAME = "MASJON SPAM API"
VERSION = "1.0"
CONFIG_FILE = os.path.join(HERE, "spam_config.json")

DEFAULT_CONFIG = {
    "api_secret": "",
    "host": "0.0.0.0",
    "port": 8080,
    "accounts_file": "accounts.json",
    "exclude_uids": "",
    "data_dir": "data",
    "friend": {
        "enabled": True,
        "max_accounts": 0,
        "concurrency": 60,
        "delay": 0.5,
        "duration": 60,
        "token_refresh_margin": 1800,
        "account_cooldown": 15.0,
        "exclude_invite_accounts": True,
    },
    "invite": {
        "enabled": True,
        "max_accounts": 0,
        "window": 20,
        "step": 0.8,
        "login_parallel": 8,
        "login_stagger": 0.2,
        "session_refresh_seconds": 25200,
        "duration": 60,
        "interval": 0.5,
        "parallel": 4,
        "queue_timeout": 1.5,
        "login_mode": "auto",
    },
    "join_spam": {
        "enabled": True,
        "max_accounts": 0,
        "accounts_file": "",
        "account_sources": ["chatspam", "joinspam"],
        "login_parallel": 8,
        "login_stagger": 0.2,
        "session_refresh_seconds": 1800,
        "session_refresh_margin": 300,
        "duration": 60,
        "interval": 0.2,
        "burst_limit": 20,
        "reconnect_delay": 0.15,
        "sockets": "online",
        "start_stagger": 0.02,
        "connect_timeout": 10.0,
        "standby_trigger": 8,
        "standby_probe_interval": 2.5,
    },
}

_LOG_FILE = None


def _log(msg, level="INFO"):
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{level}] {msg}"
    try:
        print(line, flush=True)
    except Exception:
        pass
    global _LOG_FILE
    if _LOG_FILE:
        try:
            with open(_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


def _env_bool(name, default):
    v = os.environ.get(name)
    if v is None:
        return default
    return str(v).strip().lower() not in ("0", "false", "no", "off", "")


def _env_int(name, default):
    v = os.environ.get(name)
    if v is None or str(v).strip() == "":
        return default
    try:
        return int(float(v))
    except Exception:
        return default


def _env_float(name, default):
    v = os.environ.get(name)
    if v is None or str(v).strip() == "":
        return default
    try:
        return float(v)
    except Exception:
        return default


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    except FileNotFoundError:
        pass
    except Exception as e:
        _log(f"config load error: {e!r}", "WARN")

    # ---- environment overrides (hosting friendly) ----
    if os.environ.get("API_SECRET") or os.environ.get("SPAM_API_KEY"):
        cfg["api_secret"] = (os.environ.get("API_SECRET") or os.environ.get("SPAM_API_KEY")).strip()
    if os.environ.get("PORT"):
        cfg["port"] = _env_int("PORT", cfg["port"])
    if os.environ.get("HOST"):
        cfg["host"] = os.environ["HOST"].strip()
    if os.environ.get("ACCOUNTS_FILE"):
        cfg["accounts_file"] = os.environ["ACCOUNTS_FILE"].strip()
    if os.environ.get("DATA_DIR"):
        cfg["data_dir"] = os.environ["DATA_DIR"].strip()
    if os.environ.get("LOG_FILE"):
        cfg["log_file"] = os.environ["LOG_FILE"].strip()
    if os.environ.get("EXCLUDE_UIDS"):
        cfg["exclude_uids"] = os.environ["EXCLUDE_UIDS"].strip()

    f = cfg["friend"]
    f["enabled"] = _env_bool("FRIEND_ENABLED", bool(f.get("enabled", True)))
    f["max_accounts"] = _env_int("FRIEND_MAX_ACCOUNTS", int(f.get("max_accounts") or 0))
    f["concurrency"] = _env_int("FRIEND_CONCURRENCY", int(f.get("concurrency") or 60))
    f["delay"] = _env_float("FRIEND_DELAY", float(f.get("delay") or 0.5))
    f["duration"] = _env_float("FRIEND_DURATION", float(f.get("duration") or 60))
    f["account_cooldown"] = _env_float("FRIEND_ACCOUNT_COOLDOWN", float(f.get("account_cooldown") or 15.0))
    f["exclude_invite_accounts"] = _env_bool(
        "FRIEND_EXCLUDE_INVITE", bool(f.get("exclude_invite_accounts", True)))

    i = cfg["invite"]
    i["enabled"] = _env_bool("INVITE_ENABLED", bool(i.get("enabled", True)))
    i["max_accounts"] = _env_int("INVITE_MAX_ACCOUNTS", int(i.get("max_accounts") or 0))
    i["window"] = _env_int("INVITE_WINDOW", int(i.get("window") or 20))
    i["step"] = _env_float("INVITE_STEP", float(i.get("step") or 0.8))
    i["login_parallel"] = _env_int("INVITE_LOGIN_PARALLEL", int(i.get("login_parallel") or 8))
    i["login_stagger"] = _env_float("INVITE_LOGIN_STAGGER", float(i.get("login_stagger") or 0.2))
    i["session_refresh_seconds"] = _env_int("INVITE_SESSION_REFRESH", int(i.get("session_refresh_seconds") or 25200))
    i["duration"] = _env_float("INVITE_DURATION", float(i.get("duration") or 60))
    i["interval"] = _env_float("INVITE_INTERVAL", float(i.get("interval") or 0.5))
    i["parallel"] = _env_int("INVITE_PARALLEL", int(i.get("parallel") or 4))
    i["queue_timeout"] = _env_float("INVITE_QUEUE_TIMEOUT", float(i.get("queue_timeout") or 1.5))

    j = cfg["join_spam"]
    j["enabled"] = _env_bool("JOINSPAM_ENABLED", bool(j.get("enabled", True)))
    j["max_accounts"] = _env_int("JOINSPAM_MAX_ACCOUNTS", int(j.get("max_accounts") or 0))
    if os.environ.get("JOINSPAM_ACCOUNTS_FILE"):
        j["accounts_file"] = os.environ["JOINSPAM_ACCOUNTS_FILE"].strip()
    j["login_parallel"] = _env_int("JOINSPAM_LOGIN_PARALLEL", int(j.get("login_parallel") or 8))
    j["login_stagger"] = _env_float("JOINSPAM_LOGIN_STAGGER", float(j.get("login_stagger") or 0.2))
    j["session_refresh_seconds"] = _env_int(
        "JOINSPAM_SESSION_REFRESH", int(j.get("session_refresh_seconds") or 1800))
    j["session_refresh_margin"] = _env_int(
        "JOINSPAM_SESSION_MARGIN", int(j.get("session_refresh_margin") or 300))
    j["duration"] = _env_float("JOINSPAM_DURATION", float(j.get("duration") or 60))
    j["interval"] = _env_float("JOINSPAM_INTERVAL", float(j.get("interval") or 0.2))
    j["burst_limit"] = _env_int("JOINSPAM_BURST_LIMIT", int(j.get("burst_limit") or 20))
    j["reconnect_delay"] = _env_float("JOINSPAM_RECONNECT_DELAY", float(j.get("reconnect_delay") or 0.15))
    if os.environ.get("JOINSPAM_SOCKETS"):
        j["sockets"] = os.environ["JOINSPAM_SOCKETS"].strip().lower()
    j["start_stagger"] = _env_float("JOINSPAM_START_STAGGER", float(j.get("start_stagger") or 0.02))
    j["connect_timeout"] = _env_float("JOINSPAM_CONNECT_TIMEOUT", float(j.get("connect_timeout") or 10.0))
    j["standby_trigger"] = _env_int("JOINSPAM_STANDBY_TRIGGER", int(j.get("standby_trigger") or 8))
    j["standby_probe_interval"] = _env_float(
        "JOINSPAM_STANDBY_INTERVAL", float(j.get("standby_probe_interval") or 2.5))

    if not cfg.get("api_secret"):
        # no secret configured: create one and save it (dev convenience)
        cfg["api_secret"] = "masjon_" + secrets.token_urlsafe(18)
        try:
            save_cfg = {"api_secret": cfg["api_secret"]}
            with open(CONFIG_FILE, "w", encoding="utf-8") as fh:
                json.dump(save_cfg, fh, ensure_ascii=False, indent=2)
            _log(f"generated api_secret and saved to {CONFIG_FILE}")
        except Exception as e:
            _log(f"could not save generated api_secret: {e!r}", "WARN")
    return cfg


def _resolve(path_value):
    p = str(path_value or "").strip()
    if not p:
        return HERE
    if os.path.isabs(p):
        return p
    return os.path.join(HERE, p)


def load_accounts(paths):
    """Load accounts from JSON files (list of {uid,pass} or {uid: pass}) + env ACCOUNTS_JSON."""
    if not os.environ.get("ACCOUNTS_JSON") and os.environ.get("ACCOUNTS_B64"):
        try:
            import base64 as _b64, gzip as _gz
            os.environ["ACCOUNTS_JSON"] = _gz.decompress(
                _b64.b64decode(os.environ["ACCOUNTS_B64"])).decode("utf-8")
            _log("accounts loaded from ACCOUNTS_B64")
        except Exception as e:
            _log(f"ACCOUNTS_B64 invalid: {e!r}", "WARN")
    raw = []
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            continue
        except Exception as e:
            _log(f"accounts load error {path}: {e!r}", "WARN")
            continue
        items = _normalize_account_list(data)
        raw.extend(items)
    env_raw = os.environ.get("ACCOUNTS_JSON", "").strip()
    if env_raw:
        try:
            data = json.loads(env_raw)
            raw = _normalize_account_list(data) + raw   # env accounts first
        except Exception as e:
            _log(f"ACCOUNTS_JSON invalid: {e!r}", "WARN")
    out, seen = [], set()
    for it in raw:
        uid = str(it.get("uid") or "").strip()
        pw = str(it.get("pass") or it.get("password") or "").strip()
        if not uid or not pw or uid in seen:
            continue
        if uid.upper().startswith("PASTE") or pw.upper().startswith("PASTE"):
            continue
        seen.add(uid)
        region = str(it.get("region") or "ME").strip().upper() or "ME"
        out.append({"uid": uid, "pass": pw, "region": region,
                    "source": str(it.get("source") or "").strip(),
                    "name": str(it.get("name") or it.get("login_name") or "").strip()})
    return out


def _normalize_account_list(data):
    if isinstance(data, dict):
        if isinstance(data.get("accounts"), list):
            data = data["accounts"]
        else:
            return [{"uid": str(k), "pass": str(v)} for k, v in data.items()
                    if isinstance(v, (str, int)) and str(k).strip() and str(v).strip()]
    if not isinstance(data, list):
        return []
    out = []
    for it in data:
        if isinstance(it, dict):
            out.append(it)
    return out


def _is_digits(s):
    s = str(s or "").strip()
    return s.isdigit() and 5 <= len(s) <= 15


# ═══════════════════════════════════════════════════════════════
#  SERVICE STATE
# ═══════════════════════════════════════════════════════════════

class SpamService:
    def __init__(self, cfg):
        self.cfg = cfg
        self.data_dir = _resolve(cfg.get("data_dir") or "data")
        os.makedirs(self.data_dir, exist_ok=True)
        self.started_at = time.time()
        self.accounts = load_accounts([_resolve(cfg.get("accounts_file") or "accounts.json")])
        excl = set()
        for part in str(cfg.get("exclude_uids") or "").replace(";", ",").replace(" ", ",").split(","):
            part = part.strip()
            if part:
                excl.add(part)
        self.exclude_uids = excl
        if excl:
            before_n = len(self.accounts)
            self.accounts = [a for a in self.accounts if str(a.get("uid")) not in excl]
            _log(f"excluded {before_n - len(self.accounts)} accounts via EXCLUDE_UIDS ({len(excl)} listed)")
        self.friend = None
        self.invite = None
        self.pool = None
        self.invite_accounts = []
        self.invite_tasks = []
        self.invite_jobs = {}
        self.invite_job_order = []
        self._inv_seq = 0
        self.join_spam = None
        self.join_account_uids = set()
        self._warm_tasks = []
        self._log_file = os.path.join(self.data_dir, "spam_api.log")

    # ---- friend engine ----
    def _init_friend(self):
        f = self.cfg["friend"]
        if not f.get("enabled", True):
            return
        if not self.accounts:
            _log("friend spam disabled: no accounts loaded", "WARN")
            return
        i_cfg = self.cfg.get("invite") or {}
        i_max = int(i_cfg.get("max_accounts") or 0)
        exclude_inv = set()
        if (f.get("exclude_invite_accounts", True) and i_cfg.get("enabled", True)
                and i_max > 0 and self.invite_accounts):
            # حسابات الدعوات (أونلاين دائم) ما نستعملوهاش مع سبام الصداقة باش ما يتطاردوش
            exclude_inv = {str(a.cfg_uid) for a in self.invite_accounts}
        exclude_inv |= set(self.join_account_uids or set())
        accs = [(a["uid"], a["pass"]) for a in self.accounts if str(a["uid"]) not in exclude_inv]
        mx = int(f.get("max_accounts") or 0)
        if mx > 0:
            accs = accs[:mx]
        if not accs:
            _log("friend spam disabled: no accounts left after reserving invite accounts", "WARN")
            return
        self.friend = FriendSpamEngine(
            accs, data_dir=self.data_dir,
            concurrency=int(f.get("concurrency") or 60),
            refresh_margin=float(f.get("token_refresh_margin") or 1800),
            account_cooldown=float(f.get("account_cooldown") or 15.0),
            log=lambda m: _log(m, "FRIEND"),
        )
        _log(f"friend engine ready: {len(self.friend.accounts)} accounts "
             f"(reserved for invite={len(exclude_inv)}), "
             f"tokens cached={len(self.friend.tokens)}, concurrency={self.friend.concurrency}")

    # ---- invite pool ----
    def _init_invite(self):
        i = self.cfg["invite"]
        if not i.get("enabled", True):
            return
        if not self.accounts:
            _log("invite spam disabled: no accounts loaded", "WARN")
            return
        accs = [a for a in self.accounts if str(a["uid"]) not in self.join_account_uids]
        mx = int(i.get("max_accounts") or 0)
        # INVITE_UIDS (optional): explicit comma-separated CFG UIDs chosen for the invite pool.
        # Useful because some accounts cannot create squads (OpEnSq silently ignored by server).
        inv_uids = [u.strip() for u in (os.environ.get("INVITE_UIDS") or "").split(",") if u.strip()]
        if inv_uids:
            by_uid = {str(a["uid"]): a for a in self.accounts}
            picked = [by_uid[u] for u in inv_uids if u in by_uid and u not in self.join_account_uids]
            _log(f"invite pool: {len(picked)}/{len(inv_uids)} accounts selected via INVITE_UIDS")
            accs = picked
        elif mx > 0:
            accs = accs[:mx]
        login_mode = str(i.get("login_mode") or "auto").strip().lower()
        if login_mode not in ("auto", "main", "alt"):
            login_mode = "auto"
        B.LOGIN_PARALLEL = max(1, int(i.get("login_parallel") or 8))
        B.LOGIN_STAGGER = max(0.0, float(i.get("login_stagger") or 0.2))
        B.SESSION_MAX_SECONDS = max(600, int(i.get("session_refresh_seconds") or 25200))
        self.invite_accounts = [
            B.Account(a["uid"], a["pass"], a["region"], login_mode) for a in accs
        ]
        self.pool = B.Pool(self.invite_accounts, int(i.get("window") or 20), float(i.get("step") or 0.8))
        self.invite = {"max_accounts": mx, "login_mode": login_mode}
        _log(f"invite pool ready: {len(self.invite_accounts)} accounts, "
             f"window={self.pool.window}, step={self.pool.step}, "
             f"parallel={int(i.get('parallel') or 1)}, "
             f"login_parallel={B.LOGIN_PARALLEL}, session_refresh={B.SESSION_MAX_SECONDS}s")

    # ---- join-request ("حجز") spam pool ----
    def _init_joinspam(self):
        j = self.cfg.get("join_spam") or {}
        if not j.get("enabled", True):
            _log("join spam disabled by config", "WARN")
            return
        try:
            accs = load_join_accounts(j, main_accounts=self.accounts,
                                      exclude_uids=self.exclude_uids)
        except Exception as e:
            _log(f"join spam accounts load error: {e!r}", "WARN")
            accs = []
        self.join_account_uids = {str(a["uid"]) for a in accs}
        if not accs:
            _log("join spam disabled: no dedicated accounts loaded "
                 "(set JOINSPAM_ACCOUNTS_B64 / JOINSPAM_ACCOUNTS_FILE)", "WARN")
            return
        self.join_spam = JoinSpamEngine(
            accs,
            log=lambda m: _log(m, "JOIN"),
            login_parallel=int(j.get("login_parallel") or 8),
            login_stagger=float(j.get("login_stagger") or 0.2),
            session_refresh=int(j.get("session_refresh_seconds") or 1800),
            session_refresh_margin=int(j.get("session_refresh_margin") or 300),
            duration=float(j.get("duration") or 60),
            interval=float(j.get("interval") or 0.2),
            burst_limit=int(j.get("burst_limit") or 20),
            reconnect_delay=float(j.get("reconnect_delay") or 0.15),
            sockets=str(j.get("sockets") or "online"),
            start_stagger=float(j.get("start_stagger") or 0.02),
            connect_timeout=float(j.get("connect_timeout") or 10.0),
            standby_trigger=int(j.get("standby_trigger") or 8),
            standby_probe_interval=float(j.get("standby_probe_interval") or 2.5),
        )
        _log(f"join spam engine ready: {len(self.join_spam.accounts)} accounts, "
             f"sockets={self.join_spam.modes}, interval={self.join_spam.interval}s, "
             f"burst={self.join_spam.burst_limit}, login_parallel={self.join_spam.login_parallel}, "
             f"standby_trigger={self.join_spam.standby_trigger} "
             f"standby_probe={self.join_spam.standby_probe_interval}s")

    async def start(self):
        global _LOG_FILE
        try:
            os.makedirs(self.data_dir, exist_ok=True)
            _LOG_FILE = self._log_file
        except Exception:
            pass
        _log(f"{SERVICE_NAME} v{VERSION} starting: {len(self.accounts)} accounts loaded from accounts file")
        self._init_joinspam()
        self._init_invite()
        self._init_friend()
        if self.pool is not None:
            self.invite_tasks = [
                asyncio.create_task(self.pool.pump()),
                asyncio.create_task(B.start_accounts(self.invite_accounts)),
                asyncio.create_task(B.status_loop(self.pool)),
            ]
        # تسخين مسبق: دخول الحسابات قبل ما يجي الأمر باش السبام يبدا يرسل فوراً
        if self.join_spam is not None:
            self._warm_tasks.append(asyncio.create_task(self.join_spam.warmup_loop()))
        if self.friend is not None:
            self._warm_tasks.append(asyncio.create_task(self.friend.warmup_loop()))

    async def stop(self):
        # invite jobs
        for jid in [j["job_id"] for j in self._active_invite_jobs()]:
            self.stop_invite_job(job_id=jid)
        for jid in list(self.invite_job_order):
            j = self.invite_jobs.get(jid)
            t = j.get("_task") if j else None
            if t is not None and not t.done():
                try:
                    await asyncio.wait_for(asyncio.shield(t), timeout=2)
                except Exception:
                    t.cancel()
        # join-request ("حجز") jobs
        if self.join_spam is not None:
            try:
                await self.join_spam.shutdown()
            except Exception as e:
                _log(f"join spam shutdown error: {e!r}", "WARN")
        # friend jobs
        if self.friend is not None:
            await self.friend.shutdown()
        for t in self._warm_tasks:
            t.cancel()
        for t in self.invite_tasks:
            t.cancel()

    # ---- invite pool helpers ----
    def invite_pool_status(self):
        if self.pool is None:
            return {"enabled": False, "reason": "invite engine disabled or no accounts"}
        on, busy, total = self.pool.counts()
        errs = {}
        for k, v in self.pool.error_summary().items():
            errs[k] = errs.get(k, 0) + int(v or 0)
        return {
            "enabled": True,
            "online": on,
            "ready": self.pool.ready_count(),
            "preparing": self.pool.preparing_count(),
            "busy": busy,
            "total": total,
            "errors": dict(list(errs.items())[:15]),
        }

    def _active_invite_jobs(self):
        out = []
        for jid in self.invite_job_order:
            j = self.invite_jobs.get(jid)
            if j and j.get("running"):
                out.append(j)
        return out

    @staticmethod
    def invite_public_job(j):
        return {k: j.get(k) for k in (
            "job_id", "target", "duration", "interval", "tries", "running",
            "attempts", "invites_sent", "failed", "last_account", "last_error",
            "started_at", "ends_at", "finished_at", "error")}

    def start_invite_job(self, target, duration=None, interval=None, tries=1):
        if self.pool is None:
            raise RuntimeError("invite engine is disabled")
        i = self.cfg["invite"]
        target = str(target).strip()
        if not _is_digits(target):
            raise ValueError("invalid target uid")
        for j in self._active_invite_jobs():
            if str(j.get("target")) == target:
                return j, True
        self._inv_seq += 1
        jid = f"i{int(time.time() * 1000)}-{self._inv_seq}"
        now = time.time()
        dur = float(duration if duration is not None else i.get("duration") or 60)
        dur = max(1.0, min(dur, 24 * 3600.0))
        iv = float(interval if interval is not None else i.get("interval") or 1.0)
        iv = max(0.2, min(iv, 60.0))
        job = {
            "job_id": jid, "target": target, "duration": dur, "interval": iv,
            "tries": max(1, min(int(tries or 1), 5)),
            "running": True, "attempts": 0, "invites_sent": 0, "failed": 0,
            "last_account": None, "last_error": None, "last_invite_at": None,
            "started_at": now, "ends_at": now + dur, "finished_at": None, "error": None,
            "_stop": asyncio.Event(), "_task": None,
        }
        self.invite_jobs[jid] = job
        self.invite_job_order.append(jid)
        if len(self.invite_job_order) > 120:
            for old in self.invite_job_order[:-120]:
                self.invite_jobs.pop(old, None)
            self.invite_job_order = self.invite_job_order[-120:]
        job["_task"] = asyncio.create_task(self._invite_job_loop(job))
        return job, False

    async def _invite_job_loop(self, job):
        pool = self.pool
        try:
            cfg_i = self.cfg["invite"]
            parallel = max(1, min(int(cfg_i.get("parallel") or 1), 8))

            async def _one():
                t0 = time.time()
                try:
                    wait = min(float(cfg_i.get("queue_timeout") or 1.5),
                               max(0.0, job["ends_at"] - time.time()))
                    ok, acc, err = await pool.invite(job["target"], tries=job["tries"], wait=wait)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    ok, acc, err = False, None, f"{type(e).__name__}: {str(e)[:100]}"
                job["attempts"] += 1
                if ok:
                    job["invites_sent"] += 1
                    job["last_account"] = {
                        "name": getattr(acc, "name", ""),
                        "bot_uid": str(getattr(acc, "bot_uid", "")),
                        "cfg_uid": str(getattr(acc, "cfg_uid", "")),
                    }
                    job["last_invite_at"] = time.time()
                    job["last_error"] = None
                else:
                    job["failed"] += 1
                    job["last_error"] = str(err or "invite failed")[:120]
                return time.time() - t0

            while not job["_stop"].is_set() and time.time() < job["ends_at"]:
                t0 = time.time()
                batch = [asyncio.create_task(_one()) for _ in range(parallel)]
                g_task = asyncio.ensure_future(asyncio.gather(*batch, return_exceptions=True))
                stop_task = asyncio.create_task(job["_stop"].wait())
                remain = max(0.0, job["ends_at"] - time.time())
                done, pending = await asyncio.wait(
                    {g_task, stop_task}, timeout=remain, return_when=asyncio.FIRST_COMPLETED)
                if stop_task in pending:
                    stop_task.cancel()
                if g_task in pending:
                    for t in batch:
                        if not t.done():
                            t.cancel()
                    await asyncio.gather(*batch, return_exceptions=True)
                    g_task.cancel()
                    break
                elapsed = time.time() - t0
                remaining = job["ends_at"] - time.time()
                wait = max(0.0, min(max(job["interval"] - elapsed, 0.05), remaining))
                if wait > 0 and not job["_stop"].is_set():
                    try:
                        await asyncio.wait_for(job["_stop"].wait(), timeout=wait)
                    except asyncio.TimeoutError:
                        pass
                    except asyncio.CancelledError:
                        raise
        except asyncio.CancelledError:
            pass
        except Exception as e:
            job["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        finally:
            job["running"] = False
            job["finished_at"] = time.time()

    def stop_invite_job(self, job_id=None, target=None, stop_all=False):
        stopped = []
        if job_id:
            j = self.invite_jobs.get(str(job_id))
            jobs = [j] if j and j.get("running") else []
        elif target:
            jobs = [j for j in self._active_invite_jobs() if str(j.get("target")) == str(target)]
        else:
            jobs = self._active_invite_jobs()
        for j in jobs:
            j["_stop"].set()
            t = j.get("_task")
            if t is not None and not t.done():
                t.cancel()
            stopped.append(j["job_id"])
        return stopped

    async def invite_one(self, target, tries=1, wait=None):
        if self.pool is None:
            return {"ok": False, "error": "invite engine is disabled"}
        target = str(target).strip()
        if not _is_digits(target):
            return {"ok": False, "error": "invalid target uid"}
        w = self.cfg["invite"].get("queue_timeout", 3.0) if wait is None else wait
        try:
            w = max(0.0, min(float(w), 60.0))
        except Exception:
            w = 3.0
        ok, acc, err = await self.pool.invite(target, tries=max(1, min(int(tries or 1), 5)), wait=w)
        on, busy, tot = self.pool.counts()
        return {
            "ok": bool(ok), "target": target,
            "account": getattr(acc, "name", "") if acc else "",
            "bot_uid": str(getattr(acc, "bot_uid", "")) if acc else "",
            "cfg_uid": str(getattr(acc, "cfg_uid", "")) if acc else "",
            "error": err or "",
            "ready": self.pool.ready_count(), "online": on, "total": tot,
        }

    # ---- global status ----
    def status(self):
        fstatus = self.friend.status() if self.friend is not None else {"enabled": False}
        istatus = self.invite_pool_status()
        jstatus = self.join_spam.status() if self.join_spam is not None else {"enabled": False}
        return {
            "ok": True, "service": SERVICE_NAME, "version": VERSION,
            "time": time.time(), "uptime_seconds": round(time.time() - self.started_at, 1),
            "accounts_total": len(self.accounts),
            "join_accounts_total": len(self.join_spam.accounts) if self.join_spam is not None else 0,
            "friend": fstatus,
            "invite": istatus,
            "joinspam": jstatus,
            "jobs": {
                "friend_active": len(self.friend.find_active()) if self.friend else 0,
                "invite_active": len(self._active_invite_jobs()),
                "joinspam_active": len(self.join_spam._active_jobs()) if self.join_spam else 0,
            },
        }


# ═══════════════════════════════════════════════════════════════
#  HTTP HANDLERS
# ═══════════════════════════════════════════════════════════════

def _svc(request) -> SpamService:
    return request.app["svc"]


async def _body(request):
    if request.can_read_body:
        try:
            data = await request.json()
            if isinstance(data, dict):
                return data
        except Exception:
            # try form / query fallback
            try:
                post = await request.post()
                return dict(post)
            except Exception:
                pass
    return {}


def _get_param(data, request, *names, default=None):
    for n in names:
        if n in data and data[n] not in (None, ""):
            return data[n]
        q = request.query.get(n)
        if q not in (None, ""):
            return q
    return default


def _parse_float(v, default=None):
    try:
        return float(v)
    except Exception:
        return default


def _parse_int(v, default=None):
    try:
        return int(float(v))
    except Exception:
        return default


async def h_root(request):
    return web.json_response({"service": SERVICE_NAME, "version": VERSION, "status": "ok",
                              "docs": "send X-API-Key header; see README"})


async def h_health(request):
    return web.json_response({"ok": True, "service": SERVICE_NAME, "version": VERSION,
                              "time": time.time()})


async def h_status(request):
    return web.json_response(_svc(request).status())


async def h_accounts(request):
    svc = _svc(request)
    return web.json_response({
        "ok": True, "total": len(svc.accounts),
        "friend_accounts": len(svc.friend.accounts) if svc.friend else 0,
        "invite_accounts": len(svc.invite_accounts) if svc.pool else 0,
        "joinspam_accounts": len(svc.join_spam.accounts) if svc.join_spam else 0,
        "uids_masked": ["***"] * len(svc.accounts),
    })


# ---------------- friend spam ----------------

async def h_friend_start(request):
    svc = _svc(request)
    if svc.friend is None:
        return web.json_response({"ok": False, "error": "friend engine is disabled"}, status=503)
    data = await _body(request)
    target = str(_get_param(data, request, "uid", "target", "target_uid", default="")).strip()
    if not _is_digits(target):
        return web.json_response({"ok": False, "error": "invalid target uid (5-15 digits)"}, status=400)
    duration = _parse_float(_get_param(data, request, "duration", default=None), svc.cfg["friend"]["duration"])
    delay = _parse_float(_get_param(data, request, "delay", default=None), svc.cfg["friend"]["delay"])
    if duration is None or duration <= 0:
        duration = float(svc.cfg["friend"]["duration"])
    duration = max(1.0, min(duration, 24 * 3600.0))
    if delay is None:
        delay = float(svc.cfg["friend"]["delay"])
    delay = max(0.0, min(delay, 600.0))
    try:
        jid, job, existed = svc.friend.start_job(target, duration=duration, delay=delay)
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)
    _log(f"friend job start target={target} job={jid} duration={duration} delay={delay} existed={existed}", "FRIEND")
    return web.json_response({"ok": True, "job_id": jid, "target": target, "duration": duration,
                              "delay": delay, "accounts": len(svc.friend.accounts),
                              "already_running": existed, "job": svc.friend.public_job(job)})


async def h_friend_stop(request):
    svc = _svc(request)
    if svc.friend is None:
        return web.json_response({"ok": False, "error": "friend engine is disabled"}, status=503)
    data = await _body(request)
    jid = _get_param(data, request, "job_id", "job", "id", default=None)
    target = _get_param(data, request, "target", "uid", default=None)
    stopped = svc.friend.stop_job(job_id=jid, target=target, stop_all=not jid and not target)
    if stopped:
        _log(f"friend job stop {stopped}", "FRIEND")
    return web.json_response({"ok": True, "stopped": stopped, "count": len(stopped)})


async def h_friend_stop_id(request):
    svc = _svc(request)
    if svc.friend is None:
        return web.json_response({"ok": False, "error": "friend engine is disabled"}, status=503)
    jid = request.match_info.get("job_id")
    stopped = svc.friend.stop_job(job_id=jid)
    if stopped:
        _log(f"friend job stop {stopped}", "FRIEND")
    return web.json_response({"ok": bool(stopped), "stopped": stopped,
                              "error": None if stopped else "job not running"})


async def h_friend_stats(request):
    svc = _svc(request)
    if svc.friend is None:
        return web.json_response({"ok": False, "error": "friend engine is disabled"}, status=503)
    j = svc.friend.get_job(request.match_info.get("job_id"))
    if not j:
        return web.json_response({"ok": False, "error": "job not found"}, status=404)
    return web.json_response({"ok": True, "job": svc.friend.public_job(j)})


async def h_friend_jobs(request):
    svc = _svc(request)
    if svc.friend is None:
        return web.json_response({"ok": False, "error": "friend engine is disabled"}, status=503)
    return web.json_response({"ok": True, "active": len(svc.friend.find_active()),
                              "jobs": svc.friend.list_jobs()})


async def h_friend_once(request):
    svc = _svc(request)
    if svc.friend is None:
        return web.json_response({"ok": False, "error": "friend engine is disabled"}, status=503)
    data = await _body(request)
    target = str(_get_param(data, request, "uid", "target", "target_uid", default="")).strip()
    if not _is_digits(target):
        return web.json_response({"ok": False, "error": "invalid target uid (5-15 digits)"}, status=400)
    try:
        res = await svc.friend.run_once(target)
    except Exception as e:
        return web.json_response({"ok": False, "error": f"{type(e).__name__}: {e}"}, status=500)
    _log(f"friend once target={target} result={res}", "FRIEND")
    return web.json_response({"ok": True, "target": target, **res})


# ---------------- invite spam ----------------

async def h_invite_start(request):
    svc = _svc(request)
    if svc.pool is None:
        return web.json_response({"ok": False, "error": "invite engine is disabled"}, status=503)
    data = await _body(request)
    target = str(_get_param(data, request, "uid", "target", "target_uid", default="")).strip()
    if not _is_digits(target):
        return web.json_response({"ok": False, "error": "invalid target uid (5-15 digits)"}, status=400)
    duration = _parse_float(_get_param(data, request, "duration", default=None), None)
    interval = _parse_float(_get_param(data, request, "interval", default=None), None)
    tries = _parse_int(_get_param(data, request, "tries", default=None), 1)
    try:
        job, existed = svc.start_invite_job(target, duration=duration, interval=interval, tries=tries)
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)
    _log(f"invite job start target={target} job={job['job_id']} duration={job['duration']} "
         f"interval={job['interval']} existed={existed}", "INVITE")
    return web.json_response({"ok": True, "job_id": job["job_id"], "target": target,
                              "duration": job["duration"], "interval": job["interval"],
                              "tries": job["tries"], "already_running": existed,
                              "accounts": len(svc.invite_accounts),
                              "job": svc.invite_public_job(job)})


async def h_invite_stop(request):
    svc = _svc(request)
    if svc.pool is None:
        return web.json_response({"ok": False, "error": "invite engine is disabled"}, status=503)
    data = await _body(request)
    jid = _get_param(data, request, "job_id", "job", "id", default=None)
    target = _get_param(data, request, "target", "uid", default=None)
    stopped = svc.stop_invite_job(job_id=jid, target=target, stop_all=not jid and not target)
    if stopped:
        _log(f"invite job stop {stopped}", "INVITE")
    return web.json_response({"ok": True, "stopped": stopped, "count": len(stopped)})


async def h_invite_stop_id(request):
    svc = _svc(request)
    if svc.pool is None:
        return web.json_response({"ok": False, "error": "invite engine is disabled"}, status=503)
    jid = request.match_info.get("job_id")
    stopped = svc.stop_invite_job(job_id=jid)
    if stopped:
        _log(f"invite job stop {stopped}", "INVITE")
    return web.json_response({"ok": bool(stopped), "stopped": stopped,
                              "error": None if stopped else "job not running"})


async def h_invite_stats(request):
    svc = _svc(request)
    if svc.pool is None:
        return web.json_response({"ok": False, "error": "invite engine is disabled"}, status=503)
    j = svc.invite_jobs.get(str(request.match_info.get("job_id")))
    if not j:
        return web.json_response({"ok": False, "error": "job not found"}, status=404)
    return web.json_response({"ok": True, "job": svc.invite_public_job(j)})


async def h_invite_jobs(request):
    svc = _svc(request)
    if svc.pool is None:
        return web.json_response({"ok": False, "error": "invite engine is disabled"}, status=503)
    jobs = [svc.invite_public_job(j) for j in
            (svc.invite_jobs.get(x) for x in svc.invite_job_order[-40:]) if j]
    return web.json_response({"ok": True, "active": len(svc._active_invite_jobs()), "jobs": jobs})


async def h_invite_pool(request):
    return web.json_response({"ok": True, **(_svc(request).invite_pool_status())})


async def h_invite_one(request):
    svc = _svc(request)
    if svc.pool is None:
        return web.json_response({"ok": False, "error": "invite engine is disabled"}, status=503)
    data = await _body(request)
    target = str(_get_param(data, request, "uid", "target", "target_uid", default="")).strip()
    if not _is_digits(target):
        return web.json_response({"ok": False, "error": "invalid target uid (5-15 digits)"}, status=400)
    tries = _parse_int(_get_param(data, request, "tries", default=None), 1)
    wait = _parse_float(_get_param(data, request, "wait", "timeout", default=None), None)
    res = await svc.invite_one(target, tries=tries, wait=wait)
    _log(f"invite one target={target} ok={res.get('ok')} err={res.get('error')}", "INVITE")
    return web.json_response(res)


# ---------------- join-request ("حجز") spam ----------------

async def h_joinspam_start(request):
    svc = _svc(request)
    if svc.join_spam is None:
        return web.json_response(
            {"ok": False, "error": "join spam engine is disabled (no dedicated accounts)"}, status=503)
    data = await _body(request)
    target = str(_get_param(data, request, "uid", "target", "target_uid", default="")).strip()
    if not _is_digits(target):
        return web.json_response({"ok": False, "error": "invalid target uid (5-15 digits)"}, status=400)
    duration = _parse_float(_get_param(data, request, "duration", default=None), None)
    interval = _parse_float(_get_param(data, request, "interval", default=None), None)
    try:
        job, existed = svc.join_spam.start_job(target, duration=duration, interval=interval)
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)
    _log(f"join job start target={target} job={job['job_id']} duration={job['duration']} "
         f"interval={job['interval']} existed={existed}", "JOIN")
    return web.json_response({"ok": True, "job_id": job["job_id"], "target": target,
                              "duration": job["duration"], "interval": job["interval"],
                              "already_running": existed,
                              "accounts": len(svc.join_spam.accounts),
                              "job": svc.join_spam.public_job(job)})


async def h_joinspam_stop(request):
    svc = _svc(request)
    if svc.join_spam is None:
        return web.json_response({"ok": False, "error": "join spam engine is disabled"}, status=503)
    data = await _body(request)
    jid = _get_param(data, request, "job_id", "job", "id", default=None)
    target = _get_param(data, request, "target", "uid", default=None)
    stopped = svc.join_spam.stop_job(job_id=jid, target=target,
                                     stop_all=not jid and not target)
    if stopped:
        _log(f"join job stop {stopped}", "JOIN")
    return web.json_response({"ok": True, "stopped": stopped, "count": len(stopped)})


async def h_joinspam_stop_id(request):
    svc = _svc(request)
    if svc.join_spam is None:
        return web.json_response({"ok": False, "error": "join spam engine is disabled"}, status=503)
    jid = request.match_info.get("job_id")
    stopped = svc.join_spam.stop_job(job_id=jid)
    if stopped:
        _log(f"join job stop {stopped}", "JOIN")
    return web.json_response({"ok": bool(stopped), "stopped": stopped,
                              "error": None if stopped else "job not running"})


async def h_joinspam_stats(request):
    svc = _svc(request)
    if svc.join_spam is None:
        return web.json_response({"ok": False, "error": "join spam engine is disabled"}, status=503)
    j = svc.join_spam.jobs.get(str(request.match_info.get("job_id")))
    if not j:
        return web.json_response({"ok": False, "error": "job not found"}, status=404)
    return web.json_response({"ok": True, "job": svc.join_spam.public_job(j)})


async def h_joinspam_jobs(request):
    svc = _svc(request)
    if svc.join_spam is None:
        return web.json_response({"ok": False, "error": "join spam engine is disabled"}, status=503)
    jobs = [svc.join_spam.public_job(svc.join_spam.jobs[x])
            for x in svc.join_spam.job_order[-40:] if x in svc.join_spam.jobs]
    return web.json_response({"ok": True, "active": len(svc.join_spam._active_jobs()), "jobs": jobs})


async def h_joinspam_pool(request):
    svc = _svc(request)
    if svc.join_spam is None:
        return web.json_response({"ok": True, "enabled": False})
    return web.json_response({"ok": True, **svc.join_spam.pool_status()})


# AYAN worker compatibility: GET /status, GET/POST /invite
async def h_compat_status(request):
    svc = _svc(request)
    st = svc.invite_pool_status()
    return web.json_response({
        "online": st.get("online", 0), "total": st.get("total", 0),
        "ready": st.get("ready", 0), "preparing": st.get("preparing", 0),
        "busy": st.get("busy", 0),
    })


async def h_compat_invite(request):
    svc = _svc(request)
    if svc.pool is None:
        return web.json_response({"ok": False, "error": "invite engine is disabled"}, status=503)
    data = await _body(request)
    target = str(_get_param(data, request, "uid", "target", default="")).strip()
    if not _is_digits(target):
        return web.json_response({"ok": False, "error": "invalid uid"}, status=400)
    res = await svc.invite_one(target, tries=1, wait=0)
    if not res.get("ok"):
        res.setdefault("error", "invite failed")
    return web.json_response(res)


# ═══════════════════════════════════════════════════════════════
#  APP FACTORY
# ═══════════════════════════════════════════════════════════════

def make_app(cfg):
    api_secret = str(cfg.get("api_secret") or "")

    @web.middleware
    async def auth_mw(request, handler):
        if request.path in ("/", "/health"):
            return await handler(request)
        given = (request.headers.get("X-API-Key") or request.headers.get("X-Secret") or "").strip()
        if not given:
            auth = request.headers.get("Authorization", "")
            if auth.lower().startswith("bearer "):
                given = auth[7:].strip()
        if not given:
            given = (request.query.get("key") or "").strip()
        if not api_secret or not hmac.compare_digest(given.encode(), api_secret.encode()):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        return await handler(request)

    @web.middleware
    async def errors_mw(request, handler):
        try:
            return await handler(request)
        except web.HTTPException:
            raise
        except Exception as e:
            tb = traceback.format_exc()
            _log(f"handler error {request.method} {request.path}: {e!r}\n{tb}", "ERROR")
            return web.json_response({"ok": False, "error": f"{type(e).__name__}: {str(e)[:150]}"}, status=500)

    app = web.Application(middlewares=[errors_mw, auth_mw])
    app.router.add_get("/", h_root)
    app.router.add_get("/health", h_health)
    app.router.add_get("/api/status", h_status)
    app.router.add_get("/api/accounts", h_accounts)

    # friend spam
    app.router.add_post("/api/friend/start", h_friend_start)
    app.router.add_post("/api/friend/stop", h_friend_stop)
    app.router.add_post("/api/friend/stop/{job_id}", h_friend_stop_id)
    app.router.add_get("/api/friend/stats/{job_id}", h_friend_stats)
    app.router.add_get("/api/friend/jobs", h_friend_jobs)
    app.router.add_post("/api/friend/once", h_friend_once)
    # COOONT1 sp.py compatibility aliases (friend spam)
    app.router.add_post("/api/spam/start", h_friend_start)
    app.router.add_post("/api/spam/stop/{job_id}", h_friend_stop_id)
    app.router.add_get("/api/spam/stats/{job_id}", h_friend_stats)
    app.router.add_get("/api/spam/all", h_friend_jobs)
    app.router.add_post("/api/spam/once", h_friend_once)

    # invite spam
    app.router.add_post("/api/invite/start", h_invite_start)
    app.router.add_post("/api/invite/stop", h_invite_stop)
    app.router.add_post("/api/invite/stop/{job_id}", h_invite_stop_id)
    app.router.add_get("/api/invite/stats/{job_id}", h_invite_stats)
    app.router.add_get("/api/invite/jobs", h_invite_jobs)
    app.router.add_get("/api/invite/pool", h_invite_pool)
    app.router.add_post("/api/invite/one", h_invite_one)
    # join-request ("حجز") spam
    app.router.add_post("/api/joinspam/start", h_joinspam_start)
    app.router.add_post("/api/joinspam/stop", h_joinspam_stop)
    app.router.add_post("/api/joinspam/stop/{job_id}", h_joinspam_stop_id)
    app.router.add_get("/api/joinspam/stats/{job_id}", h_joinspam_stats)
    app.router.add_get("/api/joinspam/jobs", h_joinspam_jobs)
    app.router.add_get("/api/joinspam/pool", h_joinspam_pool)
    # AYAN worker compatibility
    app.router.add_get("/status", h_compat_status)
    app.router.add_get("/invite", h_compat_invite)
    app.router.add_post("/invite", h_compat_invite)

    async def on_startup(app):
        os.makedirs(_resolve(cfg.get("data_dir") or "data"), exist_ok=True)
        svc = SpamService(cfg)
        app["svc"] = svc
        await svc.start()

    async def on_cleanup(app):
        svc = app.get("svc")
        if svc is not None:
            try:
                await svc.stop()
            except Exception as e:
                _log(f"cleanup error: {e!r}", "WARN")

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


def main():
    cfg = load_config()
    global _LOG_FILE
    data_dir = _resolve(cfg.get("data_dir") or "data")
    try:
        os.makedirs(data_dir, exist_ok=True)
        _LOG_FILE = os.path.join(data_dir, "spam_api.log")
    except Exception:
        _LOG_FILE = None
    _log(f"config loaded: host={cfg['host']} port={cfg['port']} "
         f"friend_enabled={cfg['friend']['enabled']} invite_enabled={cfg['invite']['enabled']} "
         f"joinspam_enabled={cfg['join_spam']['enabled']} "
         f"invite_max={cfg['invite']['max_accounts']} friend_max={cfg['friend']['max_accounts']}")
    app = make_app(cfg)
    try:
        web.run_app(app, host=str(cfg.get("host") or "0.0.0.0"),
                    port=int(cfg.get("port") or 8080), print=None, access_log=None)
    except KeyboardInterrupt:
        _log("stopped")


if __name__ == "__main__":
    main()
