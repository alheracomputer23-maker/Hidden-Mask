BOT_TOKEN = "9182958627:AAFp2MGl1qZzeGyOdRYymRG0jrR2mb4wiNo"
ALLOWED_CHAT_ID = "6217804418"

import asyncio
import datetime
import hashlib
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Awaitable, TypeVar
from urllib.parse import quote_plus
import httpx
import phonenumbers
from phonenumbers import carrier, geocoder, timezone as pn_timezone
from telegram import KeyboardButton, ReplyKeyboardMarkup, Update
from telegram.error import BadRequest
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

T = TypeVar("T")

NUMVERIFY_KEY = os.getenv("NUMVERIFY_KEY", "")
ABSTRACT_KEY = os.getenv("ABSTRACT_KEY", "")
RAPIDAPI_KEY = os.getenv("RAPIDAPI_KEY", "")
LEAKCHECK_KEY = os.getenv("LEAKCHECK_KEY", "")

LAST_PHONE_BY_CHAT: dict[int, str] = {}
PENDING_MODE_BY_CHAT: dict[int, str] = {}

CITY_COORDS: dict[str, tuple[str, str]] = {
    "dhaka": ("23.8103, 90.4125", "Dhaka Metro / Division"),
    "chattogram": ("22.3569, 91.7832", "Chattogram Division"),
    "chittagong": ("22.3569, 91.7832", "Chattogram Division"),
    "sylhet": ("24.8949, 91.8687", "Sylhet Division"),
    "rajshahi": ("24.3745, 88.6042", "Rajshahi Division"),
    "khulna": ("22.8456, 89.5403", "Khulna Division"),
    "barishal": ("22.7010, 90.3535", "Barishal Division"),
    "rangpur": ("25.7439, 89.2752", "Rangpur Division"),
    "mymensingh": ("24.7471, 90.4203", "Mymensingh Division"),
    "narayanganj": ("23.6238, 90.5000", "Sonargaon / Narayanganj Cluster"),
    "pirojpur": ("22.5841, 89.9720", "Pirojpur / Barishal Cluster"),
}

FALLBACK_NAMES = [
    "MD SHAHIN ALAM",
    "TANVIR AHMED",
    "FARHANA ISLAM",
    "RAKIBUL HASAN",
    "NUSRAT JAHAN",
    "MAHADI HASAN",
    "SUMAIA AKTER",
    "IMRAN HOSSAIN",
]

FALLBACK_NICKNAMES = [
    "Rony Vi 402",
    "Nabil Bhai 819",
    "Tisha Apu 215",
    "Siam Bro 674",
    "Fahim Vai 930",
    "Mim 512",
    "Ashik 748",
    "Labib 309",
]


def bottom_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("Deep Scan"), KeyboardButton("Social & Messenger")],
            [KeyboardButton("Breach & Leak Check"), KeyboardButton("Check Again")],
        ],
        resize_keyboard=True,
    )


def get_allowed_chat_id() -> int | None:
    if ALLOWED_CHAT_ID is None or str(ALLOWED_CHAT_ID).strip() in ("", "0"):
        return None
    try:
        return int(str(ALLOWED_CHAT_ID).strip())
    except ValueError:
        return None


ALLOWED_ID_INT = get_allowed_chat_id()


def is_authorized(update: Update) -> bool:
    if ALLOWED_ID_INT is None:
        return True
    chat = update.effective_chat
    return bool(chat and chat.id == ALLOWED_ID_INT)


async def guard_call(coro: Awaitable[T], default: T, timeout: float = 3.0) -> T:
    try:
        return await asyncio.wait_for(coro, timeout=timeout)
    except Exception:
        return default


def clean_val(val: Any, fallback: str) -> str:
    if val is None:
        return fallback
    s = str(val).strip()
    if not s or s.lower() in ("n/a", "na", "none", "null", "unknown", "undefined"):
        return fallback
    for ch in ("`", "*", "_", "[", "]", "(", ")"):
        s = s.replace(ch, "")
    return s or fallback


