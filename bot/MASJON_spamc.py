# -*- coding: utf-8 -*-
"""MASJON SPAM API client — أوامر المالك للتحكم في استضافة السبام (MASJON_SPAM).

الإعداد: ملف MASJON_spam_api.json جنب البوت:
    {"url": "https://your-app.onrender.com", "key": "API_SECRET"}

أوامر المالك (وأيضاً الأدمنز ما عدا طلبات الصداقة وربط الاستضافة):
    /spam <uid> [المدة] [الفاصل]      سبام الصداقة + دعوات السكواد + الحجز مع بعض
                                      (للأدمن: دعوات + حجز فقط بلا طلبات صداقة)
    /fspam <uid> [المدة]              سبام طلبات الصداقة فقط (للمالك فقط، افتراضي 60 ثانية)
    /fspamstop                        إيقاف سبام الصداقة
    /ispam <uid> [المدة] [الفاصل]     سبام دعوات السكواد فقط (افتراضي 60s / 0.5s)
    /ispamstop                        إيقاف سبام الدعوات
    /hspam <uid> [المدة] [الفاصل]     سبام الحجز: طلبات انضمام للسكواد (افتراضي 60s / 0.2s)
                                      ملاحظة: الحجز يخدم كي الهدف يكون قائد سكواد (في اللوبي أو داخل مباراة بالسكواد)
    /hspamstop                        إيقاف سبام الحجز
    /spamstop                         إيقاف كل السبام (صداقة + دعوات + حجز)
    /spamstatus                       حالة الخدمة والحسابات
    /spamset <url> <key>              ربط الاستضافة (للمالك فقط، يتحقق منها قبل الحفظ)
    /spamset                          عرض الربط الحالي
    /spamhelp                         المساعدة
"""

import asyncio
import json
import os
import time

import aiohttp

import MASJON_theme as TH
from MASJON_friends import fmt_duration, parse_duration

_HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(_HERE, "MASJON_spam_api.json")

COMMANDS = (
    "/fspam", "/fspamstop", "/ispam", "/ispamstop", "/hspam", "/hspamstop",
    "/spamstatus", "/spamstop", "/spamset", "/spamhelp", "/spam",
)


# ─────────────────────────────────────────────
#  الإعداد
# ─────────────────────────────────────────────
def load_config():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        url = str(d.get("url") or d.get("api_url") or "").strip().rstrip("/")
        key = str(d.get("key") or d.get("api_key") or d.get("secret") or "").strip()
        return url, key
    except Exception:
        return "", ""


def save_config(url, key):
    tmp = CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"url": str(url).strip().rstrip("/"), "key": str(key).strip()},
                  f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_FILE)


def _norm_url(url):
    url = str(url or "").strip().rstrip("/")
    if url and not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    return url


def _mask_key(key):
    k = str(key or "")
    if len(k) <= 6:
        return "****"
    return k[:4] + "…" + k[-3:]


async def keepalive_loop(interval: float = 540.0):
    """Ping دوري لـ /health باش خدمة Render المجانية ما ترقدش (الخمول = 15 دقيقة).
    يبدا أوتوماتيك كي يكون الربط محفوظ، ويعاود يقرا الإعداد كل دورة."""
    await asyncio.sleep(15)
    while True:
        try:
            base, _key = load_config()
            if base:
                to = aiohttp.ClientTimeout(total=65, sock_connect=15)
                async with aiohttp.ClientSession(timeout=to, trust_env=False) as s:
                    async with s.get(base + "/health") as r:
                        st = r.status
                try:
                    print(f"[SPAM-CMD] keepalive {base} -> HTTP {st}", flush=True)
                except Exception:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception as e:
            try:
                print(f"[SPAM-CMD] keepalive error: {type(e).__name__}: {str(e)[:90]}", flush=True)
            except Exception:
                pass
        await asyncio.sleep(max(60.0, float(interval)))


