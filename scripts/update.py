#!/usr/bin/env python3
"""
ट्रेंड रडार — मुफ़्त ऑटो-अपडेटर (Claude API की ज़रूरत नहीं)

हर रन में:
  1. Google News RSS से 12 भारतीय भाषाओं में दोनों मोड (मेरे अकाउंट / द मूकनायक) की ताज़ा ख़बरें।
  2. (वैकल्पिक, मुफ़्त) YOUTUBE_API_KEY हो तो हर 2 घंटे में तेज़ चलते YouTube वीडियो।
  3. एक जैसी ख़बरों को नियमों से एक विषय में जोड़ना (शब्द-मिलान), फिर स्कोर:
       कितने स्रोत + कितनी भाषाएँ + YouTube रफ़्तार + भावनात्मक शब्द + ताज़गी।
  4. चुने गए विषयों के शीर्षक का मुफ़्त हिंदी अनुवाद (MyMemory API, कैश के साथ)।
  5. हिंदी टेम्पलेट से हुक, तथ्य, सवाल, हैशटैग, थंबनेल टेक्स्ट।
  6. data.json में मिलाना — Claude ऐप में बनाए गए (क्यूरेटेड) विषय सुरक्षित रहते हैं।

कोई ज़रूरी key नहीं। वैकल्पिक GitHub Secrets: YOUTUBE_API_KEY, MYMEMORY_EMAIL (अनुवाद-सीमा 5,000 से 50,000 अक्षर/दिन)।
"""
import datetime as dt
import hashlib
import html
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote

import feedparser
import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data.json"
NOW = dt.datetime.now(dt.timezone.utc)

LOOKBACK_H = int(os.getenv("TR_LOOKBACK_HOURS", "24"))
KEEP_AUTO_H = int(os.getenv("TR_KEEP_AUTO_HOURS", "48"))     # स्वचालित विषय कितने घंटे रहें
KEEP_DAYS = int(os.getenv("TR_KEEP_DAYS", "7"))              # क्यूरेटेड विषय कितने दिन रहें
AUTO_PER_MODE = int(os.getenv("TR_AUTO_PER_MODE", "18"))     # हर रन में कितने स्वचालित विषय
MAX_ITEMS = int(os.getenv("TR_MAX_ITEMS", "40"))
MAX_TRANSLATE = int(os.getenv("TR_MAX_TRANSLATE", "40"))     # हर रन में अधिकतम नए अनुवाद
YT_EVERY_H = int(os.getenv("TR_YT_EVERY_HOURS", "2"))        # YouTube का मुफ़्त कोटा बचाने के लिए
TRANSLATE = os.getenv("TR_TRANSLATE", "on") != "off"
EMAIL = os.getenv("MYMEMORY_EMAIL", "").strip()

LANGS = ["hi", "en", "mr", "ta", "te", "kn", "ml", "bn", "pa", "ur", "gu", "or"]
LN = {"hi": "हिंदी", "en": "अंग्रेज़ी", "mr": "मराठी", "ta": "तमिल", "te": "तेलुगु", "kn": "कन्नड़",
      "ml": "मलयालम", "bn": "बांग्ला", "pa": "पंजाबी", "ur": "उर्दू", "gu": "गुजराती", "or": "ओड़िया"}
UA = {"User-Agent": "Mozilla/5.0 (compatible; TrendRadarBot/1.0)"}