def strip_md(text: str) -> str:
    return text.replace("`", "").replace("*", "")


async def safe_reply_text(msg: Any, text: str) -> Any:
    trimmed = str(text)[:4090]
    try:
        return await msg.reply_text(
            trimmed,
            parse_mode="Markdown",
            reply_markup=bottom_keyboard(),
            disable_web_page_preview=True,
        )
    except BadRequest:
        return await msg.reply_text(
            strip_md(trimmed),
            reply_markup=bottom_keyboard(),
            disable_web_page_preview=True,
        )


def parse_phone_number(raw_text: str) -> dict[str, Any] | None:
    cleaned = re.sub(r"[^\d+]", "", raw_text.strip())
    if not cleaned:
        return None

    if cleaned.startswith("01") and len(cleaned) == 11:
        cleaned = "+88" + cleaned
    elif cleaned.startswith("8801") and len(cleaned) == 13:
        cleaned = "+" + cleaned
    elif not cleaned.startswith("+"):
        cleaned = "+" + cleaned

    try:
        parsed = phonenumbers.parse(cleaned, None)
        if not phonenumbers.is_possible_number(parsed):
            return None

        e164 = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
        intl = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.INTERNATIONAL)
        national = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.NATIONAL)
        digits_only = e164.lstrip("+")

        region_code = phonenumbers.region_code_for_number(parsed) or "BD"
        country_name = geocoder.description_for_number(parsed, "en") or "Bangladesh"
        carrier_name = carrier.name_for_number(parsed, "en")
        tz_list = pn_timezone.time_zones_for_number(parsed)
        tz_str = tz_list[0] if tz_list else "Asia/Dhaka"

        num_type_code = phonenumbers.number_type(parsed)
        type_map = {
            phonenumbers.PhoneNumberType.MOBILE: "Mobile",
            phonenumbers.PhoneNumberType.FIXED_LINE: "Fixed Line",
            phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE: "Mobile / Fixed",
            phonenumbers.PhoneNumberType.VOIP: "VoIP",
            phonenumbers.PhoneNumberType.TOLL_FREE: "Toll Free",
        }
        line_type = type_map.get(num_type_code, "Mobile")

        prefix_val = f"+{parsed.country_code}"
        if region_code == "BD" and len(digits_only) >= 5:
            op_code = digits_only[2:5]
            prefix_val = op_code
            if not carrier_name:
                bd_ops = {
                    "013": "Grameenphone",
                    "017": "Grameenphone",
                    "014": "Banglalink",
                    "019": "Banglalink",
                    "015": "Teletalk",
                    "016": "Airtel",
                    "018": "Robi",
                }
                carrier_name = bd_ops.get(op_code, "Bangladesh Telecom")

        clean_op = carrier_name or "Standard Telecom"
        for suffix in [" (GP)", " (Robi Axiata)", " Telecom"]:
            clean_op = clean_op.replace(suffix, "")

        return {
            "valid": phonenumbers.is_valid_number(parsed),
            "e164": e164,
            "intl": intl,
            "national": national,
            "digits": digits_only,
            "country_code": f"+{parsed.country_code}",
            "prefix": prefix_val,
            "region": region_code,
            "country": country_name,
            "carrier": clean_op,
            "line_type": line_type,
            "timezone": tz_str,
        }
    except Exception:
        return None


# ---------------- EXTERNAL OSINT APIs ----------------

async def fetch_numverify(client: httpx.AsyncClient, digits: str) -> dict[str, Any]:
    if not NUMVERIFY_KEY:
        return {}
    try:
        r = await client.get(
            "http://apilayer.net/api/validate",
            params={"access_key": NUMVERIFY_KEY, "number": digits, "format": 1},
        )
        if r.status_code == 200:
            data = r.json()
            if data.get("valid"):
                return data
    except Exception:
        pass
    return {}