# ─────────────────────────────────────────────
#  HTTP
# ─────────────────────────────────────────────
async def api_request(method, path, body=None, url=None, key=None, timeout=20):
    """طلب للـ API. يرجع dict فيه ok، ولا {"ok": False, "_error": ...}.
    كي الاستضافة تكون نائمة (Render free) نعاودو المحاولة تلقائياً حتى تفيق (~30-60s)."""
    cfg_url, cfg_key = load_config()
    base = _norm_url(url if url is not None else cfg_url)
    secret = str(key if key is not None else cfg_key or "").strip()
    if not base or not secret:
        return {"ok": False, "_error": "not_configured"}
    headers = {"X-API-Key": secret, "Content-Type": "application/json"}
    ssl_ctx = False if base.lower().startswith("http://") else None
    base_timeout = float(timeout or 20)
    # محاولة 1 قصيرة (نكشفو النعاس بسرعة) → محاولات أطول للـ cold start
    plan = [min(base_timeout, 12.0), max(base_timeout, 35.0), max(base_timeout, 50.0)]
    last_res = {"ok": False, "_error": "timeout"}
    for attempt, to_sec in enumerate(plan):
        to = aiohttp.ClientTimeout(total=to_sec, sock_connect=min(to_sec, 12.0))
        retryable = False
        try:
            # trust_env=False: ما نستعملوش بروكسي النظام (باش ما يطيحش الاتصال بالاستضافة)
            async with aiohttp.ClientSession(timeout=to, trust_env=False) as s:
                async with s.request(method, base + path, json=body, headers=headers,
                                     ssl=ssl_ctx) as r:
                    try:
                        data = await r.json(content_type=None)
                    except Exception:
                        txt = await r.text()
                        data = {"ok": False, "error": f"HTTP {r.status}: {txt[:140]}"}
                    if r.status == 401:
                        return {"ok": False, "_error": "unauthorized"}
                    if r.status in (502, 503, 504) and attempt < len(plan) - 1:
                        retryable = True
                        last_res = {"ok": False, "_error": f"HTTP {r.status}: {str(data.get('error') or '')[:90]}".strip(),
                                    "_status": r.status}
                    else:
                        if not isinstance(data, dict):
                            data = {"ok": False, "error": "invalid response"}
                        data.setdefault("_status", r.status)
                        return data
        except asyncio.TimeoutError:
            last_res = {"ok": False, "_error": "timeout"}
            retryable = True
        except aiohttp.ClientConnectorError as e:
            last_res = {"ok": False, "_error": f"connect: {str(e)[:90]}"}
            retryable = True
        except (aiohttp.ServerDisconnectedError, aiohttp.ClientOSError, OSError) as e:
            last_res = {"ok": False, "_error": f"connect: {type(e).__name__}: {str(e)[:70]}"}
            retryable = True
        except Exception as e:
            return {"ok": False, "_error": f"{type(e).__name__}: {str(e)[:90]}"}
        if not retryable or attempt == len(plan) - 1:
            break
        try:
            print(f"[SPAM-CMD] api {method} {path} attempt {attempt+1} failed ({last_res.get('_error')}) -> retry", flush=True)
        except Exception:
            pass
        await asyncio.sleep(2.0 if attempt == 0 else 4.0)
    return last_res


def _err_text(res):
    e = res.get("_error")
    if e == "not_configured":
        return "خدمة السبام ما راهاش مربوطة. المالك لازم يدير: /spamset <url> <key>"
    if e == "unauthorized":
        return "المفتاح (API key) غالط ولا ما عندوش صلاحية."
    if e == "timeout":
        return "الاستضافة ما جاوبتش في الوقت (timeout)."
    if e:
        return f"مشكل في الاتصال بالاستضافة: {e}"
    return str(res.get("error") or "خطأ غير معروف")[:160]


def _usage_fspam():
    return "\n".join([
        TH.title("سبام طلبات الصداقة", "👥", TH.GREEN),
        TH.item("/fspam <uid> [المدة]", "يبدا إرسال طلبات صداقة للهدف (افتراضي 60s)", cmd_color=TH.GOLD),
        TH.item("/fspamstop", "إيقاف سبام الصداقة", cmd_color=TH.GOLD),
        TH.note("مثال: /fspam 123456789 2m"),
    ])


def _usage_ispam():
    return "\n".join([
        TH.title("سبام دعوات السكواد (انضمام لفريق)", "📨", TH.CYAN),
        TH.item("/ispam <uid> [المدة] [الفاصل]", "دعوات سكواد للهدف (افتراضي 60s / 0.5s)", cmd_color=TH.GOLD),
        TH.item("/ispamstop", "إيقاف سبام الدعوات", cmd_color=TH.GOLD),
        TH.note("مثال: /ispam 123456789 2m 0.5"),
    ])


def _usage_hspam():
    return "\n".join([
        TH.title("سبام الحجز (طلبات الانضمام للسكواد)", "🎯", TH.CYAN),
        TH.item("/hspam <uid> [المدة] [الفاصل]", "طلبات انضمام (حجز) للسكواد (افتراضي 60s / 0.2s)", cmd_color=TH.GOLD),
        TH.item("/hspamstop", "إيقاف سبام الحجز", cmd_color=TH.GOLD),
        TH.note("الحجز يخدم كي الهدف يكون قائد سكواد (في اللوبي أو داخل مباراة بالسكواد). إلا ما كانش قائد سكواد، يدخل وضع انتظار خفيف حتى يولي قائد."),
        TH.note("مثال: /hspam 123456789 2m 0.2"),
    ])


