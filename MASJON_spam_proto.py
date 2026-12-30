"""MASJON friend-spam protocol helpers — extracted from COOONT1 sp.py (Flask-free)."""
import os
import time
import ssl
import uuid
import random

import aiohttp
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

xK = bytes([52, 62, 33, 63, 68, 77, 70, 42, 52, 85, 43, 58, 84, 36, 46, 52])
xV = bytes([116, 114, 117, 49, 42, 101, 78, 33, 116, 73, 67, 46, 98, 125, 106, 126])

RELEASE_VER = "OB56"
GAME_VER = "1.135.3"
GAME_VER_CODE = "2019121489"
UNITY_VERSION = "2018.4.12f1"
UNITY_USER_AGENT = "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)"

LOGIN_HOST = "loginbp.ppmainecoonghj.com"
CLIENT_HOST = "clientbp.ppmainecoonghj.com"
OAUTH_URL = "https://100067.connect.garena.com/api/v2/oauth/guest/token:grant"
CLIENT_SECRET = "2ee44819e9b4598845141067b281621874d0d5d7af9d8f7e00c1e54715b7d1e3"

F57 = "7428b253defc164018c604a1ebbfebdf"
F74 = "/data/app/com.dts.freefireth-IvlePL3CBy1rVOMJGfd-wA==/lib/arm64"
F77 = "2005116b63d621a3d42d55a46afff998|/data/app/com.dts.freefireth-IvlePL3CBy1rVOMJGfd-wA==/base.apk"
F94 = "KqsHT60SZJ2vbUIUIKXlL1vAhOPCowY+c96F3FQ1xVV6FLAULrqvG8rcurMU2tygUYH9ae+rcUYyH9rNoJ/pdHo7KP0="
F102 = bytes.fromhex("42501612005d5e004a570f445e07160e4a6e0f020f5d0f7d5c0f7c0b535d6d0f0262")
F106 = "https://dl.ak.freefiremobile.com/live/ABHotUpdates/|https://core-ak.freefiremobile.com/live/ABHotUpdates/|6a424c8e961f5b2ca2bb70259b5a2685"
F107 = "1.108e74e66cea27d2"
F108 = bytes.fromhex(
    "47475245010101007a020000cff8833a5bee5906e5491c638e6fa114a744e3e5e131eac82310a768847fb8358a817489c1945625a1344568c754ead36f88f25313b5749eecaaaa3a81f91d6bf2efab57aec61f459261933d46ac0835f156906845d2bf0a36bc2dcbfaecd52f398451f027a960103c56929296c279bb428a2fb877d51a453853da6dae08a5cf7177ff990b78adcf8e13e4ec37ba9d6573f3fcbb33f24c455cdf062fec3ff9c2f920dbec40bd27f1703dbf258c6a335cfcc6a1da0ea6d8f1398c3c30cb71664fda515b81ea574bd5e9d17e0f4893a1fcbc9ad0397476ae29c6181d6bdaaef5139dda6120f23ba15654edbbf9b656ad8892debe8e2ca14be60c59ef8e02af8521c3fc7b6ca72be69a0124992a6149ce372031053a0de911d0b69fdab5eb3111e7bca4214ec70c770dce025496730de0e0674e3a9574872596193b399aa4ac78a77ba91499bb9eddd50d5bb76b74ed9bb34ffddfad145caa8c627e09b1b9845c71a38bc4b8551d706a8bcb7906a1db46a8e28b93110e64aafe19c65fca22871b347a1bb1274ef34aa3dca5a13538039969970023565968470f021627f84062e8d6a86a527fd61e8bf0e5fe6a76a06bf338f4369ab0ebe1f1968d814ced7504ccc7fe6af86bb1eb3a2e243ededc38d72b41b414c398500d3132147b991c589cd1096b1d3d777c2cfae8076f044e1812cdfc645af4eeacaa57ebc8636ae5390c52b7206754ed5674b94cdf124878f56682cfc10b4c9c2695a74afb63a47b106ad76688cf936554d9dca3bcf20da3c5f52842dc7449c32c4323bb748753eb5839303c482e3b25471ab4f75c507354a478f1f0c6cab601d4e63653c5bc756dd5cd687d47b0825bda0b728faef36a9db60cd2e8e2dfe001a94fc5f7773117c13ca7d97ea3578ef3933ce6db8f5394665aebebd4ea34b7e009744519255da18e0e8c11cd3e54"
)


def make_ssl():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def vr(n):
    r = []
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            b |= 0x80
        r.append(b)
        if not n:
            break
    return bytes(r)