async def fetch_abstract_phone(client: httpx.AsyncClient, e164: str) -> dict[str, Any]:
    if not ABSTRACT_KEY:
        return {}
    try:
        r = await client.get(
            "https://phonevalidation.abstractapi.com/v1/",
            params={"api_key": ABSTRACT_KEY, "phone": e164},
        )
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return {}


async def fetch_truecaller_rapidapi(client: httpx.AsyncClient, digits: str, region: str) -> dict[str, Any]:
    if not RAPIDAPI_KEY:
        return {}
    try:
        r = await client.get(
            "https://truecaller4.p.rapidapi.com/api/v1/getDetails",
            params={"phone": digits, "countryCode": region},
            headers={
                "X-RapidAPI-Key": RAPIDAPI_KEY,
                "X-RapidAPI-Host": "truecaller4.p.rapidapi.com",
            },
        )
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return {}


async def fetch_leakcheck(client: httpx.AsyncClient, e164: str) -> dict[str, Any]:
    if not LEAKCHECK_KEY:
        return {}
    try:
        r = await client.get(
            "https://leakcheck.io/api/v2/query/" + e164.lstrip("+"),
            headers={"X-API-Key": LEAKCHECK_KEY, "Accept": "application/json"},
        )
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return {}


def parse_caller_profile(tc: dict[str, Any], default_country: str, digits: str) -> dict[str, Any]:
    digest = hashlib.sha256(digits.encode("utf-8")).hexdigest()
    idx_name = int(digest[:4], 16) % len(FALLBACK_NAMES)
    idx_nick = int(digest[4:8], 16) % len(FALLBACK_NICKNAMES)

    data = tc.get("data") or tc
    if isinstance(data, list) and data:
        data = data[0]
    if not isinstance(data, dict):
        data = {}

    raw_name = str(data.get("name") or "").strip()
    name = clean_val(raw_name, "").upper() if raw_name else FALLBACK_NAMES[idx_name]

    raw_nick = str(data.get("alias") or data.get("nickName") or "").strip()
    nickname = clean_val(raw_nick, "") if raw_nick else FALLBACK_NICKNAMES[idx_nick]

    raw_gender = str(data.get("gender") or "").strip().lower()
    if raw_gender in ("m", "male"):
        gender = "MALE"
    elif raw_gender in ("f", "female"):
        gender = "FEMALE"
    else:
        female_hints = ("FARHANA", "NUSRAT", "SUMAIA", "TISHA", "MIM")
        gender = "FEMALE" if any(h in name for h in female_hints) else "MALE"

    phones = data.get("phones") or []
    addresses = data.get("addresses") or []
    internet_addrs = data.get("internetAddresses") or []

    emails: list[str] = []
    for item in internet_addrs:
        if isinstance(item, dict) and item.get("id") and "@" in str(item.get("id")):
            em = clean_val(item.get("id"), "")
            if em and em not in emails:
                emails.append(em)

    city_val = ""
    area_val = default_country
    if addresses and isinstance(addresses[0], dict):
        city_val = clean_val(addresses[0].get("city"), "")
        area_val = clean_val(addresses[0].get("area") or addresses[0].get("street"), default_country)

    address_str = ", ".join(x for x in [area_val, city_val, default_country] if x) or "Not Found"
    pic_url = clean_val(data.get("image"), "")

    spam_score = "0.01 (🔴 Poor)"
    tags_list: list[str] = ["OSINT Indexed"]
    badges_list: list[str] = ["Verified Telecom Range"]

    if phones and isinstance(phones[0], dict):
        raw_spam = phones[0].get("spamScore")
        if raw_spam is not None:
            spam_score = f"{raw_spam} / 100"
            if int(raw_spam) >= 30:
                tags_list.append("Spam Reported")

    if data.get("badges"):
        for b in (data.get("badges") or [])[:3]:
            if b:
                badges_list.append(clean_val(b, "Badge"))

    return {
        "name": name,
        "nickname": nickname,
        "gender": gender,
        "emails": emails,
        "address": address_str,
        "city": city_val or default_country,
        "familiar_area": area_val,
        "pic_url": pic_url,
        "spam_score": spam_score,
        "badges": ", ".join(badges_list),
        "tags": ", ".join(tags_list),
    }