def _usage_spam(is_owner=True):
    lines = [
        TH.title("السبام الكامل (صداقة + دعوات + حجز)" if is_owner else "السبام (دعوات + حجز)", "🔥", TH.AMBER),
        TH.item("/spam <uid> [المدة] [الفاصل]",
                ("سبام طلبات الصداقة + دعوات السكواد + الحجز مع بعض (افتراضي 60s / 0.5s)"
                 if is_owner else "دعوات السكواد + الحجز مع بعض (بدون طلبات صداقة — خاصة بالمالك)"),
                cmd_color=TH.GOLD),
        TH.item("/hspam <uid> [المدة] [الفاصل]", "سبام الحجز فقط: طلبات انضمام للسكواد", cmd_color=TH.GOLD),
        TH.item("/hspamstop", "إيقاف سبام الحجز", cmd_color=TH.GOLD),
        TH.item("/spamstop", "إيقاف كل السبام", cmd_color=TH.GOLD),
        TH.item("/spamstatus", "حالة الخدمة والجوبات", cmd_color=TH.GOLD),
        TH.note("الحجز يخدم كي الهدف يكون قائد سكواد (في اللوبي أو داخل مباراة بالسكواد)."),
        TH.note("مثال: /spam 123456789 2m 0.5"),
    ]
    if is_owner:
        lines.append(TH.note("لأمر واحد فقط: /fspam (صداقة) │ /ispam (دعوات) │ /hspam (حجز)"))
    else:
        lines.append(TH.note("كأدمن: سبام الصداقة (/fspam) وربط الاستضافة (/spamset) خاصين بالمالك."))
    return "\n".join(lines)


def _usage_help(is_owner=True):
    lines = [
        TH.title("السبام (للمالك والأدمنز)" if not is_owner else "السبام (للمالك)", "🔥", TH.AMBER),
        TH.item("/spam <uid> [المدة] [الفاصل]",
                "صداقة + دعوات + حجز" if is_owner else "دعوات + حجز (بدون صداقة)", cmd_color=TH.GOLD),
        TH.item("/hspam <uid> [المدة] [الفاصل]", "سبام الحجز (طلبات انضمام للسكواد)", cmd_color=TH.GOLD),
        TH.item("/hspamstop", "إيقاف سبام الحجز", cmd_color=TH.GOLD),
        TH.item("/spamstop", "إيقاف كل السبام", cmd_color=TH.GOLD),
        TH.item("/ispam <uid> [المدة] [الفاصل]", "سبام دعوات السكواد فقط", cmd_color=TH.GOLD),
        TH.item("/ispamstop", "إيقاف سبام الدعوات", cmd_color=TH.GOLD),
        TH.item("/spamstatus", "حالة الخدمة والحسابات", cmd_color=TH.GOLD),
    ]
    if is_owner:
        lines += [
            TH.item("/fspam <uid> [المدة]", "سبام طلبات الصداقة فقط", cmd_color=TH.GOLD),
            TH.item("/fspamstop", "إيقاف سبام الصداقة", cmd_color=TH.GOLD),
            TH.item("/spamset <url> <key>", "ربط استضافة السبام", cmd_color=TH.GOLD),
        ]
    else:
        lines.append(TH.note("أوامر طلبات الصداقة (/fspam) وربط الاستضافة (/spamset) خاصة بالمالك فقط."))
    lines.append(TH.footer(TH.AMBER, 18))
    return "\n".join(lines)


