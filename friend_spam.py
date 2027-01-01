"""MASJON Friend-Request Spam Engine (adapted from COOONT1 sp.py).

Sends friend requests to a target UID from every configured game account,
in cycles, with a persistent JWT token cache.  The cached JWT is refreshed
automatically when it is missing, expired, close to expiry, or rejected by
the server (TOKEN / UNAUTH / HTTP 401).
"""

import asyncio
import base64
import json
import os
import time

import aiohttp

import MASJON_spam_proto as proto

TOKEN_REFRESH_MARGIN = 1800.0      # refresh JWT when less than 30 min remain
JWT_FALLBACK_TTL = 6 * 3600        # if there is no exp claim: refresh after 6h


def jwt_exp(token):
    """Return the `exp` (unix seconds) of a JWT, or None."""
    try:
        payload = str(token).split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload).decode("utf-8", "ignore"))
        exp = data.get("exp")
        return float(exp) if exp else None
    except Exception:
        return None


class FriendSpamEngine:
    """Friend-request spam over a pool of game accounts."""

    def __init__(self, accounts, data_dir=".", concurrency=30,
                 refresh_margin=TOKEN_REFRESH_MARGIN, log=None, state_file=None,
                 account_cooldown=20.0):
        """accounts: iterable of (uid, password) tuples."""
        seen = set()
        self.accounts = []
        for it in accounts:
            uid = str(it[0]).strip()
            pw = str(it[1]).strip()
            if uid and pw and uid not in seen:
                seen.add(uid)
                self.accounts.append((uid, pw))
        self.creds = dict(self.accounts)
        self.concurrency = max(1, int(concurrency))
        self.refresh_margin = float(refresh_margin)
        # BR_REQUEST_TOO_FREQUENTLY: per-account pause before sending again
        self.account_cooldown = max(0.0, float(account_cooldown or 0.0))
        self._cooldown_until = {}         # uid -> unix ts until which we skip sending
        self.data_dir = data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        self.tokens_file = state_file or os.path.join(self.data_dir, "tokens_friend.json")
        self.log = log or (lambda msg: print(msg, flush=True))
        self.tokens = self._load_tokens()
        self._tokens_dirty = False
        self.jobs = {}                    # job_id -> job dict
        self.job_order = []               # keep insertion order
        self._seq = 0
        self.last_errors = {}             # uid -> last error text
        self.last_ok_at = {}              # uid -> timestamp of last successful request
        self.logins_ok = 0
        self.logins_failed = 0

    # ── token cache ──────────────────────────────────────────────
    def _load_tokens(self):
        try:
            with open(self.tokens_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            out = {}
            if isinstance(data, dict):
                for k, v in data.items():
                    if isinstance(v, dict):
                        tok = v.get("jwt") or v.get("token")
                    else:
                        tok = v
                    if tok:
                        out[str(k)] = str(tok)
            return out
        except Exception:
            return {}

    def _save_tokens(self):
        try:
            tmp = self.tokens_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.tokens, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.tokens_file)
            self._tokens_dirty = False
        except Exception as e:
            self.log(f"friend tokens save error: {e!r}")

    def _token_is_fresh(self, uid):
        """JWT exists and is not expired / close to expiry."""
        tok = self.tokens.get(uid)
        if not tok:
            return False
        exp = jwt_exp(tok)
        if exp is None:
            # no exp claim visible: keep it until the server rejects it
            # (the 401 / TOKEN retry path refreshes it automatically)
            return True
        return exp - time.time() > self.refresh_margin

    async def _login_token(self, session, uid):
        """OAuth guest token + MajorLogin -> fresh JWT (with exp decoded)."""
        pw = self.creds.get(uid)
        if not pw:
            return None
        td = await proto.oauth(session, uid, pw)
        if not td:
            return None
        open_id = td.get("open_id")
        access_token = td.get("access_token")
        if not open_id or not access_token:
            return None
        ml = await proto.major_login(session, proto.build_major(open_id, access_token))
        if not ml:
            return None
        pb_ = None
        for off in (0, 64, 10, 2, 8, 16, 32):
            try:
                cand = proto.parse_pb(ml[off:])
                if 8 in cand and 1 in cand and 22 in cand and 23 in cand:
                    pb_ = cand
                    break
            except Exception:
                continue
        if pb_ is None:
            return None
        jwt_b = pb_[8][0]
        jwt = jwt_b.decode("utf-8", "ignore") if isinstance(jwt_b, bytes) else str(jwt_b)
        if not jwt or len(jwt) < 20:
            return None
        return jwt

    async def _get_token(self, session, uid):
        tok = self.tokens.get(uid)
        if tok and self._token_is_fresh(uid):
            return tok
        try:
            new_tok = await self._login_token(session, uid)
        except Exception as e:
            self._set_error(uid, f"login error: {str(e)[:70]}")
            new_tok = None
        if new_tok:
            self.tokens[uid] = new_tok
            self._tokens_dirty = True
            self.logins_ok += 1
            return new_tok
        # login failed: keep an existing token only if it is not expired yet
        if tok and (jwt_exp(tok) or 0) > time.time() + 60:
            return tok
        self.logins_failed += 1
        return None

    # ── background warm-up: pre-login JWT tokens so jobs fire immediately ──
    async def warmup(self):
        need = [uid for uid, _ in self.accounts
                if not (self.tokens.get(uid) and self._token_is_fresh(uid))]
        if not need or self.find_active():
            return 0, 0
        conn = aiohttp.TCPConnector(limit=0, limit_per_host=0, ssl=proto.make_ssl(),
                                    ttl_dns_cache=300)
        timeout = aiohttp.ClientTimeout(total=18, connect=8)
        sem = asyncio.Semaphore(max(1, min(self.concurrency, 30)))
        ok = 0

        async def _one(uid):
            nonlocal ok
            async with sem:
                tok = await self._get_token(session, uid)
                if tok:
                    ok += 1

        async with aiohttp.ClientSession(connector=conn, timeout=timeout) as session:
            await asyncio.gather(*[_one(u) for u in need], return_exceptions=True)
        if self._tokens_dirty:
            self._save_tokens()
        return ok, len(need) - ok

    async def warmup_loop(self):
        first = True
        while True:
            try:
                if first:
                    await asyncio.sleep(0.5)
                ok, failed = await self.warmup()
                if first or failed:
                    self.log(f"friend token warmup: ok={ok} failed={failed} "
                             f"cached={len(self.tokens)}/{len(self.accounts)}")
                first = False
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.log(f"friend warmup error: {type(e).__name__}: {str(e)[:80]}")
            await asyncio.sleep(30.0)

    # ── per-account bookkeeping ──────────────────────────────────
    def _set_error(self, uid, text):
        clean = " ".join(str(text or "").split())[:110]
        if clean:
            self.last_errors[uid] = clean

    def _clear_error(self, uid):
        self.last_errors.pop(uid, None)
        self.last_ok_at[uid] = time.time()

    def error_summary(self, limit=10):
        """أكثر أسباب الفشل تكراراً حالياً: {reason: accounts_count}."""
        counts = {}
        for txt in self.last_errors.values():
            key = " ".join(str(txt or "").split())[:90]
            if key:
                counts[key] = counts.get(key, 0) + 1
        items = sorted(counts.items(), key=lambda kv: -kv[1])
        return dict(items[:max(1, int(limit or 10))])

    # ── one account ──────────────────────────────────────────────
    async def _send_one(self, session, sem, uid, target, stats):
        errs = stats.setdefault("errors", {})

        def fail(msg):
            stats["failed"] += 1
            self._set_error(uid, msg)
            clean = " ".join(str(msg or "").split())[:90] or "unknown error"
            errs[clean] = errs.get(clean, 0) + 1

        async with sem:
            try:
                cool = float(self._cooldown_until.get(uid) or 0.0)
                if cool > time.time():
                    fail(f"cooldown {int(cool - time.time()) + 1}s (too frequent)")
                    return
                for attempt in (0, 1):
                    tok = await self._get_token(session, uid)
                    if not tok:
                        fail("login failed")
                        return
                    ok, code, txt = await proto.send_friend_request(session, target, tok)
                    if ok:
                        stats["success"] += 1
                        self._clear_error(uid)
                        return
                    if "ALREADY_SENT_REQUEST" in txt:
                        stats["already"] += 1
                        self._clear_error(uid)
                        return
                    if "TOO_FREQUENT" in txt:
                        # server-side rate limit for this sender: pause it
                        if self.account_cooldown > 0:
                            self._cooldown_until[uid] = time.time() + self.account_cooldown
                        fail(f"too frequent -> cooldown {int(self.account_cooldown)}s")
                        return
                    auth_err = ("TOKEN" in txt) or ("UNAUTH" in txt) or (code == 401)
                    if auth_err and attempt == 0:
                        # cached JWT was rejected -> drop it and retry once with a fresh login
                        self.tokens.pop(uid, None)
                        self._tokens_dirty = True
                        continue
                    first_line = " ".join(str(txt or "").split())
                    fail(f"HTTP {code}: {first_line[:70]}" if first_line else f"HTTP {code}")
                    return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                fail(f"error: {str(e)[:70]}")

    # ── one full cycle over all accounts ─────────────────────────
    async def run_once(self, target, uids=None):
        target = str(target).strip()
        base = {"success": 0, "already": 0, "failed": 0, "errors": {}, "skipped_cooldown": 0}
        if not target.isdigit():
            return {**base, "total": 0, "error": "invalid target uid"}
        if uids is None:
            uids = [u for u, _ in self.accounts]
        uids = [str(u) for u in uids if str(u) in self.creds]
        if not uids:
            return {**base, "total": 0, "error": "no accounts configured"}
        now = time.time()
        ready = [u for u in uids if float(self._cooldown_until.get(u) or 0.0) <= now]
        cooling = len(uids) - len(ready)
        if not ready:
            return {**base, "total": 0, "skipped_cooldown": cooling}
        uids = ready
        stats = {"success": 0, "already": 0, "failed": 0, "errors": {}}
        conn = aiohttp.TCPConnector(limit=0, limit_per_host=0, ssl=proto.make_ssl(),
                                    ttl_dns_cache=300)
        timeout = aiohttp.ClientTimeout(total=18, connect=8)
        sem = asyncio.Semaphore(self.concurrency)
        async with aiohttp.ClientSession(connector=conn, timeout=timeout) as session:
            await asyncio.gather(*[
                self._send_one(session, sem, uid, target, stats) for uid in uids
            ])
        if self._tokens_dirty:
            self._save_tokens()
        stats["total"] = len(uids)
        stats["skipped_cooldown"] = cooling
        return stats

    # ── jobs (looping cycles for a duration) ─────────────────────
    def list_jobs(self):
        out = []
        for jid in self.job_order[-40:]:
            j = self.jobs.get(jid)
            if j:
                out.append(self.public_job(j))
        return out

    @staticmethod
    def public_job(j):
        return {k: j.get(k) for k in (
            "job_id", "target", "duration", "delay", "running", "cycles",
            "success", "already", "failed", "started_at", "ends_at",
            "finished_at", "last_cycle", "last_errors", "error")}

    def get_job(self, job_id):
        return self.jobs.get(str(job_id))

    def find_active(self, target=None):
        out = []
        for jid in self.job_order:
            j = self.jobs.get(jid)
            if not j or not j.get("running"):
                continue
            if target is None or str(j.get("target")) == str(target):
                out.append(j)
        return out

    def start_job(self, target, duration=60.0, delay=1.0):
        target = str(target).strip()
        if not target.isdigit():
            raise ValueError("invalid target uid")
        # one running job per target (return the existing one)
        for j in self.find_active(target):
            return j["job_id"], j, True
        self._seq += 1
        jid = f"f{int(time.time() * 1000)}-{self._seq}"
        now = time.time()
        job = {
            "job_id": jid, "target": target,
            "duration": float(duration), "delay": max(0.0, float(delay)),
            "running": True, "cycles": 0, "success": 0, "already": 0, "failed": 0,
            "started_at": now, "ends_at": now + float(duration),
            "finished_at": None, "last_cycle": None, "last_errors": {}, "error": None,
            "_stop": asyncio.Event(), "_task": None,
        }
        self.jobs[jid] = job
        self.job_order.append(jid)
        # keep the job list bounded
        if len(self.job_order) > 120:
            for old in self.job_order[:-120]:
                self.jobs.pop(old, None)
            self.job_order = self.job_order[-120:]
        job["_task"] = asyncio.create_task(self._job_loop(job))
        return jid, job, False

    async def _job_loop(self, job):
        try:
            while not job["_stop"].is_set() and time.time() < job["ends_at"]:
                target = job["target"]
                uids = job.get("uids")
                res = await self.run_once(target, uids=uids)
                job["cycles"] += 1
                for k in ("success", "already", "failed"):
                    job[k] += int(res.get(k) or 0)
                errs = res.get("errors") or {}
                top_errs = dict(sorted(errs.items(), key=lambda kv: -kv[1])[:5])
                job["last_errors"] = top_errs
                job["last_cycle"] = {
                    "success": res.get("success", 0), "already": res.get("already", 0),
                    "failed": res.get("failed", 0), "total": res.get("total", 0),
                    "skipped_cooldown": res.get("skipped_cooldown", 0),
                    "errors": top_errs,
                }
                # وقف ذكي: إذا الهدف عامر بطلبات الصداقة (BR_FRIEND_GUEST_MAX_REQUEST)
                # ولا كل الحسابات راهم صيفطو/مستنيين، ما نضيّعوش الدورات.
                succ = int(res.get("success") or 0)
                already = int(res.get("already") or 0)
                fail_n = int(res.get("failed") or 0)
                if succ == 0 and already == 0 and fail_n > 0:
                    maxed = sum(v for k, v in errs.items() if "BR_FRIEND_GUEST_MAX_REQUEST" in k)
                    if maxed >= max(1, int(fail_n * 0.7)):
                        job["error"] = ("target_max_requests: BR_FRIEND_GUEST_MAX_REQUEST "
                                        "(target reached max pending friend requests)")
                        break
                if succ == 0 and already > 0 and fail_n == 0:
                    job["error"] = "all_accounts_already_sent (no new accounts can send)"
                    break
                # wait delay / remaining duration, interruptible by stop
                remaining = job["ends_at"] - time.time()
                wait = min(max(job.get("delay") or 0.0, 0.0), max(0.0, remaining))
                if wait > 0:
                    try:
                        await asyncio.wait_for(job["_stop"].wait(), timeout=wait)
                    except asyncio.TimeoutError:
                        pass
        except asyncio.CancelledError:
            pass
        except Exception as e:
            job["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        finally:
            job["running"] = False
            job["finished_at"] = time.time()
            if self._tokens_dirty:
                self._save_tokens()

    def stop_job(self, job_id=None, target=None, stop_all=False):
        """Stop by job_id, or by target uid, or all running jobs. Returns stopped ids."""
        stopped = []
        if stop_all:
            jobs = self.find_active()
        elif job_id:
            j = self.jobs.get(str(job_id))
            jobs = [j] if j and j.get("running") else []
        elif target:
            jobs = self.find_active(str(target))
        else:
            jobs = self.find_active()
        for j in jobs:
            j["_stop"].set()
            t = j.get("_task")
            if t is not None and not t.done():
                t.cancel()
            stopped.append(j["job_id"])
        return stopped

    async def shutdown(self):
        for jid in [j["job_id"] for j in self.find_active()]:
            self.stop_job(job_id=jid)
        for jid in list(self.job_order):
            j = self.jobs.get(jid)
            t = j.get("_task") if j else None
            if t is not None and not t.done():
                try:
                    await asyncio.wait_for(t, timeout=2)
                except Exception:
                    t.cancel()
        if self._tokens_dirty:
            self._save_tokens()

    def status(self):
        return {
            "enabled": True,
            "accounts": len(self.accounts),
            "tokens_cached": len(self.tokens),
            "tokens_fresh": sum(1 for u, _ in self.accounts if self._token_is_fresh(u)),
            "logins_ok": self.logins_ok,
            "logins_failed": self.logins_failed,
            "active_jobs": len(self.find_active()),
            "errors": self.error_summary(5),
            "cooldown_accounts": sum(1 for t in self._cooldown_until.values() if t > time.time()),
        }