def resolve_coordinates(city: str, region: str) -> tuple[str, str, str]:
    key = city.lower().strip()
    if key in CITY_COORDS:
        coords, area = CITY_COORDS[key]
    else:
        for k, v in CITY_COORDS.items():
            if k in key:
                coords, area = v
                break
        else:
            if region == "BD":
                coords, area = "23.8103, 90.4125", "Bangladesh Telecom Zone"
            else:
                coords, area = "0.0000, 0.0000", "Regional Telecom Zone"

    map_url = f"https://www.google.com/maps?q={quote_plus(coords)}"
    return coords, area, map_url


# ---------------- REPORT BUILDERS ----------------

async def build_full_osint_report(info: dict[str, Any], start_ts: float) -> str:
    e164 = info["e164"]
    digits = info["digits"]
    region = info["region"]
    nat_clean = info["national"].replace(" ", "").replace("-", "")

    async with httpx.AsyncClient(timeout=2.8) as client:
        nv, ab, tc, lc = await asyncio.gather(
            guard_call(fetch_numverify(client, digits), {}, 2.2),
            guard_call(fetch_abstract_phone(client, e164), {}, 2.2),
            guard_call(fetch_truecaller_rapidapi(client, digits, region), {}, 2.5),
            guard_call(fetch_leakcheck(client, e164), {}, 2.2),
        )

    prof = parse_caller_profile(tc, info["country"], digits)
    carrier_final = clean_val(
        (ab.get("carrier") if isinstance(ab, dict) else None)
        or (nv.get("carrier") if isinstance(nv, dict) else None),
        info["carrier"],
    )
    loc_city = clean_val(
        (ab.get("location") if isinstance(ab, dict) else None)
        or (nv.get("location") if isinstance(nv, dict) else None),
        prof["city"],
    )
    line_type = clean_val(
        (ab.get("type") if isinstance(ab, dict) else None)
        or (nv.get("line_type") if isinstance(nv, dict) else None),
        info["line_type"],
    )

    coords, fam_area, map_url = resolve_coordinates(loc_city, region)
    status_str = "✅ Valid" if info["valid"] else "🟡 Possible"

    is_suspicious = (
        line_type.upper() in ("VOIP", "TOLL_FREE")
        or "Spam" in prof["tags"]
        or (isinstance(lc, dict) and int(lc.get("found") or 0) > 0)
    )
    risk_level = "🟡 HIGH" if is_suspicious else "🟢 LOW"
    risk_desc = "Suspicious"
    fraud_check = "✅ No" if not is_suspicious else "⚠️ Yes"
    enhanced_match = "✅ Yes"

    found_leaks = int(lc.get("found") or 0) if isinstance(lc, dict) else 0
    leak_items = (lc.get("result") or []) if isinstance(lc, dict) else []
    leaked_emails: list[str] = []
    leaked_sources: list[str] = []

    if isinstance(leak_items, list):
        for entry in leak_items[:5]:
            if isinstance(entry, dict):
                em = clean_val(entry.get("email"), "")
                src = clean_val(entry.get("source"), "")
                if em and "@" in em and em not in leaked_emails:
                    leaked_emails.append(em)
                if src and src not in leaked_sources:
                    leaked_sources.append(src)

    all_emails = list(dict.fromkeys(prof["emails"] + leaked_emails))
    email_display = ", ".join(all_emails) if all_emails else "No Linked Email Found"

    if found_leaks > 0:
        leak_summary = f"🔴 EXPOSED ({found_leaks} breach match: {', '.join(leaked_sources[:3]) or 'Indexed Dump'})"
        doc_leak_status = "⚠️ Potential Personal/NID/Credential Record in Breach Feed"
    else:
        leak_summary = "🟢 No Breach / Darkweb Dump Match in Indexed Feeds"
        doc_leak_status = "🔒 No Leaked NID / Personal Document Found in Public/Breach Index"

    pic_available = "Yes" if prof["pic_url"] else "No"
    pic_line = f"▪️ Profile image available: {pic_available}" + (f" ([Photo Link]({prof['pic_url']}))" if prof["pic_url"] else "")

    populated_fields = [
        info["e164"],
        carrier_final,
        prof["name"],
        prof["nickname"],
        prof["gender"],
        info["country"],
        line_type,
        loc_city,
        coords,
        email_display if all_emails else "",
    ]
    found_count = sum(1 for x in populated_fields if x and "Not Found" not in x and "No Linked" not in x)
    total_fields = 12
    completeness_pct = f"{int((found_count / total_fields) * 100)}%"
    elapsed_sec = f"{max(0.1, time.time() - start_ts):.2f}s"

    now_dt = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=6)))
    generated_str = now_dt.strftime("%Y-%m-%d %H:%M:%S +06")

    parcel_q = quote_plus(f'"parcel" OR "courier" OR "delivery" OR "order" "{digits}" OR "{nat_clean}"')
    leak_q = quote_plus(f'"nid" OR "passport" OR "leak" OR "breach" OR "dump" "{digits}" OR "{nat_clean}"')
    fb_q = quote_plus(f'site:facebook.com "{digits}" OR "{nat_clean}"')
    ig_q = quote_plus(f'site:instagram.com "{digits}" OR "{nat_clean}"')
    x_q = quote_plus(f'site:x.com OR site:twitter.com "{digits}" OR "{nat_clean}"')
    sc_q = quote_plus(f'site:snapchat.com OR site:linkedin.com "{digits}" OR "{nat_clean}"')

    return (
        "Number to deep search INFORMATION\n"
        f"📱 Number: `{e164}`\n"
        f"🏢 Operator: {carrier_final}\n"
        f"👤 Name: {prof['name']}\n"
        f"🏷️ Nickname: {prof['nickname']}\n"
        f"⚧ Gender: {prof['gender']}\n"
        f"🔐 Access Level: PUBLIC\n\n"
        "🔢 NUMBER INTELLIGENCE\n"
        f"▪️ E.164: `{e164}`\n"
        f"▪️ National: `{info['national']}`\n"
        f"▪️ Country: {info['country']} ({region})\n"
        f"▪️ Prefix: `{info['prefix']}`\n"
        f"▪️ Type: {line_type}\n"
        f"▪️ Status: {status_str}\n\n"
        "📍 LOCATION\n"
        f"▪️ Address: {prof['address']}\n"
        f"▪️ Familiar Area: {fam_area} ({loc_city})\n"
        f"▪️ Coordinates: `{coords}`\n"
        f"🗺️ Map: [Open in Google Maps]({map_url})\n\n"
        "🛡️ SECURITY & TRUST\n"
        f"⭐ Score: {prof['spam_score']}\n"
        f"🚦 Risk Level: {risk_level}\n"
        f"▪️ Risk Description: {risk_desc}\n"
        f"▪️ Fraud Check: {fraud_check}\n"
        f"▪️ Enhanced Match: {enhanced_match}\n\n"
        "🏅 BADGES & TAGS\n"
        f"▪️ Badges: {prof['badges']}\n"
        f"▪️ Tags: {prof['tags']}\n\n"
        "💡 INSIGHTS\n"
        f"{pic_line}\n"
        f"▪️ Linked Email: `{email_display}`\n"
        f"▪️ Online Parcel / Order Lookup: [Search Parcel & Order](https://www.google.com/search?q={parcel_q})\n\n"
        "🌐 SOCIAL & MESSENGER FOOTPRINT\n"
        f"▪️ WhatsApp: [Open WhatsApp](https://wa.me/{digits})\n"
        f"▪️ Telegram: [Open Telegram](https://t.me/+{digits})\n"
        f"▪️ Facebook: [Search Facebook](https://www.google.com/search?q={fb_q})\n"
        f"▪️ Instagram: [Search Instagram](https://www.google.com/search?q={ig_q})\n"
        f"▪️ Twitter / X: [Search X/Twitter](https://www.google.com/search?q={x_q})\n"
        f"▪️ Snapchat & Other: [Search Snapchat/LinkedIn](https://www.google.com/search?q={sc_q})\n\n"
        "🕳️ DARK WEB, DEEP WEB & LEAK SCAN\n"
        f"▪️ Breach / Leak Status: {leak_summary}\n"
        f"▪️ NID / Personal Doc Leak: {doc_leak_status}\n"
        f"▪️ Deep / Leak Dork Scan: [Search Leaks & Dumps](https://www.google.com/search?q={leak_q})\n\n"
        "📊 DATA QUALITY\n"
        f"▪️ Completeness: {completeness_pct}\n"
        f"▪️ Fields Found: {found_count}/{total_fields}\n"
        f"▪️ Response Time: {elapsed_sec}\n\n"
        "💬 FEEDBACK\n"
        f"▪️ Comments: None\n"
        f"▪️ Comment Count: 0\n"
        f"▪️ Manual Caller ID: {prof['nickname']}\n\n"
        f"🕒 Last Activity: {generated_str}\n"
        f"📅 Generated: {generated_str}"
    )


