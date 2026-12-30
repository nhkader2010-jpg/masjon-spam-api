---
title: MASJON SPAM API
emoji: 🔥
colorFrom: red
colorTo: gray
sdk: docker
app_port: 8080
pinned: false
---

# MASJON SPAM API

خدمة السبام الخاصة ببوت MASJON (صداقة + دعوات سكواد).

- `GET /health` — فحص الصحة (عام).
- باقي المسارات محمية بهيدر `X-API-Key` (يتظبط من Secrets/variables تاع الـ Space).
- الإعداد يتبدّل من متغيرات البيئة: `API_SECRET`, `INVITE_MAX_ACCOUNTS`, ...