# (भाषा, खोज-शब्द, श्रेणी) — अपनी ज़रूरत के हिसाब से जोड़ें/हटाएँ
QUERIES = {
    "p": [
        ("hi", "भारत ताज़ा खबर", "राष्ट्रीय"), ("hi", "संसद", "राजनीति"), ("hi", "RBI अर्थव्यवस्था", "अर्थव्यवस्था"),
        ("hi", "ISRO विज्ञान", "विज्ञान"), ("hi", "स्वास्थ्य अलर्ट", "स्वास्थ्य"), ("hi", "AI टेक्नोलॉजी", "टेक्नोलॉजी"),
        ("en", "India breaking news", "राष्ट्रीय"), ("en", "India economy", "अर्थव्यवस्था"),
        ("en", "ISRO science India", "विज्ञान"), ("en", "India health outbreak", "स्वास्थ्य"),
        ("en", "India AI technology", "टेक्नोलॉजी"), ("en", "Parliament India", "राजनीति"),
        ("en", "Supreme Court India", "न्यायपालिका"),
        ("mr", "महाराष्ट्र बातम्या", "राष्ट्रीय"), ("ta", "தமிழ்நாடு செய்திகள்", "राष्ट्रीय"),
        ("te", "తెలుగు వార్తలు", "राष्ट्रीय"), ("kn", "ಕರ್ನಾಟಕ ಸುದ್ದಿ", "राष्ट्रीय"),
        ("ml", "കേരളം വാർത്ത", "राष्ट्रीय"), ("bn", "পশ্চিমবঙ্গ খবর", "राष्ट्रीय"),
        ("pa", "ਪੰਜਾਬ ਖ਼ਬਰਾਂ", "राष्ट्रीय"), ("ur", "بھارت خبریں", "राष्ट्रीय"),
        ("gu", "ગુજરાત સમાચાર", "राष्ट्रीय"), ("or", "ଓଡ଼ିଶା ଖବର", "राष्ट्रीय"),
    ],
    "m": [
        ("hi", "दलित", "दलित"), ("hi", "आदिवासी", "आदिवासी"), ("hi", "आरक्षण", "आरक्षण"),
        ("hi", "जाति जनगणना", "जाति जनगणना"), ("hi", "अंबेडकर", "अंबेडकर"), ("hi", "ओबीसी", "OBC"),
        ("hi", "अल्पसंख्यक", "अल्पसंख्यक"), ("hi", "ट्रांसजेंडर", "ट्रांसजेंडर"), ("hi", "छुआछूत", "छुआछूत"),
        ("hi", "जातीय हिंसा", "जातीय हिंसा"), ("hi", "दलित महिला", "महिलाएँ"), ("hi", "संविधान", "संविधान"),
        ("en", "Dalit", "दलित"), ("en", "Adivasi tribal", "आदिवासी"), ("en", "reservation OBC SC ST", "आरक्षण"),
        ("en", "caste census", "जाति जनगणना"), ("en", "Ambedkar", "अंबेडकर"), ("en", "caste atrocity", "जातीय हिंसा"),
        ("en", "minorities India", "अल्पसंख्यक"), ("en", "transgender India", "ट्रांसजेंडर"),
        ("en", "manual scavenging", "छुआछूत"), ("en", "Periyar", "पेरियार"),
        ("mr", "दलित", "दलित"), ("mr", "आरक्षण", "आरक्षण"), ("mr", "आदिवासी", "आदिवासी"),
        ("ta", "தலித்", "दलित"), ("ta", "சாதி", "जातीय हिंसा"), ("ta", "இட ஒதுக்கீடு", "आरक्षण"), ("ta", "பெரியார்", "पेरियार"),
        ("te", "దళిత", "दलित"), ("te", "ఆదివాసీ", "आदिवासी"), ("te", "రిజర్వేషన్", "आरक्षण"),
        ("kn", "ದಲಿತ", "दलित"), ("kn", "ಮೀಸಲಾತಿ", "आरक्षण"),
        ("ml", "ദളിത്", "दलित"), ("ml", "ആദിവാസി", "आदिवासी"), ("ml", "സംവരണം", "आरक्षण"),
        ("bn", "দলিত", "दलित"), ("bn", "আদিবাসী", "आदिवासी"), ("bn", "সংরক্ষণ", "आरक्षण"),
        ("pa", "ਦਲਿਤ", "दलित"), ("pa", "ਰਾਖਵਾਂਕਰਨ", "आरक्षण"),
        ("ur", "دلت", "दलित"), ("ur", "مسلمان اقلیت", "अल्पसंख्यक"), ("ur", "ریزرویشن", "आरक्षण"),
        ("gu", "દલિત", "दलित"), ("gu", "અનામત", "आरक्षण"), ("gu", "આદિવાસી", "आदिवासी"),
        ("or", "ଦଳିତ", "दलित"), ("or", "ଆଦିବାସୀ", "आदिवासी"),
    ],
}
YT_QUERIES = {"p": [("hi", "न्यूज़", "राष्ट्रीय"), ("en", "India news", "राष्ट्रीय")],
              "m": [("hi", "दलित", "दलित"), ("hi", "आरक्षण", "आरक्षण")]}