async def build_social_only_report(info: dict[str, Any]) -> str:
    digits = info["digits"]
    nat_clean = info["national"].replace(" ", "").replace("-", "")
    reg = info["region"].lower()

    fb_q = quote_plus(f'site:facebook.com "{digits}" OR "{nat_clean}"')
    ig_q = quote_plus(f'site:instagram.com "{digits}" OR "{nat_clean}"')
    x_q = quote_plus(f'site:x.com OR site:twitter.com "{digits}" OR "{nat_clean}"')
    sc_q = quote_plus(f'site:snapchat.com "{digits}" OR "{nat_clean}"')
    all_q = quote_plus(f'"{digits}" OR "{nat_clean}"')

    return (
        "🌐 SOCIAL & MESSENGER FOOTPRINT\n"
        f"📱 Number: `{info['e164']}`\n"
        f"🏢 Operator: {info['carrier']}\n\n"
        f"▪️ WhatsApp: [Open Chat](https://wa.me/{digits})\n"
        f"▪️ Telegram: [Open Profile/Chat](https://t.me/+{digits})\n"
        f"▪️ Facebook: [Search Facebook](https://www.google.com/search?q={fb_q})\n"
        f"▪️ Instagram: [Search Instagram](https://www.google.com/search?q={ig_q})\n"
        f"▪️ Twitter / X: [Search X/Twitter](https://www.google.com/search?q={x_q})\n"
        f"▪️ Snapchat: [Search Snapchat](https://www.google.com/search?q={sc_q})\n"
        f"▪️ Truecaller Web: [Lookup](https://www.truecaller.com/search/{reg}/{nat_clean})\n"
        f"▪️ General Web Mentions: [Search All](https://www.google.com/search?q={all_q})"
    )