def _status_text(st):
    f = st.get("friend") or {}
    i = st.get("invite") or {}
    j = st.get("joinspam") or {}
    total = int(st.get("accounts_total") or 0)
    jtotal = int(st.get("join_accounts_total") or j.get("accounts") or 0)
    lines = [
        TH.title("حالة السبام", "⚡", TH.AMBER),
        TH.bullet(f"الخدمة: متصلة ✅ ({st.get('service', 'MASJON SPAM API')} v{st.get('version', '?')})",
                  mark="◆", mark_color=TH.GREEN),
        TH.bullet(f"الحسابات الكلية: {total}" + (f" (+{jtotal} للحجز)" if jtotal else ""),
                  mark="◆", mark_color=TH.CYAN),
    ]
    if f.get("enabled"):
        lines.append(TH.bullet(
            f"سبام الصداقة 👥: حسابات {f.get('accounts', 0)} │ JWT جاهزة {f.get('tokens_fresh', 0)}/{f.get('accounts', 0)}"
            f" │ جوبات خدامة {f.get('active_jobs', 0)}", mark="◆", mark_color=TH.CYAN))
        extra = []
        if f.get("logins_ok"):
            extra.append(f"دخولات ناجحة {f.get('logins_ok')}")
        if f.get("logins_failed"):
            extra.append(f"فاشلة {f.get('logins_failed')}")
        if extra:
            lines.append(TH.bullet(" │ ".join(extra), color=TH.MUTED, mark="•", mark_color=TH.MUTED))
        ferrs = f.get("errors") or {}
        if ferrs:
            top = sorted(ferrs.items(), key=lambda kv: -int(kv[1] or 0))[:2]
            lines.append(TH.bullet("آخر أخطاء الصداقة: " + " │ ".join(f"{k} ×{v}" for k, v in top),
                                   color=TH.AMBER, mark="⚠", mark_color=TH.AMBER))
    else:
        lines.append(TH.bullet("سبام الصداقة 👥: معطّل", color=TH.MUTED, mark="◆", mark_color=TH.MUTED))
    if i.get("enabled"):
        tot_i = int(i.get("total") or 0)
        lines.append(TH.bullet(
            f"سبام الدعوات 📨: أونلاين {i.get('online', 0)}/{tot_i} │ واجدين {i.get('ready', 0)}"
            f" │ يحضّرو {i.get('preparing', 0)}", mark="◆", mark_color=TH.CYAN))
        errs = i.get("errors") or {}
        if errs and i.get("online", 0) < tot_i:
            top = sorted(errs.items(), key=lambda kv: -int(kv[1] or 0))[:2]
            lines.append(TH.bullet("أخطاء: " + " │ ".join(f"{k} ×{v}" for k, v in top),
                                   color=TH.AMBER, mark="⚠", mark_color=TH.AMBER))
    else:
        lines.append(TH.bullet("سبام الدعوات 📨: معطّل", color=TH.MUTED, mark="◆", mark_color=TH.MUTED))
    if j.get("enabled"):
        lines.append(TH.bullet(
            f"سبام الحجز 🎯: حسابات {j.get('accounts', 0)} │ جلسات أونلاين {j.get('online_sessions', 0)}"
            f" │ جوبات خدامة {j.get('active_jobs', 0)}", mark="◆", mark_color=TH.CYAN))
        if j.get("current_job_id"):
            lines.append(TH.bullet(
                f"جوب الحجز الحالي: {j.get('current_target', '?')} │ مرسل {j.get('sent', 0)}"
                f" │ مؤكد {j.get('acked', 0)} │ مرفوض {j.get('rejected', 0)}",
                color=TH.MUTED, mark="•", mark_color=TH.CYAN))
        if j.get("standby"):
            lines.append(TH.bullet(
                f"⚠️ الحجز فـوضع انتظار: الهدف {j.get('current_target', '?')} ماشي قائد سكواد متاح دوك (كود 42). "
                "الإرسال الكثيف موقوف، وكل بضع ثواني كيتصيفط طلب واحد خفيف — أول ما يولي قائد سكواد فيه بلاصة خاوية يرجع يخدم أوتوماتيك.",
                color=TH.AMBER, mark="⚠", mark_color=TH.AMBER))
        ec = j.get("error_codes") or j.get("error_codes_total") or {}
        if ec:
            top = sorted(ec.items(), key=lambda kv: -int(kv[1] or 0))[:4]
            lines.append(TH.bullet("أكواد أخطاء الحجز: " + " │ ".join(f"كود {k} ×{v}" for k, v in top),
                                   color=TH.AMBER, mark="⚠", mark_color=TH.AMBER))
            if "42" in ec:
                lines.append(TH.bullet("كود 42 = الهدف ماشي قائد سكواد متاح (سولو/ماشي قائد/السكواد عامر) — لازم يكون قائد سكواد.",
                                       color=TH.AMBER, mark="⚠", mark_color=TH.AMBER))
        if j.get("acked_total"):
            lines.append(TH.bullet(f"مجموع تأكيدات الحجز: {j.get('acked_total', 0)}", color=TH.MUTED, mark="•", mark_color=TH.CYAN))
    else:
        lines.append(TH.bullet("سبام الحجز 🎯: معطّل", color=TH.MUTED, mark="◆", mark_color=TH.MUTED))
    jobs = st.get("jobs") or {}
    lines.append(TH.item("جوبات خدامة",
                         f"صداقة {jobs.get('friend_active', 0)} │ دعوات {jobs.get('invite_active', 0)}"
                         f" │ حجز {jobs.get('joinspam_active', 0)}"))
    lines.append(TH.footer(TH.AMBER, 18))
    return "\n".join(lines)


_join_watch_tasks = {}


def _stop_join_watch(target=None):
    if target is not None:
        keys = [str(target)]
    else:
        keys = list(_join_watch_tasks.keys())
    for k in keys:
        t = _join_watch_tasks.pop(k, None)
        if t is not None and not t.done():
            t.cancel()