TAGS = {
    "दलित": ["#Dalit", "#दलित", "#DalitLivesMatter"], "आदिवासी": ["#Adivasi", "#आदिवासी", "#Tribal"],
    "आरक्षण": ["#Reservation", "#आरक्षण", "#SocialJustice"], "जाति जनगणना": ["#CasteCensus", "#जातिजनगणना"],
    "अंबेडकर": ["#Ambedkar", "#JaiBhim", "#अंबेडकर"], "OBC": ["#OBC", "#OBCReservation"],
    "अल्पसंख्यक": ["#Minorities", "#HumanRights"], "ट्रांसजेंडर": ["#Transgender", "#TransRights"],
    "छुआछूत": ["#Untouchability", "#CasteDiscrimination"], "जातीय हिंसा": ["#CasteViolence", "#JusticeForDalits"],
    "महिलाएँ": ["#WomenSafety", "#JusticeForWomen"], "पेरियार": ["#Periyar", "#SocialJustice"],
    "संविधान": ["#Constitution", "#संविधान"], "राष्ट्रीय": ["#India", "#BreakingNews"],
    "राजनीति": ["#IndianPolitics", "#Politics"], "अर्थव्यवस्था": ["#Economy", "#Business"],
    "विज्ञान": ["#Science", "#ISRO"], "स्वास्थ्य": ["#Health", "#HealthAlert"], "टेक्नोलॉजी": ["#Tech", "#AI"],
    "न्यायपालिका": ["#SupremeCourt", "#Law"],
}
MODE_TAGS = {"p": ["#HindiNews", "#Explained"], "m": ["#TheMooknayak", "#HindiNews"]}
FMT = {
    "राजनीति": "ग्रीन-स्क्रीन पर ख़बर की हेडलाइन + दोनों पक्षों की प्रतिक्रिया",
    "अर्थव्यवस्था": "आँकड़ों/चार्ट के साथ 30 सेकंड का एक्सप्लेनर",
    "विज्ञान": "विज़ुअल एक्सप्लेनर (आधिकारिक तस्वीरें/वीडियो, स्रोत सहित)",
    "स्वास्थ्य": "डॉक्टर/सरकारी बुलेटिन के हवाले से 5 पॉइंट वाला एक्सप्लेनर",
    "जातीय हिंसा": "ग्राउंड-रिपोर्ट स्टाइल + क़ानूनी अधिकारों का ग्राफ़िक (पीड़ित की पहचान छिपाकर)",
    "आरक्षण": "मिथक बनाम सच / क़ानूनी प्रावधान वाला ग्राफ़िक",
    "अंबेडकर": "स्टोरीटेलिंग वॉइसओवर + पुरानी तस्वीरें",
}
ASK = {"p": "इस ख़बर पर आपकी क्या राय है? कमेंट में लिखिए", "m": "इस मुद्दे पर आपकी आवाज़ — कमेंट में लिखिए"}
STRONG = ["हत्या", "मौत", "मौतें", "हमला", "बलात्कार", "दुष्कर्म", "रेप", "फ़ैसला", "फैसला", "गिरफ्तार", "गिरफ़्तार",
          "विरोध", "प्रदर्शन", "ब्रेकिंग", "संकट", "हादसा", "आग", "पिटाई", "अत्याचार", "बेदख़ली", "ज़हरीली",
          "killed", "death", "dead", "attack", "rape", "verdict", "arrest", "protest", "crisis", "murder",
          "outrage", "lynch", "assault", "dies", "ban", "record", "historic"]
SENSITIVE = {"जातीय हिंसा", "महिलाएँ", "दलित", "छुआछूत"}
SPLIT = re.compile(r"[\s\-–—:|,.!?\"“”'‘’()\[\]/।॥؛،]+")


def iso(t):
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return NOW


def toks(s):
    return {w for w in SPLIT.split(s.lower()) if len(w) > 2}


def jacc(a, b):
    return len(a & b) / max(1, len(a | b))