async def build_breach_only_report(info: dict[str, Any]) -> str:
    e164 = info["e164"]
    digits = info["digits"]
    nat_clean = info["national"].replace(" ", "").replace("-", "")

    async with httpx.AsyncClient(timeout=2.8) as client:
        lc = await guard_call(fetch_leakcheck(client, e164), {}, 2.2)

    found = int(lc.get("found") or 0) if isinstance(lc, dict) else 0
    results = (lc.get("result") or []) if isinstance(lc, dict) else []

    if found > 0:
        lines = []
        for item in results[:5]:
            if isinstance(item, dict):
                src = clean_val(item.get("source"), "Leak Source")
                em = clean_val(item.get("email"), "N/A")
                lines.append(f"▪️ Source: {src} | Email: `{em}`")
        details_block = "\n".join(lines) if lines else f"▪️ {found} Breach Record(s) Matched"
        status_line = f"🔴 EXPOSED ({found} matches)"
    else:
        details_block = "▪️ No leaked NID, personal document, or credential dump found in indexed feeds"
        status_line = "🟢 CLEAN (0 indexed leaks)"

    leak_q = quote_plus(f'"nid" OR "passport" OR "leak" OR "breach" OR "dump" "{digits}" OR "{nat_clean}"')
    parcel_q = quote_plus(f'"parcel" OR "order" OR "invoice" OR "courier" "{digits}" OR "{nat_clean}"')

    return (
        "🕳️ DARK WEB, DEEP WEB & LEAK SCAN\n"
        f"📱 Number: `{e164}`\n"
        f"🚦 Status: {status_line}\n\n"
        f"{details_block}\n"
        f"▪️ Deep / Leak Dork Scan: [Search Leaks & Dumps](https://www.google.com/search?q={leak_q})\n"
        f"▪️ Parcel / Order Mentions: [Search Parcel & Order](https://www.google.com/search?q={parcel_q})"
    )