async def _watch_join_target(reply, target, duration_s):
    """مراقبة جوب الحجز بعد بدايته: إلا الهدف ماشي قائد سكواد (وضع الانتظار/كود 42)
    نعلمو صاحب الأمر، وكي يرجع يخدم نعلموه حتى هو."""
    target = str(target)
    try:
        await asyncio.sleep(2.5)
        try:
            dur = float(duration_s or 60)
        except Exception:
            dur = 60.0
        end_at = time.time() + max(10.0, min(dur, 3 * 3600.0)) + 5.0
        warned = False
        polls = 0
        while time.time() < end_at:
            res = await api_request("GET", "/api/joinspam/jobs", timeout=15)
            if not res.get("ok"):
                await asyncio.sleep(3.0)
                continue
            job = None
            for it in (res.get("jobs") or []):
                if str(it.get("target")) == target and it.get("running"):
                    job = it
                    break
            if job is None:
                return
            standby = bool(job.get("standby"))
            acked = int(job.get("acked") or 0)
            if standby and not warned:
                warned = True
                try:
                    await reply("\n".join([
                        TH.title("تنبيه سبام الحجز", "⚠️", TH.AMBER),
                        TH.warn(f"الحساب {target} ماشي قائد سكواد متاح دوك (كود 42)."),
                        TH.note("الحجز وقف الإرسال الكثيف ودخل وضع انتظار خفيف باش ما نضيّعوش الحسابات."),
                        TH.note("أول ما يولي الهدف قائد سكواد فيه بلاصة خاوية، الحجز يرجع يخدم أوتوماتيك."),
                    ]))
                except Exception:
                    pass
            if warned and not standby:
                try:
                    await reply(TH.ok(f"✅ الحجز رجع يخدم على {target} (تأكيدات: {acked})."))
                except Exception:
                    pass
                return
            if (not warned) and acked > 0:
                return
            polls += 1
            await asyncio.sleep(2.5 if polls < 12 else 5.0)
    except asyncio.CancelledError:
        raise
    except Exception:
        pass


def _start_join_watch(reply, target, duration_s):
    target = str(target)
    old = _join_watch_tasks.pop(target, None)
    if old is not None and not old.done():
        old.cancel()
    _join_watch_tasks[target] = asyncio.create_task(
        _watch_join_target(reply, target, duration_s))


async def _stop_both(reply):
    _stop_join_watch()
    r1, r2, r3 = await asyncio.gather(
        api_request("POST", "/api/friend/stop", {}),
        api_request("POST", "/api/invite/stop", {}),
        api_request("POST", "/api/joinspam/stop", {}),
    )
    bad = [r for r in (r1, r2, r3) if not r.get("ok")]
    if bad and not any(r.get("ok") for r in (r1, r2, r3)):
        await reply(TH.err(_err_text(bad[0])))
        return
    n1 = int(r1.get("count") or len(r1.get("stopped") or [])) if r1.get("ok") else 0
    n2 = int(r2.get("count") or len(r2.get("stopped") or [])) if r2.get("ok") else 0
    n3 = int(r3.get("count") or len(r3.get("stopped") or [])) if r3.get("ok") else 0
    lines = [
        TH.title("إيقاف السبام", "🛑", TH.AMBER),
        TH.ok(f"توقفوا: صداقة {n1} │ دعوات {n2} │ حجز {n3}"),
    ]
    for label, r in (("الصداقة", r1), ("الدعوات", r2), ("الحجز", r3)):
        if not r.get("ok"):
            lines.append(TH.bullet(f"تعذّر إيقاف {label}: {_err_text(r)}", mark="⚠", mark_color=TH.AMBER))
    await reply("\n".join(lines))