# ---------- ख़बरें जुटाना ----------
def gnews(q, lang, cat):
    url = f"https://news.google.com/rss/search?q={quote(q + ' when:1d')}&hl={lang}&gl=IN&ceid=IN:{lang}"
    try:
        r = requests.get(url, headers=UA, timeout=20)
        r.raise_for_status()
    except Exception as e:
        print(f"  RSS विफल [{lang}] {q}: {e}", file=sys.stderr)
        return []
    out = []
    for e in feedparser.parse(r.content).entries[:15]:
        pp, link = e.get("published_parsed"), e.get("link", "")
        if not pp or not link.startswith("https://"):
            continue
        ts = dt.datetime(*pp[:6], tzinfo=dt.timezone.utc)
        if NOW - ts > dt.timedelta(hours=LOOKBACK_H) or ts > NOW + dt.timedelta(hours=1):
            continue
        try:
            src = e.source.title  # type: ignore[attr-defined]
        except Exception:
            src = ""
        title = html.unescape(e.get("title", "")).strip()
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        if title:
            out.append({"title": title[:220], "source": src or "समाचार", "url": link, "ts": iso(ts),
                        "lang": lang, "type": "news", "cat": cat})
    return out


def youtube(q, lang, cat):
    key = os.getenv("YOUTUBE_API_KEY")
    if not key or NOW.hour % YT_EVERY_H or NOW.minute >= 30:
        return []
    try:
        s = requests.get("https://www.googleapis.com/youtube/v3/search", timeout=20, params={
            "part": "snippet", "q": q, "type": "video", "regionCode": "IN", "relevanceLanguage": lang,
            "publishedAfter": iso(NOW - dt.timedelta(hours=LOOKBACK_H)), "order": "viewCount",
            "maxResults": 10, "key": key}).json()
        ids = [i["id"]["videoId"] for i in s.get("items", []) if i.get("id", {}).get("videoId")]
        if not ids:
            return []
        v = requests.get("https://www.googleapis.com/youtube/v3/videos", timeout=20, params={
            "part": "snippet,statistics", "id": ",".join(ids), "key": key}).json()
    except Exception as e:
        print(f"  YouTube विफल: {e}", file=sys.stderr)
        return []
    out = []
    for it in v.get("items", []):
        pub = parse_iso(it["snippet"]["publishedAt"])
        hrs = max(1.0, (NOW - pub).total_seconds() / 3600)
        views = int(it.get("statistics", {}).get("viewCount", 0))
        out.append({"title": html.unescape(it["snippet"]["title"])[:220],
                    "source": it["snippet"]["channelTitle"] + " (YouTube)",
                    "url": "https://www.youtube.com/watch?v=" + it["id"], "ts": iso(pub), "lang": lang,
                    "type": "yt", "cat": cat, "vph": round(views / hrs)})
    return out


def collect(mode):
    cands = []
    for lang, q, cat in QUERIES[mode]:
        cands += gnews(q, lang, cat)
    for lang, q, cat in YT_QUERIES[mode]:
        cands += youtube(q, lang, cat)
    seen, uniq = set(), []
    for c in sorted(cands, key=lambda c: c["ts"], reverse=True):
        k = re.sub(r"\W+", "", c["title"].lower())[:80]
        if k in seen or c["url"] in seen:
            continue
        seen.update({k, c["url"]})
        uniq.append(c)
    return uniq


# ---------- अनुवाद (मुफ़्त, कैश के साथ) ----------
class Translator:
    def __init__(self, cache):
        self.cache, self.budget, self.down = cache, MAX_TRANSLATE, False

    def __call__(self, text, src):
        if src == "hi":
            return text
        key = hashlib.md5((src + "|" + text).encode()).hexdigest()[:16]
        if key in self.cache:
            return self.cache[key]
        if not TRANSLATE or self.down or self.budget <= 0:
            return None
        params = {"q": text[:450], "langpair": f"{src}|hi"}
        if EMAIL:
            params["de"] = EMAIL
        try:
            j = requests.get("https://api.mymemory.translated.net/get", params=params, timeout=20).json()
            t = html.unescape(str((j.get("responseData") or {}).get("translatedText") or "")).strip()
            if j.get("responseStatus") != 200 or not t or "MYMEMORY WARNING" in t.upper() or "QUERY LENGTH" in t.upper():
                self.down = True  # दैनिक सीमा पूरी — इस रन में आगे कोशिश नहीं
                return None
        except Exception as e:
            print(f"  अनुवाद विफल: {e}", file=sys.stderr)
            return None
        self.budget -= 1
        self.cache[key] = t
        return t