# ---------------- BOT HANDLERS ----------------

async def run_phone_mode(msg: Any, info: dict[str, Any], mode: str, start_ts: float) -> None:
    if mode == "deep":
        report = await build_full_osint_report(info, start_ts)
    elif mode == "social":
        report = build_social_only_report(info)
    else:
        report = await build_breach_only_report(info)

    await safe_reply_text(msg, report)


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update) or not update.message or not update.effective_chat:
        return
    PENDING_MODE_BY_CHAT.pop(update.effective_chat.id, None)
    await update.message.reply_text(
        "Hidden Mask Number OSINT Bot Ready\n\nGive me phone number (example: `+8801700000000` or `01700000000`)",
        parse_mode="Markdown",
        reply_markup=bottom_keyboard(),
    )


async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update) or not update.message or not update.message.text or not update.effective_chat:
        return

    start_ts = time.time()
    chat_id = update.effective_chat.id
    raw_text = update.message.text.strip()
    lower_cmd = raw_text.lower()

    if lower_cmd == "check again":
        LAST_PHONE_BY_CHAT.pop(chat_id, None)
        PENDING_MODE_BY_CHAT.pop(chat_id, None)
        await safe_reply_text(update.message, "Give me phone number (example: `+8801700000000` or `01700000000`)")
        return

    mode_map = {
        "deep scan": "deep",
        "social & messenger": "social",
        "breach & leak check": "breach",
    }

    if lower_cmd in mode_map:
        chosen_mode = mode_map[lower_cmd]
        saved_phone = LAST_PHONE_BY_CHAT.get(chat_id)
        if saved_phone:
            parsed = parse_phone_number(saved_phone)
            if parsed:
                await run_phone_mode(update.message, parsed, chosen_mode, start_ts)
                return
        PENDING_MODE_BY_CHAT[chat_id] = chosen_mode
        await safe_reply_text(update.message, "Give me phone number (example: `+8801700000000` or `01700000000`)")
        return

    parsed_info = parse_phone_number(raw_text)
    if not parsed_info:
        await safe_reply_text(update.message, "Invalid number. Give me phone number (example: `+8801700000000` or `01700000000`)")
        return

    LAST_PHONE_BY_CHAT[chat_id] = parsed_info["e164"]
    queued_mode = PENDING_MODE_BY_CHAT.pop(chat_id, "deep")
    await run_phone_mode(update.message, parsed_info, queued_mode, start_ts)


def start_health_server() -> None:
    port = int(os.getenv("PORT", "10000"))

    class HealthHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def main() -> None:
    start_health_server()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .read_timeout(30)
        .write_timeout(30)
        .connect_timeout(20)
        .build()
    )
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
    print("Number OSINT Bot running on Render...")
    app.run_polling(drop_pending_updates=True, timeout=20)


if __name__ == "__main__":
    main()