# ─────────────────────────────────────────────
#  الأوامر
# ─────────────────────────────────────────────
async def handle_command(text, reply, is_owner=True):
    raw = (text or "").strip()
    parts = raw.split()
    if not parts:
        return
    cmd = parts[0].lower().split("@")[0]
    args = parts[1:]
    log = lambda m: print(f"[SPAM-CMD] {m}", flush=True)

    # ── قيود الأدمنز: إرسال طلبات الصداقة وربط الاستضافة للمالك فقط ──
    if not is_owner and cmd in ("/spamset", "/fspam"):
        if cmd == "/spamset":
            await reply(TH.err("ربط الاستضافة (/spamset) خاص بالمالك فقط."))
        else:
            await reply(TH.err("سبام الصداقة (إرسال طلبات صداقة) خاص بالمالك فقط."))
        return

    # ── /spamhelp ──
    if cmd == "/spamhelp":
        await reply(_usage_help(is_owner))
        return

    # ── /spamset ──
    if cmd == "/spamset":
        if len(args) < 2:
            url, key = load_config()
            if url and key:
                await reply("\n".join([
                    TH.title("ربط استضافة السبام", "🔗", TH.VIOLET),
                    TH.item("الرابط", url),
                    TH.item("المفتاح", _mask_key(key)),
                    TH.note("لتبديله: /spamset <url> <key>"),
                ]))
            else:
                await reply("\n".join([
                    TH.title("ربط استضافة السبام", "🔗", TH.VIOLET),
                    TH.warn("ما كاينش ربط محفوظ دوك."),
                    TH.note("الطريقة: /spamset <url> <key>"),
                ]))
            return
        cand_url = _norm_url(args[0])
        cand_key = args[1].strip()
        if not cand_url.lower().startswith(("http://", "https://")) or not cand_key:
            await reply(TH.err("الطريقة: /spamset <url> <key> (مثال: /spamset https://masjon-spam.onrender.com secret123)"))
            return
        log(f"spamset test url={cand_url}")
        res = await api_request("GET", "/api/status", url=cand_url, key=cand_key, timeout=20)
        if not res.get("ok"):
            await reply(TH.err(_err_text(res)))
            return
        try:
            save_config(cand_url, cand_key)
        except Exception as e:
            await reply(TH.err(f"ما قدرناش نحفظو الإعداد: {str(e)[:80]}"))
            return
        await reply("\n".join([
            TH.title("ربط استضافة السبام", "🔗", TH.VIOLET),
            TH.ok("تربطت الاستضافة بنجاح ✅"),
            TH.item("الرابط", cand_url),
            TH.item("الخدمة", f"{res.get('service', '?')} v{res.get('version', '?')}"),
            TH.item("الحسابات", str(res.get("accounts_total", 0))),
        ]))
        return

    # ── /spamstatus ──
    if cmd == "/spamstatus":
        res = await api_request("GET", "/api/status")
        if not res.get("ok"):
            await reply(TH.err(_err_text(res)))
            return
        await reply(_status_text(res))
        return

    # ── /spamstop ──
    if cmd == "/spamstop":
        await _stop_both(reply)
        return

    # ── /spam : صداقة + دعوات + حجز مع بعض (للأدمن: دعوات + حجز فقط) ──
    if cmd == "/spam":
        if not args or not args[0].isdigit():
            await reply(_usage_spam(is_owner))
            return
        target = args[0].strip()
        dur = 60.0
        interval = 0.5
        interval_given = len(args) > 2
        if len(args) > 1:
            pd = parse_duration(args[1])
            if not pd:
                await reply(TH.err("المدة ما فهمناهاش. مثال: 60s / 2m / 1h"))
                return
            dur = float(pd[0])
        if interval_given:
            try:
                interval = float(args[2].replace(",", "."))
            except Exception:
                interval = -1.0
            if interval <= 0:
                await reply(TH.err("الفاصل لازم يكون رقم موجب بالثواني (مثال: 1 ولا 0.5)."))
                return
            interval = max(0.2, min(interval, 60.0))
        join_payload = {"uid": target, "duration": dur}
        if interval_given:
            join_payload["interval"] = interval
        log(f"spam start target={target} dur={dur} interval={interval} owner={is_owner}")
        async def _friend_start():
            if not is_owner:
                return {"ok": True, "skipped": True}
            return await api_request("POST", "/api/friend/start", {"uid": target, "duration": dur})
        # نبداو الثلاثة (صداقة + دعوات + حجز) في نفس اللحظة بلا انتظار واحد وراء الآخر
        _raw = await asyncio.gather(
            _friend_start(),
            api_request("POST", "/api/invite/start",
                        {"uid": target, "duration": dur, "interval": interval}),
            api_request("POST", "/api/joinspam/start", join_payload),
            return_exceptions=True,
        )
        def _norm_res(r):
            if isinstance(r, dict):
                return r
            return {"ok": False, "_error": f"{type(r).__name__}: {str(r)[:80]}"}
        fres, ires, jres = (_norm_res(r) for r in _raw)
        f_ok = bool(fres.get("ok")) if is_owner else None
        i_ok = bool(ires.get("ok"))
        j_ok = bool(jres.get("ok"))
        attempted = [bool(i_ok), bool(j_ok)] + ([bool(f_ok)] if is_owner else [])
        title = ("السبام الكامل: صداقة + دعوات + حجز" if is_owner else "السبام: دعوات + حجز")
        if not any(attempted):
            err_lines = [TH.title(title, "🔥", TH.AMBER), TH.err("فشل بدء السبام:")]
            if is_owner:
                err_lines.append(TH.bullet("👥 الصداقة: " + _err_text(fres), mark="✖", mark_color=TH.RED))
            err_lines.append(TH.bullet("📨 الدعوات: " + _err_text(ires), mark="✖", mark_color=TH.RED))
            err_lines.append(TH.bullet("🎯 الحجز: " + _err_text(jres), mark="✖", mark_color=TH.RED))
            await reply("\n".join(err_lines))
            return
        lines = [TH.title(title, "🔥", TH.AMBER)]
        if is_owner:
            if f_ok:
                lines.append(TH.bullet(
                    f"👥 سبام الصداقة: بدا ✅ │ حسابات {fres.get('accounts', '?')} │ {fmt_duration(fres.get('duration') or dur)}",
                    mark="◆", mark_color=TH.GREEN))
                if fres.get("already_running"):
                    lines.append(TH.note("كان سبام صداقة خدام من قبل على نفس الهدف."))
            else:
                lines.append(TH.bullet("👥 سبام الصداقة: " + _err_text(fres),
                                       mark="✖", mark_color=TH.AMBER))
        else:
            lines.append(TH.note("كأدمن: سبام الصداقة معطّل (إرسال طلبات الصداقة خاص بالمالك)."))
        if i_ok:
            lines.append(TH.bullet(
                f"📨 سبام الدعوات: بدا ✅ │ حسابات {ires.get('accounts', '?')} │ {fmt_duration(ires.get('duration') or dur)} │ فاصل {ires.get('interval', interval)}s",
                mark="◆", mark_color=TH.GREEN))
            if ires.get("already_running"):
                lines.append(TH.note("كان سبام دعوات خدام من قبل على نفس الهدف."))
        else:
            lines.append(TH.bullet("📨 سبام الدعوات: " + _err_text(ires),
                                   mark="✖", mark_color=TH.AMBER))
        if j_ok:
            lines.append(TH.bullet(
                f"🎯 سبام الحجز: بدا ✅ │ حسابات {jres.get('accounts', '?')} │ {fmt_duration(jres.get('duration') or dur)} │ فاصل {jres.get('interval', 0.2)}s",
                mark="◆", mark_color=TH.GREEN))
            if jres.get("already_running"):
                lines.append(TH.note("كان سبام حجز خدام من قبل على نفس الهدف."))
        else:
            lines.append(TH.bullet("🎯 سبام الحجز: " + _err_text(jres),
                                   mark="✖", mark_color=TH.AMBER))
        lines.append(TH.note("الحجز يخدم كي الهدف يكون قائد سكواد (في اللوبي أو داخل مباراة بالسكواد)."))
        lines.append(TH.note("للإيقاف: /spamstop │ الحالة: /spamstatus"))
        await reply("\n".join(lines))
        if j_ok:
            _start_join_watch(reply, target, jres.get("duration") or dur)
        return

    # ── /fspam ──
    if cmd == "/fspam":
        if not args or not args[0].isdigit():
            await reply(_usage_fspam())
            return
        target = args[0].strip()
        dur = 60.0
        if len(args) > 1:
            pd = parse_duration(args[1])
            if not pd:
                await reply(TH.err("المدة ما فهمناهاش. مثال: 60s / 2m / 1h"))
                return
            dur = float(pd[0])
        log(f"fspam start target={target} dur={dur}")
        res = await api_request("POST", "/api/friend/start", {"uid": target, "duration": dur})
        if not res.get("ok"):
            await reply(TH.err(_err_text(res)))
            return
        lines = [
            TH.title("سبام طلبات الصداقة", "👥", TH.GREEN),
            TH.ok(f"بدا السبام على الإيدي {target}"),
            TH.item("الحسابات", str(res.get("accounts", "?"))),
            TH.item("المدة", fmt_duration(res.get("duration") or dur)),
            TH.item("التأخير بين الدورات", f"{res.get('delay', '?')}s"),
        ]
        if res.get("already_running"):
            lines.insert(1, TH.warn("كاين سبام خدام من قبل على نفس الهدف."))
        lines.append(TH.note("للإيقاف: /fspamstop"))
        await reply("\n".join(lines))
        return

    # ── /fspamstop ──
    if cmd == "/fspamstop":
        res = await api_request("POST", "/api/friend/stop", {})
        if not res.get("ok"):
            await reply(TH.err(_err_text(res)))
            return
        n = int(res.get("count") or len(res.get("stopped") or []))
        if n:
            await reply(TH.ok(f"توقف سبام الصداقة ({n} جوب)."))
        else:
            await reply(TH.info("ما كانش سبام صداقة خدام دوك."))
        return

    # ── /ispam ──
    if cmd == "/ispam":
        if not args or not args[0].isdigit():
            await reply(_usage_ispam())
            return
        target = args[0].strip()
        dur = 60.0
        interval = 0.5
        if len(args) > 1:
            pd = parse_duration(args[1])
            if not pd:
                await reply(TH.err("المدة ما فهمناهاش. مثال: 60s / 2m / 1h"))
                return
            dur = float(pd[0])
        if len(args) > 2:
            try:
                interval = float(args[2].replace(",", "."))
            except Exception:
                interval = -1.0
            if interval <= 0:
                await reply(TH.err("الفاصل لازم يكون رقم موجب بالثواني (مثال: 0.5 ولا 1)."))
                return
            interval = max(0.2, min(interval, 60.0))
        log(f"ispam start target={target} dur={dur} interval={interval}")
        res = await api_request("POST", "/api/invite/start",
                                {"uid": target, "duration": dur, "interval": interval})
        if not res.get("ok"):
            await reply(TH.err(_err_text(res)))
            return
        lines = [
            TH.title("سبام دعوات السكواد", "📨", TH.CYAN),
            TH.ok(f"بدا السبام على الإيدي {target}"),
            TH.item("الحسابات", str(res.get("accounts", "?"))),
            TH.item("المدة", fmt_duration(res.get("duration") or dur)),
            TH.item("الفاصل", f"{res.get('interval', interval)}s"),
        ]
        if res.get("already_running"):
            lines.insert(1, TH.warn("كاين سبام خدام من قبل على نفس الهدف."))
        lines.append(TH.note("للإيقاف: /ispamstop"))
        await reply("\n".join(lines))
        return

    # ── /ispamstop ──
    if cmd == "/ispamstop":
        res = await api_request("POST", "/api/invite/stop", {})
        if not res.get("ok"):
            await reply(TH.err(_err_text(res)))
            return
        n = int(res.get("count") or len(res.get("stopped") or []))
        if n:
            await reply(TH.ok(f"توقف سبام الدعوات ({n} جوب)."))
        else:
            await reply(TH.info("ما كانش سبام دعوات خدام دوك."))
        return

    # ── /hspam : سبام الحجز (طلبات انضمام للسكواد) ──
    if cmd == "/hspam":
        if not args or not args[0].isdigit():
            await reply(_usage_hspam())
            return
        target = args[0].strip()
        dur = 60.0
        interval = None
        if len(args) > 1:
            pd = parse_duration(args[1])
            if not pd:
                await reply(TH.err("المدة ما فهمناهاش. مثال: 60s / 2m / 1h"))
                return
            dur = float(pd[0])
        if len(args) > 2:
            try:
                interval = float(args[2].replace(",", "."))
            except Exception:
                interval = -1.0
            if interval <= 0:
                await reply(TH.err("الفاصل لازم يكون رقم موجب بالثواني (مثال: 0.5 ولا 1)."))
                return
            interval = max(0.2, min(interval, 60.0))
        payload = {"uid": target, "duration": dur}
        if interval is not None:
            payload["interval"] = interval
        log(f"hspam start target={target} dur={dur} interval={interval} owner={is_owner}")
        res = await api_request("POST", "/api/joinspam/start", payload)
        if not res.get("ok"):
            await reply(TH.err(_err_text(res)))
            return
        lines = [
            TH.title("سبام الحجز (طلبات الانضمام للسكواد)", "🎯", TH.CYAN),
            TH.ok(f"بدا السبام على الإيدي {target}"),
            TH.item("الحسابات", str(res.get("accounts", "?"))),
            TH.item("المدة", fmt_duration(res.get("duration") or dur)),
            TH.item("الفاصل", f"{res.get('interval', interval or 0.2)}s"),
        ]
        if res.get("already_running"):
            lines.insert(1, TH.warn("كاين سبام حجز خدام من قبل على نفس الهدف."))
        lines.append(TH.note("الحجز يخدم كي الهدف يكون قائد سكواد (في اللوبي أو داخل مباراة بالسكواد)."))
        lines.append(TH.note("إلا ما كانش قائد سكواد، الحجز يدخل وضع انتظار خفيف حتى يولي قائد — بلا ما تضيع الحسابات."))
        lines.append(TH.note("للإيقاف: /hspamstop ولا /spamstop"))
        await reply("\n".join(lines))
        _start_join_watch(reply, target, res.get("duration") or dur)
        return

    # ── /hspamstop ──
    if cmd == "/hspamstop":
        _stop_join_watch()
        res = await api_request("POST", "/api/joinspam/stop", {})
        if not res.get("ok"):
            await reply(TH.err(_err_text(res)))
            return
        n = int(res.get("count") or len(res.get("stopped") or []))
        if n:
            await reply(TH.ok(f"توقف سبام الحجز ({n} جوب)."))
        else:
            await reply(TH.info("ما كانش سبام حجز خدام دوك."))
        return