def pb(fields):
    p = bytearray()
    for f, v in fields.items():
        if isinstance(v, bool):
            p.extend(vr((f << 3) | 0))
            p.extend(vr(1 if v else 0))
        elif isinstance(v, int):
            p.extend(vr((f << 3) | 0))
            p.extend(vr(v))
        elif isinstance(v, str):
            d = v.encode()
            p.extend(vr((f << 3) | 2))
            p.extend(vr(len(d)))
            p.extend(d)
        elif isinstance(v, (bytes, bytearray)):
            d = bytes(v)
            p.extend(vr((f << 3) | 2))
            p.extend(vr(len(d)))
            p.extend(d)
    return bytes(p)


def read_varint(data, pos):
    result = 0
    shift = 0
    while pos < len(data):
        b = data[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    return result, pos


def parse_pb(data):
    fields = {}
    pos = 0
    n = len(data)
    while pos < n:
        try:
            key, pos = read_varint(data, pos)
        except Exception:
            break
        fn = key >> 3
        wt = key & 0x07
        try:
            if wt == 0:
                val, pos = read_varint(data, pos)
            elif wt == 2:
                ln, pos = read_varint(data, pos)
                val = data[pos:pos + ln]
                pos += ln
            elif wt == 5:
                val = data[pos:pos + 4]
                pos += 4
            elif wt == 1:
                val = data[pos:pos + 8]
                pos += 8
            else:
                break
        except Exception:
            break
        fields.setdefault(fn, []).append(val)
    return fields


def build_major(open_id, access_token):
    fields = {
        3: time.strftime("%Y-%m-%d %H:%M:%S"),
        4: "free fire",
        5: 1,
        7: GAME_VER,
        8: "Android OS 9 / API-28 (PQ3A.190605.09022056/3793265)",
        9: "Handheld",
        10: "Verizon",
        11: "WIFI",
        12: 1280,
        13: 720,
        14: "240",
        15: "x86-64 SSE3 SSE4.1 SSE4.2 AVX | 2865 | 4",
        16: 7971,
        17: "Adreno (TM) 750",
        18: "OpenGL ES 3.1 v1",
        19: f"Google|{uuid.uuid4()}",
        20: f"103.158.248.{random.randint(1, 254)}",
        21: "en",
        22: str(open_id),
        23: "4",
        24: "Handheld",
        25: "Xiaomi 2210132C",
        26: "ME",
        29: str(access_token),
        30: 1,
        41: "Verizon",
        42: "WIFI",
        57: F57,
        60: 51606,
        61: 48000,
        62: 2519,
        63: 726,
        64: 24030,
        65: 28234,
        66: 50282,
        67: 51606,
        73: 2,
        74: F74,
        76: 1,
        77: F77,
        78: 3,
        79: 2,
        81: "64",
        83: GAME_VER_CODE,
        85: 3,
        86: "OpenGLES2",
        87: 4095,
        88: 4,
        92: 7210,
        93: "android",
        94: F94,
        95: 21111207,
        96: '{"cur_rate":null,"support_etc2":false}',
        97: 1,
        99: "4",
        100: "4",
        102: F102,
        104: 43321,
        105: 1,
        106: F106,
        107: F107,
        108: F108,
    }
    return AES.new(xK, AES.MODE_CBC, xV).encrypt(pad(pb(fields), 16))


def encrypt_api(pt):
    return AES.new(xK, AES.MODE_CBC, xV).encrypt(pad(bytes.fromhex(pt), AES.block_size)).hex()


def Encrypt_ID(x):
    x = int(x)
    dec = ['80', '81', '82', '83', '84', '85', '86', '87', '88', '89', '8a', '8b', '8c', '8d', '8e', '8f', '90', '91', '92', '93', '94', '95', '96', '97', '98', '99', '9a', '9b', '9c', '9d', '9e', '9f', 'a0', 'a1', 'a2', 'a3', 'a4', 'a5', 'a6', 'a7', 'a8', 'a9', 'aa', 'ab', 'ac', 'ad', 'ae', 'af', 'b0', 'b1', 'b2', 'b3', 'b4', 'b5', 'b6', 'b7', 'b8', 'b9', 'ba', 'bb', 'bc', 'bd', 'be', 'bf', 'c0', 'c1', 'c2', 'c3', 'c4', 'c5', 'c6', 'c7', 'c8', 'c9', 'ca', 'cb', 'cc', 'cd', 'ce', 'cf', 'd0', 'd1', 'd2', 'd3', 'd4', 'd5', 'd6', 'd7', 'd8', 'd9', 'da', 'db', 'dc', 'dd', 'de', 'df', 'e0', 'e1', 'e2', 'e3', 'e4', 'e5', 'e6', 'e7', 'e8', 'e9', 'ea', 'eb', 'ec', 'ed', 'ee', 'ef', 'f0', 'f1', 'f2', 'f3', 'f4', 'f5', 'f6', 'f7', 'f8', 'f9', 'fa', 'fb', 'fc', 'fd', 'fe', 'ff']
    xxx = ['1', '01', '02', '03', '04', '05', '06', '07', '08', '09', '0a', '0b', '0c', '0d', '0e', '0f', '10', '11', '12', '13', '14', '15', '16', '17', '18', '19', '1a', '1b', '1c', '1d', '1e', '1f', '20', '21', '22', '23', '24', '25', '26', '27', '28', '29', '2a', '2b', '2c', '2d', '2e', '2f', '30', '31', '32', '33', '34', '35', '36', '37', '38', '39', '3a', '3b', '3c', '3d', '3e', '3f', '40', '41', '42', '43', '44', '45', '46', '47', '48', '49', '4a', '4b', '4c', '4d', '4e', '4f', '50', '51', '52', '53', '54', '55', '56', '57', '58', '59', '5a', '5b', '5c', '5d', '5e', '5f', '60', '61', '62', '63', '64', '65', '66', '67', '68', '69', '6a', '6b', '6c', '6d', '6e', '6f', '70', '71', '72', '73', '74', '75', '76', '77', '78', '79', '7a', '7b', '7c', '7d', '7e', '7f']
    x = x / 128
    if x > 128:
        x = x / 128
        if x > 128:
            x = x / 128
            if x > 128:
                x = x / 128
                strx = int(x)
                y = (x - int(strx)) * 128
                stry = str(int(y))
                z = (y - int(stry)) * 128
                strz = str(int(z))
                n = (z - int(strz)) * 128
                strn = str(int(n))
                m = (n - int(strn)) * 128
                return dec[int(m)] + dec[int(n)] + dec[int(z)] + dec[int(y)] + xxx[int(x)]
            else:
                strx = int(x)
                y = (x - int(strx)) * 128
                stry = str(int(y))
                z = (y - int(stry)) * 128
                strz = str(int(z))
                n = (z - int(strz)) * 128
                strn = str(int(n))
                return dec[int(n)] + dec[int(z)] + dec[int(y)] + xxx[int(x)]
        else:
            strx = int(x)
            y = (x - int(strx)) * 128
            stry = str(int(y))
            z = (y - int(stry)) * 128
            strz = str(int(z))
            return dec[int(z)] + dec[int(y)] + xxx[int(x)]
    else:
        strx = int(x)
        y = (x - int(strx)) * 128
        stry = str(int(y))
        return dec[int(y)] + xxx[int(x)]


async def oauth(session, uid, password):
    try:
        async with session.post(
            OAUTH_URL,
            headers={
                "User-Agent": "GarenaMSDK/4.0.44(SM-E135F ;Android 14;en;GB;app 1.135.3 2019121489;)",
                "Content-Type": "application/json; charset=utf-8",
            },
            json={
                "client_id": 100067,
                "client_secret": CLIENT_SECRET,
                "client_type": 2,
                "device_id": f"02-{uuid.uuid4()}",
                "password": password,
                "response_type": "token",
                "uid": int(uid),
            },
            ssl=make_ssl(),
            timeout=aiohttp.ClientTimeout(total=8),
        ) as r:
            if r.status not in (200, 201):
                return None
            j = await r.json()
            if j.get("code") != 0:
                return None
            return j.get("data", j)
    except Exception:
        return None


async def major_login(session, payload):
    try:
        async with session.post(
            f"https://{LOGIN_HOST}/MajorLogin",
            data=payload,
            headers={
                "User-Agent": UNITY_USER_AGENT,
                "Accept": "*/*",
                "Accept-Encoding": "deflate, gzip",
                "X-GA-SV": str(int(time.time())),
                "Authorization": "Bearer ",
                "X-GA": "v1 1",
                "ReleaseVersion": RELEASE_VER,
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Unity-Version": UNITY_VERSION,
            },
            ssl=make_ssl(),
            timeout=aiohttp.ClientTimeout(total=8),
        ) as r:
            raw = await r.read()
            return raw if r.status == 200 else None
    except Exception:
        return None


async def send_friend_request(session, target_id, token):
    try:
        async with session.post(
            f"https://{CLIENT_HOST}/RequestAddingFriend",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-GA": "v1 1",
                "ReleaseVersion": RELEASE_VER,
                "Host": CLIENT_HOST,
                "Accept-Encoding": "gzip, deflate",
                "User-Agent": UNITY_USER_AGENT,
                "Connection": "keep-alive",
                "Authorization": f"Bearer {token}",
                "X-Unity-Version": UNITY_VERSION,
                "Accept": "*/*",
            },
            data=bytes.fromhex(encrypt_api("08c8b5cfea1810" + Encrypt_ID(target_id) + "18012008")),
            ssl=make_ssl(),
            timeout=aiohttp.ClientTimeout(total=8),
        ) as r:
            txt = await r.text()
            return r.status == 200, r.status, txt[:300]
    except Exception as e:
        return False, 0, str(e)