# ---------- विषय बनाना ----------
def clusters_of(cands):
    cls = []
    for c in cands:  # नई से पुरानी
        tk = toks(c["title"])
        for cl in cls:
            if cl["lang"] == c["lang"] and jacc(tk, cl["tk"]) >= 0.45:
                cl["items"].append(c)
                break
        else:
            cls.append({"lang": c["lang"], "tk": tk, "items": [c]})
    return cls


def rank(cl):
    n = len({c["source"] for c in cl["items"]})
    vph = max([c.get("vph", 0) for c in cl["items"]] + [0])
    hrs = (NOW - parse_iso(max(c["ts"] for c in cl["items"]))).total_seconds() / 3600
    return 12 * n + (25 if vph > 5000 else 12 if vph > 1000 else 0) + max(0, 24 - hrs)


def pick(cls):
    """भाषा-विविधता के साथ चुनाव: हर क्षेत्रीय भाषा का सबसे मज़बूत विषय पहले, फिर बाक़ी स्कोर से।"""
    cls = sorted(cls, key=rank, reverse=True)
    chosen, used = [], set()
    for lang in LANGS[2:]:
        for cl in cls:
            if cl["lang"] == lang and id(cl) not in used:
                chosen.append(cl); used.add(id(cl))
                break
    for cl in cls:
        if len(chosen) >= AUTO_PER_MODE:
            break
        if id(cl) not in used:
            chosen.append(cl); used.add(id(cl))
    return chosen[:AUTO_PER_MODE]


def short(t, n=60):
    return t if len(t) <= n else t[: n - 1].rsplit(" ", 1)[0] + "…"


def build(mode, chosen, tr):
    # 1) शीर्षकों का हिंदी अनुवाद
    for cl in chosen:
        head = cl["items"][0]
        cl["hi"] = tr(head["title"], head["lang"])
        cl["htk"] = toks(cl["hi"] or head["title"])
    # 2) अनुवाद के बाद अलग-अलग भाषाओं की एक ही ख़बर को जोड़ना
    merged = []
    for cl in chosen:
        for m in merged:
            if cl["hi"] and m["hi"] and jacc(cl["htk"], m["htk"]) >= 0.4:
                m["items"] += cl["items"]
                break
        else:
            merged.append(cl)
    out = []
    for cl in merged:
        items = cl["items"]
        head = items[0]
        langs = sorted({c["lang"] for c in items}, key=LANGS.index)
        nsrc = len({c["source"] for c in items})
        vph = max([c.get("vph", 0) for c in items] + [0])
        title = cl["hi"] or head["title"]
        cat = head["cat"]
        tagged = not cl["hi"] and head["lang"] not in ("hi",)
        strong = any(w in (title + " " + head["title"]).lower() for w in STRONG)
        e = min(98, 35 + 8 * nsrc + 6 * len(langs) + (15 if vph > 5000 else 8 if vph > 1000 else 0))
        s = (f"{head['source']} ({LN[head['lang']]}) की रिपोर्ट के मुताबिक: {title}।"
             + (f" मूल शीर्षक: “{head['title']}”।" if head["lang"] != "hi" else "")
             + f" {nsrc} स्रोतों ने यह ख़बर दी" + (f", {len(langs)} भाषाओं में" if len(langs) > 1 else "") + "।")
        facts = []
        for c in items:
            if len(facts) >= 3:
                break
            f = f"{c['source']}: {c['title'] if c['lang'] in ('hi',) else (tr(c['title'], c['lang']) or c['title'])}"
            if f not in facts:
                facts.append(short(f, 140))
        if len(facts) < 3:
            facts.append(f"{nsrc} स्रोतों में ख़बर" + (f", {len(langs)} भाषाओं में" if len(langs) > 1 else ""))
        if len(facts) < 3:
            facts.append(f"ताज़ा अपडेट: {LN[head['lang']]} मीडिया")
        sh = short(title)
        risk = "स्वचालित विषय — सिर्फ़ शीर्षक पर आधारित, अनुवाद मशीन से। वीडियो बनाने से पहले मूल ख़बर खोलकर तथ्य जाँचें।"
        if cat in SENSITIVE or any(w in title for w in ("बलात्कार", "दुष्कर्म", "रेप")):
            risk += " पीड़ित (ख़ासकर यौन हिंसा पीड़िता/नाबालिग) की पहचान किसी भी रूप में न दिखाएँ।"
        if tagged:
            risk += " अनुवाद उपलब्ध नहीं हो सका — मूल भाषा का शीर्षक दिखाया गया है; ब्राउज़र के अनुवाद से स्रोत पढ़ें।"
        out.append({
            "id": "a" + hashlib.md5(head["url"].encode()).hexdigest()[:10], "auto": 1, "c": cat,
            "ts": max(c["ts"] for c in items), "l": langs, "t": title[:160], "s": s[:700],
            "w": f"{nsrc} स्रोत, {len(langs)} भाषा{'एँ' if len(langs) > 1 else ''}" + (f", YouTube पर ~{vph:,} व्यूज़/घंटा" if vph else "") + " — ताज़ा और कई जगह कवर हो रही ख़बर।",
            "sig": [f"{nsrc} रिपोर्टें, {len(langs)} भाषाओं में"] + ([f"YouTube: ~{vph:,} व्यूज़/घंटा"] if vph else []),
            "e": e, "m": 85 if strong else 60, "f": 92 if mode == "m" else 80, "q": 75 if strong else 65,
            "kw": short(title, 40), "en": head["title"][:80] if head["lang"] == "en" else "", "keys": [cat, LN[head["lang"]]],
            "hooks": [f"ब्रेकिंग: {sh}", f"{cat} से जुड़ी बड़ी ख़बर — {sh}", f"{sh} — पूरा मामला क्या है?"],
            "facts": facts, "ask": ASK[mode],
            "tags": (TAGS.get(cat, []) + MODE_TAGS[mode])[:8], "thumb": [short(title, 24), cat],
            "fmt": FMT.get(cat, "हेडलाइन + 3 तथ्य वाला टेक्स्ट-रील, स्रोत स्क्रीन पर दिखाएँ"), "risk": risk,
            "src": [[c["type"], c["source"], c["url"], c["lang"]] for c in items][:8],
        })
    return out


def merge(old, new):
    keep = {}
    for it in old:
        age = NOW - parse_iso(it.get("ts"))
        limit = dt.timedelta(hours=KEEP_AUTO_H) if it.get("auto") else dt.timedelta(days=KEEP_DAYS)
        if it.get("ever") or age < limit:
            keep[it["id"]] = it
    for it in new:
        urls = {s[2] for s in it["src"]}
        for k, o in list(keep.items()):  # उसी ख़बर का पुराना स्वचालित विषय हटाओ
            if o.get("auto") and k != it["id"] and urls & {s[2] for s in o.get("src", [])}:
                del keep[k]
        keep[it["id"]] = it
    items = sorted(keep.values(), key=lambda x: x["ts"], reverse=True)
    cur = [i for i in items if not i.get("auto")]
    auto = [i for i in items if i.get("auto")]
    return cur + auto[: max(0, MAX_ITEMS - len(cur))]


def main():
    prev = json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {"p": [], "m": []}
    tr = Translator(prev.get("tx", {}))
    changed = False
    for mode in ("p", "m"):
        print(f"[{mode}] ख़बरें जुटाई जा रही हैं…")
        cands = collect(mode)
        print(f"[{mode}] {len(cands)} ख़बरें, {len({c['lang'] for c in cands})} भाषाएँ")
        if not cands:
            continue
        new = build(mode, pick(clusters_of(cands)), tr)
        merged = merge(prev.get(mode, []), new)
        if json.dumps(merged, sort_keys=True, ensure_ascii=False) != json.dumps(prev.get(mode, []), sort_keys=True, ensure_ascii=False):
            prev[mode] = merged
            changed = True
        print(f"[{mode}] {len(new)} स्वचालित विषय")
    prev["tx"] = dict(list(tr.cache.items())[-1500:])
    if changed:
        prev["scan"] = iso(NOW)
    prev.pop("h", None)
    DATA.write_text(json.dumps(prev, ensure_ascii=False, indent=1), encoding="utf-8")
    print("बदलाव सहेजे:" if changed else "कोई बदलाव नहीं", prev.get("scan"), f"(नए अनुवाद: {MAX_TRANSLATE - tr.budget})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
