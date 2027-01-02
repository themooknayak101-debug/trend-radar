#!/usr/bin/env python3
"""
ट्रेंड रडार — मुफ़्त ऑटो-अपडेटर (Claude API की ज़रूरत नहीं)

हर रन में:
  1. Google News RSS से 12 भारतीय भाषाओं में दोनों मोड (मेरे अकाउंट / द मूकनायक) की ताज़ा ख़बरें।
  2. (वैकल्पिक, मुफ़्त) YOUTUBE_API_KEY हो तो हर 2 घंटे में तेज़ चलते YouTube वीडियो (डैशबोर्ड पर अलग सूची)।
  3. एक जैसी ख़बरों को नियमों से एक विषय में जोड़ना (शब्द-मिलान), फिर स्कोर:
       कितने स्रोत + कितनी भाषाएँ + YouTube रफ़्तार + भावनात्मक शब्द + ताज़गी।
  4. चुने गए विषयों के शीर्षक का मुफ़्त हिंदी अनुवाद (MyMemory API, कैश के साथ)।
  5. हिंदी टेम्पलेट से हुक, तथ्य, सवाल, हैशटैग, थंबनेल टेक्स्ट।
  6. सटीकता की जाँचें (सब मुफ़्त):
       • Google News की मुख्य सुर्खियाँ और उनके साथ दिए गए दूसरे प्रकाशन
       • हर चुने विषय की दोबारा खोज — कितने स्वतंत्र प्रकाशनों ने छापा (एक समूह के कई संस्करण = एक)
       • Google Trends India — लोग सच में क्या खोज रहे हैं (अनुमान की जगह असली सर्च-संख्या)
       • शीर्षक श्रेणी से मेल न खाए या ख़बर विदेश की हो तो छँटनी; मिलता-जुलता फ़ैक्ट-चेक हो तो निशान
       • ज़्यादातर फ़ीड विफल हों तो पुराना डेटा सुरक्षित रहता है
  7. data.json में मिलाना — वही ख़बर अगले रन में नए स्रोतों से आए तो पुराने विषय में ही जुड़ती है
     और hist में दर्ज होता है कि कवरेज कब कितने स्रोतों तक पहुँची (डैशबोर्ड का “बढ़ रहा है” संकेत)।
     Claude ऐप में बनाए गए (क्यूरेटेड) विषय सुरक्षित रहते हैं।

कोई ज़रूरी key नहीं। वैकल्पिक GitHub Secrets: YOUTUBE_API_KEY, MYMEMORY_EMAIL (अनुवाद-सीमा 5,000 से 50,000 अक्षर/दिन)।
"""
import datetime as dt
import hashlib
import html
import json
import math
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import feedparser
import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data.json"
NOW = dt.datetime.now(dt.timezone.utc)
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

LOOKBACK_H = int(os.getenv("TR_LOOKBACK_HOURS", "24"))
KEEP_AUTO_H = int(os.getenv("TR_KEEP_AUTO_HOURS", "48"))     # स्वचालित विषय कितने घंटे रहें
KEEP_DAYS = int(os.getenv("TR_KEEP_DAYS", "7"))              # क्यूरेटेड विषय कितने दिन रहें
AUTO_PER_MODE = int(os.getenv("TR_AUTO_PER_MODE", "18"))     # हर रन में कितने स्वचालित विषय
MAX_ITEMS = int(os.getenv("TR_MAX_ITEMS", "40"))
MAX_TRANSLATE = int(os.getenv("TR_MAX_TRANSLATE", "60"))     # हर रन में अधिकतम नए अनुवाद
YT_EVERY_H = int(os.getenv("TR_YT_EVERY_HOURS", "2"))        # YouTube का मुफ़्त कोटा बचाने के लिए
TRANSLATE = os.getenv("TR_TRANSLATE", "on") != "off"
EMAIL = os.getenv("MYMEMORY_EMAIL", "").strip()
SAME = float(os.getenv("TR_SAME", "0.45"))                   # दो शीर्षक एक ही ख़बर कब माने जाएँ (0–1)
MAX_SRC = 12                                                 # हर विषय में अधिकतम स्रोत-लिंक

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
        ("bn", "দলিত", "दलित"), ("bn", "আদিবাসী", "आदिवासी"), ("bn", "জাতি সংরক্ষণ কোটা", "आरक्षण"),
        ("pa", "ਦਲਿਤ", "दलित"), ("pa", "ਰਾਖਵਾਂਕਰਨ", "आरक्षण"),
        ("ur", "دلت", "दलित"), ("ur", "مسلمان اقلیت", "अल्पसंख्यक"), ("ur", "ریزرویشن", "आरक्षण"),
        ("gu", "દલિત", "दलित"), ("gu", "અનામત", "आरक्षण"), ("gu", "આદિવાસી", "आदिवासी"),
        ("or", "ଦଳିତ", "दलित"), ("or", "ଆଦିବାସୀ", "आदिवासी"),
    ],
}
# हर खोज ≈ 101 यूनिट; 6 खोज × दिन में 12 बार ≈ 7,300 (मुफ़्त सीमा 10,000/दिन)। बढ़ाएँ तो TR_YT_EVERY_HOURS भी बढ़ाएँ
YT_QUERIES = {"p": [("hi", "न्यूज़", "राष्ट्रीय"), ("en", "India news", "राष्ट्रीय")],
              "m": [("hi", "दलित", "दलित"), ("hi", "आरक्षण", "आरक्षण"), ("hi", "आदिवासी", "आदिवासी"), ("hi", "अंबेडकर", "अंबेडकर")]}
YT_STORY = 2                                                 # एक ही ख़बर के अधिकतम कितने वीडियो
YT_VER = 2                                                   # सूची बनाने का नियम बदले तो बढ़ाएँ: अगले रन में तुरंत नई जाँच
YT_SHOW = 12                                                 # डैशबोर्ड की YouTube सूची में हर अकाउंट के कितने वीडियो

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
    "न्यायपालिका": ["#SupremeCourt", "#Law"], "मौसम": ["#Weather", "#मौसम", "#IMD"],
    "खेल": ["#Sports", "#Cricket", "#खेल"], "विदेश": ["#WorldNews", "#विदेश"], "मनोरंजन": ["#Entertainment", "#Bollywood"],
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
# “राष्ट्रीय” बहुत चौड़ी श्रेणी है — शीर्षक के शब्दों से सही श्रेणी (पहला मेल मान्य)
CAT_RULES = [
    ("मौसम", ["मौसम", "बारिश", "कोहरा", "कोहरे", "शीतलहर", "ठंड का", "ठंड की", "तापमान", "चक्रवात", "मानसून", "भूकंप", "पारा "]),
    ("खेल", ["क्रिकेट", "टी20", "वनडे", "आईपीएल", "फ़ुटबॉल", "फुटबॉल", "ओलंपिक", "कबड्डी", "खिलाड़ी"]),
    ("अर्थव्यवस्था", ["सोने की कीमत", "सोने के दाम", "चांदी", "शेयर बाज़ार", "शेयर बाजार", "सेंसेक्स", "जीएसटी", "महंगाई", "आरबीआई", "rbi", "अर्थव्यवस्था", "बैंक", "रुपये", "रुपया", "निवेश", "जीडीपी", "economy"]),
    ("न्यायपालिका", ["सुप्रीम कोर्ट", "हाईकोर्ट", "हाई कोर्ट", "उच्च न्यायालय"]),
    ("मनोरंजन", ["फ़िल्म", "फिल्म", "बॉलीवुड", "ओटीटी", "बॉक्स ऑफिस"]),
    ("विज्ञान", ["इसरो", "isro", "गगनयान", "उपग्रह", "सैटेलाइट", "अंतरिक्ष", "वैज्ञानिक", "नासा"]),
    ("स्वास्थ्य", ["स्वास्थ्य", "वायरस", "डेंगू", "बीमारी", "अस्पताल", "डॉक्टर", "कैंसर", "संक्रमण", "टीका", "इबोला", "health"]),
    ("टेक्नोलॉजी", ["एआई", " ai ", "ai ", "टेक्नोलॉजी", "स्मार्टफोन", "चिप", "सॉफ्टवेयर", "साइबर", "आर्टिफिशियल", "nvidia", "phone"]),
    ("राजनीति", ["संसद", "लोकसभा", "राज्यसभा", "चुनाव", "विधानसभा", "भाजपा", "कांग्रेस", "मुख्यमंत्री", "सांसद", "विधायक"]),
]
# विषय नहीं, सिर्फ़ बुलेटिन/ई-पेपर/लाइव-स्ट्रीम वाले शीर्षक
JUNK = re.compile(
    r"(top\s*\d+\s*(news|headlines)|e-?paper|\| *newspaper|- *newspaper|news bulletin|live\s*tv|speed news|fast news"
    r"|(दोपहर|सुबह|शाम|रात|आज|दिन भर) की (\d+ )?(बड़ी|मुख्य|प्रमुख|ताज़ा|ताजा|टॉप)[^।|]{0,12}(ख़बर|खबर|न्यूज़|समाचार|सुर्खियाँ|सुर्खियां)"
    r"|राशिफल|horoscope|लाइव स्कोर|live score|लाइव मैच|live cricket|न्यूज़ बुलेटिन|समाचार बुलेटिन)", re.I)
SKIP_SOURCES = {"vietnam.vn"}
# YouTube पर गाने, स्टेटस, व्लॉग: ख़बर नहीं। शीर्षक में गंभीर शब्द (हत्या, FIR, गिरफ़्तार…) हो तो रहने दो
YT_JUNK = re.compile(r"(?<![\w\u0900-\u097F])(songs?|सॉन्ग|सॉंग|सांग|गीत|गाना|गाने|dj|remix|lyrics|whatsapp status|स्टेटस|comedy|कॉमेडी|vlogs?|व्लॉग|dance|डांस|shortvideo)(?![\w\u0900-\u097F])", re.I)


def yt_junk(title):
    bare = re.sub(r"#\S+", " ", title)          # सिर्फ़ हैशटैग वाला शीर्षक
    if len([w for w in SPLIT.split(bare) if len(w) > 1]) < 3:
        return True
    low = title.lower().replace("\u093c", "")
    return bool(YT_JUNK.search(low)) and not any(w.replace("\u093c", "") in low for w in STRONG + ["fir", "एफआईआर", "मुकदमा", "पुलिस", "police"])


# Google News की संपादित सुर्खियाँ (खोज से ज़्यादा भरोसेमंद): (भाषा, सेक्शन, श्रेणी)
HEADS = [(x, "", "राष्ट्रीय") for x in LANGS] + [
    (x, sec, cat) for x in ("hi", "en") for sec, cat in (
        ("NATION", "राष्ट्रीय"), ("BUSINESS", "अर्थव्यवस्था"), ("SCIENCE", "विज्ञान"), ("HEALTH", "स्वास्थ्य"), ("TECHNOLOGY", "टेक्नोलॉजी"))]
VERIFY_MAX = int(os.getenv("TR_VERIFY", "18"))               # हर मोड में कितने विषयों की दोबारा पुष्टि-खोज
FEED = Counter()                                             # ok / all: कितनी फ़ीड चलीं

# द मूकनायक: शीर्षक में मुद्दे का शब्द होना ज़रूरी; वही शब्द सही श्रेणी भी तय करता है
M_RULES = [
    ("अंबेडकर", "अंबेडकर आंबेडकर अम्बेडकर ambedkar जय_भीम समता_सैनिक buddhis बौद्ध"),
    ("पेरियार", "पेरियार periyar"),
    ("ट्रांसजेंडर", "ट्रांसजेंडर ट्रांस किन्नर transgender"),
    ("छुआछूत", "छुआछूत अस्पृश्य मैला सीवर सफाईकर्मी सफाई_कर्मचारी untouchab scaveng sewer"),
    ("जाति जनगणना", "जाति_जनगणना जातिगत_जनगणना जातीय_जनगणना जातिवार जनगणना caste_census census"),
    ("आरक्षण", "आरक्षण कोटा reservation quota"),
    ("OBC", "ओबीसी पिछड़ obc backward_class"),
    ("आदिवासी", "आदिवासी जनजाति अनुसूचित_जनजाति पेसा वनाधिकार एसटी adivasi tribal tribe"),
    ("दलित", "दलित अनुसूचित_जाति एससी बहुजन मायावती बसपा dalit bahujan scheduled_caste sc/st"),
    ("जातीय हिंसा", "जातिगत जातीय जातिवाद जातिसूचक caste"),
    ("अल्पसंख्यक", "अल्पसंख्यक मुस्लिम मुसलमान ईसाई वक्फ मदरसा मस्जिद चर्च समान_नागरिक minorit muslim christian waqf"),
    ("संविधान", "संविधान constitution"),
]
# ये वाक्यांश मुद्दे के शब्द जैसे दिखते हैं पर मुद्दा नहीं हैं; मिलान से पहले हटाए जाते हैं।
# शीर्षक में मुद्दे का कोई और शब्द हो (जैसे दलित) तो ख़बर फिर भी रहती है। न्याय दर्पण की nd-config → mask सूची से।
M_MASK = " ".join((
    # टिकट, होटल और दूसरे अर्थ वाला reservation
    "रेलवे_आरक्षण रेल_आरक्षण ट्रेन_आरक्षण ट्रेन_में_आरक्षण टिकट_आरक्षण आरक्षण_चार्ट आरक्षण_काउंटर आरक्षण_केंद्र आरक्षण_टिकट",
    "railway_reservation train_reservation ticket_reservation reservation_chart reservation_counter reservation_centre reservation_center",
    "table_reservation hotel_reservation restaurant_reservation without_reservation expressed_reservation express_reservation",
    "have_reservations has_reservations reservations_about reservations_over indian_reservation native_american_reservation",
    # कोटा: आयात, हज, गैस; और कोटा शहर
    "lpg_quota export_quota import_quota fertiliser_quota fertilizer_quota tatkal_quota hajj_quota haj_quota sugar_quota fishing_quota",
    "visa_quota fuel_quota ration_quota water_quota immigration_quota हज_कोटा तत्काल_कोटा कोटा_कोचिंग कोटा_शहर",
    # ज़िले और संस्थान
    "अंबेडकर_नगर अंबेडकरनगर अम्बेडकर_नगर अम्बेडकरनगर आंबेडकर_नगर आंबेडकरनगर ambedkar_nagar ambedkar_stadium ambedkar_hospital",
    "अंबेडकर_स्टेडियम अंबेडकर_अस्पताल आंबेडकर_अस्पताल पेरियार_नदी पेरियार_टाइगर periyar_river periyar_tiger periyar_national_park",
    "periyar_wildlife periyar_university periyar_lake periyar_valley periyar_dam किन्नर_कैलाश",
    # minority/christian के दूसरे अर्थ
    "minority_stake minority_share minority_investor minority_interest minority_government christian_bale christian_horner",
    "christian_eriksen christian_pulisic christian_louboutin christian_dior christian_michel christian_medical_college christian_stewart"))
FOREIGN = "बांग्लादेश ढाका हसीना पाकिस्तान वियतनाम चीन चीनी नेपाल काठमांडू म्यांमार श्रीलंका इजराइल गाजा ईरान रूस यूक्रेन ब्रिटेन अमेरिका अमेरिकी ट्रंप राउलिंग क्यूबा कांगो सिंगापुर इजरायल तेल_अवीव ऑस्ट्रेलिया कनाडा अफगानिस्तान cuba congo singapore us_launches bangladesh dhaka hasina pakistan vietnam china nepal myanmar israel gaza iran russia ukraine britain u.s. trump rowling"
HOME = "भारत भारतीय इंडिया india indian"
# एक ही समूह के अलग संस्करण/भाषाएँ एक प्रकाशन गिने जाएँ
FAMILY = [("news18", "news18|news 18|cnn-news18"), ("etv", r"etv"), ("abp", r"\babp\b"), ("zee", r"\bzee|wion|dna india"), ("tv9", "tv9"),
          ("indiatoday", "aaj ?tak|आज ?तक|india today|lallantop|लल्लनटॉप|business today"), ("jagran", "jagran|जागरण|naidunia"),
          ("bhaskar", "bhaskar|भास्कर|divya marathi"), ("ujala", "amar ujala|अमर उजाला"), ("ndtv", "ndtv"), ("bbc", "bbc"),
          ("toi", "times of india|navbharat ?times|नवभारत टाइम्स|maharashtra times|ei samay|samayam|economic times|times now"),
          ("ht", "hindustan times|live ?hindustan|हिन्दुस्तान|livemint|^mint$"), ("ie", "indian express|jansatta|जनसत्ता|loksatta|financial express"),
          ("hindu", r"the ?hindu\b|businessline"), ("manorama", "manorama|the week"), ("mathrubhumi", "mathrubhumi"), ("oneindia", "oneindia"),
          ("asianet", "asianet"), ("lokmat", "lokmat"), ("patrika", "patrika|पत्रिका"), ("dd", "dd news|doordarshan|akashvani|newsonair")]
FAMILY = [(k, re.compile(v, re.I)) for k, v in FAMILY]
SOCIAL = re.compile(r"facebook|youtube|instagram|twitter|x\.com|reddit|sharechat|threads", re.I)
STOP = set("""और का के की को से में पर है हैं था थे थी ने कि यह वह इस उस एक भी तो ही या लिए साथ बाद पहले अब आज कल क्या
क्यों कैसे कहा बोले लेकर गया गई गए हुआ हुई हुए होगा होगी होंगे रहा रही रहे कर करने किया करते नहीं न हो जा जाने वाले वाली वाला
तक जो जब दो तीन अपने अपनी उनके उनकी इसके बीच खिलाफ लाइव समाचार खबर न्यूज वीडियो बड़ी
live news video breaking the and for with from after over has was are his her its that this will new says not""".replace("\u093c", "").split())
SPLIT = re.compile(r"[^\w\u0900-\u0DFF\u0600-\u06FF]+")


def iso(t):
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    try:
        t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=IST)   # टाइमज़ोन न लिखा हो तो भारतीय समय
    except Exception:
        return NOW


def toks(s):
    # \u093c = नुक़्ता: “ख़बर” और “खबर” एक ही शब्द माने जाएँ
    return {w for w in SPLIT.split(s.lower().replace("\u093c", "")) if len(w) > 1 and w not in STOP and not w.isdigit()}


class Same:
    """दो शीर्षक एक ही ख़बर हैं या नहीं: दुर्लभ शब्द (नाम, जगह) ज़्यादा वज़न, आम शब्द कम।"""

    def __init__(self, titles):
        docs = [toks(t) for t in dict.fromkeys(titles)]
        self.df, self.n = Counter(w for d in docs for w in d), len(docs)

    def w(self, words):
        return sum(math.log((self.n + 1) / (self.df[x] + 1)) + 0.3 for x in words)

    def __call__(self, a, b):
        shared = a & b
        if len(shared) < 2:
            return a == b and len(a) > 0
        return 2 * self.w(shared) / max(0.01, self.w(a) + self.w(b)) >= SAME


def clean_title(t):
    return re.sub(r"\s+", " ", re.sub(r"(\.\s*){2,}", ". ", t)).strip(" |-–")


def strip_tails(cands):
    """“… - आंध्र प्रभा | तेलुगु न्यूज़ डेली” जैसी बार-बार आने वाली पूँछ हटाओ।"""
    cut = re.compile(r"\s[|\-–]\s")
    n = Counter(seg.strip() for c in cands for seg in set(cut.split(c["title"])[1:]))
    for c in cands:
        parts = cut.split(c["title"])
        while len(parts) > 1 and (n[parts[-1].strip()] >= 3 or parts[-1].strip().lower() in c["source"].lower()):
            parts.pop()
        if len(parts) < len(cut.split(c["title"])):
            c["title"] = " - ".join(x.strip() for x in parts)
    return cands


def lex(words):
    """शब्द-सूची → regex; शब्द की शुरुआत पर ही मेल (ताकि “प्रजाति” में “जाति” न पकड़े)।"""
    ws = [re.escape(w.replace("\u093c", "").replace("_", " ")) for w in words.split()]
    return re.compile(r"(?<![\w\u0900-\u097F])(" + "|".join(ws) + ")", re.I)


M_LEX = [(c, lex(w)) for c, w in M_RULES]
M_MASK_RE = lex(M_MASK)
FOREIGN_RE, HOME_RE = lex(FOREIGN), lex(HOME)
NATIVE = {}   # द मूकनायक के मूल-भाषा वाले खोज-शब्द: शीर्षक में हों तो विषय से मेल पक्का
for _l, _q, _c in QUERIES["m"]:
    NATIVE.setdefault(_l, []).append((_q.split()[0].lower(), _c))


def better_cat(cat, title, trusted=False):
    if FOREIGN_RE.search(title.replace("\u093c", "")) and not HOME_RE.search(title):
        return "विदेश"
    low = " " + title.lower().replace("\u093c", "") + " "
    fits = [c for c, ws in CAT_RULES if any(w.replace("\u093c", "") in low for w in ws)]
    if cat in fits or trusted and cat != "राष्ट्रीय":
        return cat
    return fits[0] if fits else "राष्ट्रीय"


def m_cat(hi, orig, lang):
    """द मूकनायक के मुद्दे से शीर्षक का मेल: सही श्रेणी, या None (विषय से बाहर/विदेश की ख़बर)।"""
    t = (hi + " " + orig).replace("\u093c", "")
    if FOREIGN_RE.search(t) and not HOME_RE.search(t):
        return None
    t = M_MASK_RE.sub(" | ", t)
    for c, rx in M_LEX:
        if rx.search(t):
            return c
    if lang not in ("hi", "en"):
        for w, c in NATIVE.get(lang, []):
            if w in orig.lower() and not hi:   # अनुवाद न हो तभी सिर्फ़ मूल शब्द पर भरोसा
                return c
    return None


def family(src):
    hit = next((k for k, rx in FAMILY if rx.search(src)), None)
    if hit:
        return hit
    # “Scroll” और “Scroll.in”, “The Print” और “ThePrint” एक ही प्रकाशन
    name = re.sub(r"^www\.|(\.(com|in|co|org|net|news))+$", "", src.lower().strip())
    name = re.sub(r"\W", "", name)
    return re.sub(r"^the(?=\w{3})", "", name)


def outlets(rows):
    """rows: (type, source) — कितने स्वतंत्र प्रकाशन; सोशल मीडिया/YouTube पुष्टि नहीं गिने जाते।"""
    return max(1, len({family(n) for t, n in rows if t == "news" and not SOCIAL.search(n)}))


# ---------- ख़बरें जुटाना ----------
def fetch(url, what):
    FEED["all"] += 1
    for attempt in (1, 2):
        try:
            r = requests.get(url, headers=UA, timeout=20)
            r.raise_for_status()
            FEED["ok"] += 1
            return r.content
        except Exception as e:
            err = e
            time.sleep(3 * attempt)   # 429/अस्थायी रुकावट: थोड़ा रुककर एक बार और
    print(f"  फ़ीड विफल {what}: {str(err)[:120]}", file=sys.stderr)
    return None


REL = re.compile(r'<a href="(https://[^"]+)"[^>]*>(.*?)</a>(?:&nbsp;|\s|\xa0)*<font[^>]*>(.*?)</font>', re.S)


def parse_feed(content, lang, cat, top=0, limit=15, hours=LOOKBACK_H):
    out = []
    for e in feedparser.parse(content or b"").entries[:limit]:
        pp, link = e.get("published_parsed"), e.get("link", "")
        if not pp or not link.startswith("https://"):
            continue
        ts = dt.datetime(*pp[:6], tzinfo=dt.timezone.utc)
        if NOW - ts > dt.timedelta(hours=hours) or ts > NOW + dt.timedelta(hours=1):
            continue
        try:
            src = e.source.title  # type: ignore[attr-defined]
        except Exception:
            src = ""
        title = html.unescape(e.get("title", "")).strip()
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        title = clean_title(title)
        if not title or JUNK.search(title) or src.lower() in SKIP_SOURCES:
            continue
        c = {"title": title[:400], "source": src or "समाचार", "url": link, "ts": iso(ts), "lang": lang, "type": "news", "cat": cat}
        if top:   # सुर्खी के साथ Google जो “पूरी कवरेज” देता है, वही ख़बर दूसरे प्रकाशनों में
            c["top"] = 1
            c["rel"] = [{"title": clean_title(html.unescape(re.sub("<[^>]+>", "", t)))[:400], "source": html.unescape(re.sub("<[^>]+>", "", n)).strip(),
                         "url": html.unescape(u), "ts": c["ts"], "lang": lang, "type": "news", "cat": cat}
                        for u, t, n in REL.findall(e.get("summary", "")) if html.unescape(u) != link][:8]
        out.append(c)
    return out


def gnews(q, lang, cat, when="1d", hours=LOOKBACK_H):
    url = f"https://news.google.com/rss/search?q={quote(q + ' when:' + when)}&hl={lang}&gl=IN&ceid=IN:{lang}"
    return parse_feed(fetch(url, f"[{lang}] {q}"), lang, cat, hours=hours)


def headlines(lang, sec, cat):
    path = f"/headlines/section/topic/{sec}" if sec else ""
    url = f"https://news.google.com/rss{path}?hl={lang}&gl=IN&ceid=IN:{lang}"
    return parse_feed(fetch(url, f"सुर्खियाँ [{lang}] {sec}"), lang, cat, top=1, limit=20)


def google_trends():
    """Google Trends India: अभी सबसे ज़्यादा क्या खोजा जा रहा है।"""
    raw = fetch("https://trends.google.com/trending/rss?geo=IN", "Google Trends")
    out = []
    try:
        ns = "{https://trends.google.com/trending/rss}"
        for it in ET.fromstring(raw).iter("item") if raw else []:
            m = re.search(r"([\d.,]+)\s*([KMkm]?)", it.findtext(ns + "approx_traffic") or "")
            n = float(m[1].replace(",", "")) * {"k": 1e3, "m": 1e6}.get(m[2].lower(), 1) if m else 0
            news = [[(x.findtext(ns + "news_item_title") or "")[:160], x.findtext(ns + "news_item_source") or "", x.findtext(ns + "news_item_url") or ""]
                    for x in it.iter(ns + "news_item")]
            q = (it.findtext("title") or "").strip()
            if q and n and not JUNK.search(q):
                out.append({"q": q[:80], "n": int(n), "news": [x for x in news if x[2].startswith("https://")][:3]})
    except Exception as e:
        print(f"  Google Trends पढ़ा नहीं गया: {e}", file=sys.stderr)
    return sorted(out, key=lambda x: -x["n"])[:25]


def searched(trends):
    """जो अभी सबसे ज़्यादा खोजा जा रहा है उसकी ख़बरें; खोजे गए सारे शब्द शीर्षक में हों तभी।"""
    top = trends[:12]
    out = []
    with ThreadPoolExecutor(5) as ex:
        for t, rows in zip(top, ex.map(lambda t: gnews(t["q"], "en" if t["q"].isascii() else "hi", "राष्ट्रीय"), top)):
            q = toks(t["q"])
            for c in rows:
                if q and q <= toks(c["title"]):
                    c["gt"] = t["n"]
                    out.append(c)
    return out


def fact_checks():
    rows = gnews("फैक्ट चेक", "hi", "", "3d", 72) + gnews("fact check", "en", "", "3d", 72)
    return [c for c in rows if re.search(r"fact.?check|फ़?ैक्ट|फैक्ट|दावा|fake|false|फर्जी", c["title"], re.I)]


def yt_get(path, **params):
    """YouTube API का जवाब; key/कोटा की गड़बड़ी चुपचाप नहीं छूटती। संदेश में URL नहीं जाता, क्योंकि उसमें key होती है।"""
    try:
        r = requests.get("https://www.googleapis.com/youtube/v3/" + path, timeout=20,
                         params={**params, "key": os.getenv("YOUTUBE_API_KEY", "").strip()})
        j = r.json()
    except Exception as e:
        raise RuntimeError(type(e).__name__) from None
    if r.status_code != 200 or "error" in j:
        err = j.get("error") or {}
        raise RuntimeError(((err.get("errors") or [{}])[0].get("reason")) or err.get("status") or f"HTTP {r.status_code}")
    return j


def youtube(q, lang, cat, news=False):
    s = yt_get("search", part="snippet", q=q, type="video", regionCode="IN", relevanceLanguage=lang,
               publishedAfter=iso(NOW - dt.timedelta(hours=LOOKBACK_H)), order="viewCount", maxResults=50,
               **({"videoCategoryId": "25"} if news else {}))   # 25 = News & Politics
    ids = [i["id"]["videoId"] for i in s.get("items", []) if i.get("id", {}).get("videoId")]
    if not ids:
        return []
    out = []
    for it in yt_get("videos", part="snippet,statistics", id=",".join(ids)).get("items", []):
        pub = parse_iso(it["snippet"]["publishedAt"])
        hrs = max(1.0, (NOW - pub).total_seconds() / 3600)
        views = int(it.get("statistics", {}).get("viewCount", 0))
        title = clean_title(html.unescape(it["snippet"]["title"]))
        if not title or JUNK.search(title) or yt_junk(title):
            continue
        out.append({"title": title[:400],
                    "source": it["snippet"]["channelTitle"] + " (YouTube)",
                    "url": "https://www.youtube.com/watch?v=" + it["id"], "ts": iso(pub), "lang": lang,
                    "type": "yt", "cat": cat, "vph": round(views / hrs), "views": views})
    return out


# भारतीय लिपियों के यूनिकोड खंड एक जैसे क्रम में हैं, इसलिए एक तालिका से सबका व्यंजन-ढाँचा: “हसीना”, “হাসিনা”, “Hasina” → hsn
INDIC = dict(zip(range(0x15, 0x3A), "k kh g gh n c ch j jh n t th d dh n t th d dh n n p f b bh m y r r l l l v sh sh s h".split()))
INDIC.update({0x02: "n", 0x01: "n", 0x5B: "j", 0x5C: "d", 0x5D: "dh", 0x5E: "f"})


def skeleton(w):
    out = "".join(INDIC.get((ord(ch) - 0x900) % 0x80, "") if 0x900 <= ord(ch) <= 0xD7F else ch for ch in w.lower())
    out = re.sub("[aeiou]", "", out.replace("ph", "f").replace("w", "v").replace("z", "j"))
    return re.sub(r"(.)\1+", r"\1", out)


YT_COMMON = {skeleton(w) for w in """live news breaking latest today update updates headlines watch video shorts short viral trending reels full india indian bharat hindi
hindustan breakingnews khabar samachar december january report exclusive speech debate parliament lok sabha session government minister court supreme
modi rahul gandhi yogi akhilesh yadav congress bjp delhi bihar uttar pradesh market aaj tak ndtv abp zee republic channel shortsfeed
dalit adivasi tribal reservation ambedkar jaibhim babasaheb bhimrao caste rights samaj quota
भारत समाचार खबर खबरें मुख्य ताजा लाइव वीडियो दिसंबर जनवरी संसद लोकसभा सरकार मंत्री राहुल गांधी मोदी योगी अखिलेश यादव कांग्रेस भाजपा बीजेपी
दलित दलितों आदिवासी आदिवासियों आरक्षण अंबेडकर आंबेडकर बाबासाहेब संविधान समाज विपक्ष सांसद""".split()}


def by_story(rows):
    """व्यूज़/घंटा के क्रम में, पर एक ख़बर के YT_STORY से ज़्यादा वीडियो नहीं। दो ख़ास शब्द साझा = एक ही ख़बर, लिपि चाहे जो हो।"""
    rows = sorted(rows, key=lambda c: -c["vph"])
    keys = [{k for k in map(skeleton, toks(c["title"])) if len(k) >= 3 and k not in YT_COMMON and not k.isdigit()} for c in rows]
    story = list(range(len(rows)))
    for i in range(len(rows)):
        for j in range(i):
            if len(keys[i] & keys[j]) >= 2 and story[i] != story[j]:
                a, b = story[i], story[j]
                story = [b if x == a else x for x in story]
    out, n = [], Counter()
    for c, k in zip(rows, story):
        n[k] += 1
        if n[k] <= YT_STORY:
            out.append(c)
    return out


def youtube_all(prev):
    """पिछली सफल जाँच को YT_EVERY_H घंटे हो गए हों तो सारे वीडियो लाओ।
    घड़ी का घंटा नहीं देखा जाता: GitHub का शेड्यूल देर से चलता है और तय मिनट चूक जाता है।
    लौटाता है: (विषय बनाने के लिए ताज़ा वीडियो, डैशबोर्ड की सूची व स्थिति)।"""
    state = {"ver": YT_VER, "at": prev.get("at") if prev.get("ver") == YT_VER else None, "err": "", "p": prev.get("p", []), "m": prev.get("m", [])}
    if not os.getenv("YOUTUBE_API_KEY", "").strip():
        print("YouTube: key नहीं मिली")
        return {}, {**state, "err": "noKey"}
    due = NOW - dt.timedelta(minutes=YT_EVERY_H * 60 - 10)
    if state["at"] and parse_iso(state["at"]) > due:
        print(f"YouTube: पिछली जाँच {state['at']} — अभी बारी नहीं")
        return {}, state
    got, errs, ok = {}, [], 0
    for mode, qs in YT_QUERIES.items():
        rows = {}
        for lang, q, cat in qs:
            try:
                for c in youtube(q, lang, cat, news=mode == "p"):
                    rows.setdefault(c["url"], c)
                ok += 1
            except Exception as e:
                errs.append(str(e)[:60])
                print(f"  YouTube विफल [{q}]: {errs[-1]}", file=sys.stderr)
        got[mode] = list(rows.values())
        show = [c for c in got[mode] if mode == "p" or m_cat(c["title"], c["title"], c["lang"])]
        if show:
            state[mode] = [{"t": c["title"], "ch": c["source"][:-len(" (YouTube)")], "u": c["url"], "ts": c["ts"], "v": c["views"], "vph": c["vph"]}
                           for c in by_story(show)[:YT_SHOW]]
        found = len(got[mode])
        got[mode] = sorted(got[mode], key=lambda c: -c["vph"])[:20]   # विषय-सूची वीडियो से न भर जाए
        print(f"YouTube [{mode}]: {found} वीडियो मिले, {len(show)} विषय के")
    state["err"] = errs[0] if errs else ""
    if ok:   # सब विफल हों तो समय न बदलो: अगले रन में फिर कोशिश होगी
        state["at"] = iso(NOW)
    return got, state


def collect(mode, trends=(), videos=()):
    cands = searched(trends) if mode == "p" else []
    with ThreadPoolExecutor(5) as ex:
        jobs = [ex.submit(headlines, *h) for h in HEADS] if mode == "p" else []
        jobs += [ex.submit(gnews, q, lang, cat) for lang, q, cat in QUERIES[mode]]
        for j in jobs:
            cands += j.result()
    cands += videos
    strip_tails(cands)
    seen, uniq = set(), []
    for c in sorted(cands, key=lambda c: (c["ts"], c.get("top", 0)), reverse=True):
        k = c["source"] + "|" + re.sub(r"\W+", "", c["title"].lower())[:80]  # एजेंसी की एक ही हेडलाइन अलग स्रोतों में गिनी जाए
        if k in seen or c["url"] in seen:
            continue
        seen.update({k, c["url"]})
        # हिंदी/अंग्रेज़ी में मेल अभी जाँच लो; बाक़ी भाषाओं में अनुवाद के बाद
        if mode == "m" and c["lang"] in ("hi", "en") and not m_cat(c["title"] if c["lang"] == "hi" else "", c["title"], c["lang"]):
            continue
        uniq.append(c)
    return uniq


def readable(t):
    """अनुवाद सच में हिंदी है? दूसरी लिपि बची हो या देवनागरी कम हो तो नहीं।"""
    let = [ch for ch in t if ch.isalpha()]
    return not re.search(r"[\u0600-\u06FF\u0980-\u0DFF]", t) and sum("\u0900" <= ch <= "\u097F" for ch in let) >= 0.35 * max(1, len(let))


# ---------- अनुवाद (मुफ़्त, कैश के साथ) ----------
class Translator:
    def __init__(self, cache):
        self.cache, self.budget, self.used, self.down = cache, MAX_TRANSLATE, 0, False

    def __call__(self, text, src, peek=False):
        if src == "hi":
            return text
        key = hashlib.md5((src + "|" + text).encode()).hexdigest()[:16]
        old, tries = self.cache.get(key), 0
        if old:
            if readable(old):
                return old
            tries = int(old[1]) if re.match(r"✗\d ", old) else 1
            if tries >= 3:   # तीन बार ख़राब अनुवाद: मुफ़्त सीमा और ख़र्च न करो
                return None
        if peek or not TRANSLATE or self.down or self.budget <= 0:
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
        self.used += 1
        ok = readable(t)
        self.cache[key] = t if ok else f"✗{tries + 1} {t}"
        return t if ok else None


# ---------- विषय बनाना ----------
def clusters_of(cands):
    cls, same = [], Same([c["title"] for c in cands])
    for c in cands:  # नई से पुरानी
        tk = toks(c["title"])
        for cl in cls:
            if cl["lang"] == c["lang"] and same(tk, cl["tk"]):
                cl["items"].append(c)
                break
        else:
            cls.append({"lang": c["lang"], "tk": tk, "items": [c]})
    for cl in cls:
        have = {c["url"] for c in cl["items"]}
        for c in list(cl["items"]):
            for x in c.pop("rel", []):
                # Google का समूह कभी अलग ख़बर भी जोड़ देता है: कम-से-कम दो ख़ास शब्द साझा हों
                if x["url"] not in have and x["title"] and x["source"] and len(toks(x["title"]) & cl["tk"]) >= 2:
                    have.add(x["url"])
                    cl["items"].append(x)
    return cls


def verify(chosen, cands):
    """हर चुने विषय को उसके सबसे ख़ास शब्दों से दोबारा खोजो: और किसने छापा?"""
    same = Same([c["title"] for c in cands])
    todo = [cl for cl in chosen if outlets([(c["type"], c["source"]) for c in cl["items"]]) < 4][:VERIFY_MAX]

    def one(cl):
        head = cl["items"][0]
        rare = sorted(cl["tk"], key=lambda w: -same.w([w]))[:4]
        words = [w for w in SPLIT.split(head["title"]) if w.lower().replace("\u093c", "") in rare][:4]
        return gnews(" ".join(words), head["lang"], head["cat"]) if len(words) >= 2 else []

    with ThreadPoolExecutor(5) as ex:
        for cl, found in zip(todo, ex.map(one, todo)):
            have = {c["url"] for c in cl["items"]} | {(c["source"], c["title"]) for c in cl["items"]}
            for c in found:
                if c["url"] not in have and (c["source"], c["title"]) not in have and same(toks(c["title"]), cl["tk"]):
                    cl["items"].append(c)
    return chosen


def rank(cl):
    n = outlets([(c["type"], c["source"]) for c in cl["items"]])
    top = any(c.get("top") for c in cl["items"])
    vph = max([c.get("vph", 0) for c in cl["items"]] + [0])
    hrs = (NOW - parse_iso(max(c["ts"] for c in cl["items"]))).total_seconds() / 3600
    return 12 * min(n, 8) + (15 if top else 0) + (15 if any(c.get("gt") for c in cl["items"]) else 0) + (25 if vph > 5000 else 12 if vph > 1000 else 0) + max(0, 24 - hrs)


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


def growth(it):
    """स्रोत, भाषा और YouTube रफ़्तार से अंक व संकेत; स्रोत बढ़ें तो hist में दर्ज।"""
    nsrc, nl, vph, gt = it["n"], len(it["l"]), it.get("v", 0), it.get("gt", 0)
    it["e"] = min(98, 35 + 8 * nsrc + 6 * nl + (15 if vph > 5000 else 8 if vph > 1000 else 0) + (6 if it.get("top") else 0))
    if gt:   # असली सर्च-संख्या: 1 हज़ार ≈ 70, 1 लाख ≈ 90, 10 लाख ≈ 100
        it["q"] = min(100, round(40 + 10 * math.log10(max(10, gt))))
    srcs, lgs = f"{nsrc} प्रकाशन" + ("ों" if nsrc > 1 else ""), f"{nl} भाषा" + ("ओं" if nl > 1 else "")
    it["sig"] = [f"{srcs} में, {lgs} में"] + ([f"Google पर {gt:,}+ सर्च"] if gt else []) + (["Google News की मुख्य सुर्खी"] if it.get("top") else []) + ([f"YouTube: ~{vph:,} व्यूज़/घंटा"] if vph else [])
    it["w"] = ((f"{srcs} ने यह ख़बर दी, {lgs} में — कई जगह कवर हो रही है।" if nsrc > 1 else
                "अभी सिर्फ़ एक प्रकाशन में मिली — दूसरा स्रोत मिलने तक पुष्टि करें।")
               + (f" YouTube पर ~{vph:,} व्यूज़/घंटा।" if vph else ""))
    hist = it.setdefault("hist", [])
    if not hist or hist[-1][1] < nsrc:
        hist.append([iso(NOW), nsrc])
    it["hist"] = hist[:1] + hist[1:][-11:]
    return it


def build(mode, chosen, tr):
    # 1) शीर्षकों का हिंदी अनुवाद
    for cl in chosen:
        head = cl["items"][0]
        cl["hi"] = tr(head["title"], head["lang"])
        cl["htk"] = toks(cl["hi"] or head["title"])
    # 2) अनुवाद के बाद अलग-अलग भाषाओं की एक ही ख़बर को जोड़ना
    merged, same = [], Same(list(tr.cache.values()) + [cl["hi"] or "" for cl in chosen])
    for cl in chosen:
        for m in merged:
            if cl["hi"] and m["hi"] and same(cl["htk"], m["htk"]):
                m["items"] += cl["items"]
                break
        else:
            merged.append(cl)
    out = []
    for cl in merged:
        items = cl["items"]
        head = items[0]
        if not cl["hi"] and head["lang"] != "en":  # अनुवाद नहीं मिला: जाँचे बिना न दिखाओ, अगले रन में फिर मौक़ा
            continue
        if JUNK.search(cl["hi"] or ""):  # अनुवाद के बाद पता चला कि यह सिर्फ़ बुलेटिन है
            continue
        langs = sorted({c["lang"] for c in items}, key=LANGS.index)
        nsrc = outlets([(c["type"], c["source"]) for c in items])
        top = int(any(c.get("top") for c in items))
        vph = max([c.get("vph", 0) for c in items] + [0])
        title = clean_title(cl["hi"] or head["title"])
        cat = m_cat(cl["hi"] or "", head["title"], head["lang"]) if mode == "m" else better_cat(head["cat"], title, top)
        if not cat:
            continue
        tagged = not cl["hi"] and head["lang"] not in ("hi",)
        strong = any(w in (title + " " + head["title"]).lower() for w in STRONG)
        s = (f"{head['source']} ({LN[head['lang']]}) की रिपोर्ट के मुताबिक: {title}।"
             + (f" मूल शीर्षक: “{head['title']}”।" if head["lang"] != "hi" else "")
             + (f" {nsrc} प्रकाशनों ने यह ख़बर दी" + (f", {len(langs)} भाषाओं में" if len(langs) > 1 else "") + "।" if nsrc > 1 else ""))
        facts, told = [], []
        for c in items:
            if len(facts) >= 3:
                break
            ft = c["title"] if c["lang"] == "hi" else cl["hi"] if c is head else tr(c["title"], c["lang"], peek=True)
            if not ft:   # अनुवाद-कोटा शीर्षकों के लिए बचाओ
                continue
            tk = toks(ft)
            if any(len(tk & o) >= 0.7 * max(1, min(len(tk), len(o))) for o in told):
                continue   # वही शीर्षक दूसरे शब्दों में — नया तथ्य नहीं
            told.append(tk)
            facts.append(short(f"{c['source']}: {ft}", 140))
        if len(facts) < 3:
            facts.append(f"{nsrc} प्रकाशनों में यह ख़बर" + (f", {len(langs)} भाषाओं में" if len(langs) > 1 else "") if nsrc > 1
                         else f"अभी सिर्फ़ {head['source']} की रिपोर्ट — दूसरे स्रोत से पुष्टि करें")
        if len(facts) < 3:
            facts.append(f"ताज़ा अपडेट: {LN[head['lang']]} मीडिया")
        sh = short(title)
        hot = NOW - parse_iso(max(c["ts"] for c in items)) < dt.timedelta(hours=3) and nsrc > 1
        risk = "स्वचालित विषय — सिर्फ़ शीर्षक पर आधारित, अनुवाद मशीन से। वीडियो बनाने से पहले मूल ख़बर खोलकर तथ्य जाँचें।"
        if cat in SENSITIVE or any(w in title for w in ("बलात्कार", "दुष्कर्म", "रेप")):
            risk += " पीड़ित (ख़ासकर यौन हिंसा पीड़िता/नाबालिग) की पहचान किसी भी रूप में न दिखाएँ।"
        if tagged:
            risk += " अनुवाद उपलब्ध नहीं हो सका — मूल भाषा का शीर्षक दिखाया गया है; ब्राउज़र के अनुवाद से स्रोत पढ़ें।"
        out.append(growth({
            "id": "a" + hashlib.md5(head["url"].encode()).hexdigest()[:10], "auto": 1, "c": cat,
            "ts": max(c["ts"] for c in items), "l": langs, "t": title if len(title) <= 320 else short(title, 320), "s": s[:1200],
            "n": nsrc, "v": vph, "top": top, "gt": max(c.get("gt", 0) for c in items), "m": 85 if strong else 60, "f": 92 if mode == "m" else 80, "q": 75 if strong else 65,
            "kw": short(title, 40), "en": head["title"][:80] if head["lang"] == "en" else "", "keys": [cat, LN[head["lang"]]],
            "hooks": [f"{'ब्रेकिंग' if hot else 'बड़ी ख़बर'}: {sh}", f"{cat} से जुड़ी बड़ी ख़बर — {sh}", f"{sh} — पूरा मामला क्या है?"],
            "facts": facts, "ask": ASK[mode],
            "tags": (TAGS.get(cat, []) + MODE_TAGS[mode])[:8], "thumb": [short(title, 24), cat],
            "fmt": FMT.get(cat, "हेडलाइन + 3 तथ्य वाला टेक्स्ट-रील, स्रोत स्क्रीन पर दिखाएँ"), "risk": risk,
            "src": [[c["type"], c["source"], c["url"], c["lang"], c["title"][:140]] for c in items],
        }))
    return out


def absorb(new, old):
    """पुराने स्वचालित विषय को नए में मिलाओ: id वही रहे (सेव/कतार/लिंक न टूटें), स्रोत जुड़ें, इतिहास बचे।"""
    seen = {s[2] for s in new["src"]}
    extra = [s for s in old.get("src", []) if s[2] not in seen]
    new["n"] = max(outlets([(s[0], s[1]) for s in new["src"] + extra]), old.get("n", 0))
    new["gt"], new["top"] = max(new.get("gt", 0), old.get("gt", 0)), max(new.get("top", 0), old.get("top", 0))
    if old.get("fc"):
        new["fc"] = old["fc"]
    new["src"] = new["src"] + extra
    new["l"] = sorted(set(new["l"]) | {x for x in old.get("l", []) if x in LN}, key=LANGS.index)
    new["v"] = max(new.get("v", 0), old.get("v", 0))
    new["hist"] = old.get("hist") or [[old.get("ts"), old.get("n") or outlets([(s[0], s[1]) for s in old.get("src", [])])]]
    new["id"], new["ts"] = old["id"], max(new["ts"], old.get("ts", ""))
    return growth(new)


def off_topic(it, mode):
    s0 = (it.get("src") or [["", "", "", "hi"]])[0]
    return mode == "m" and not m_cat(it["t"], s0[4] if len(s0) > 4 else "", s0[3])


def uncut(items, cache):
    """पुराने संस्करण में 160 अक्षर पर कटे शीर्षक अनुवाद-कैश से पूरे करो।"""
    for it in items:
        if it.get("auto") and len(it["t"]) == 160:
            it["t"] = next((clean_title(v) for v in cache.values() if len(v) > 160 and clean_title(v).startswith(it["t"].rstrip())), it["t"])


def enrich(items, trends, checks):
    """Google Trends की असली सर्च-संख्या और फ़ैक्ट-चेक का निशान।"""
    texts = {i["id"]: [i["t"]] + [s[4] for s in i["src"] if len(s) > 4] for i in items}
    same = Same([t for ts in texts.values() for t in ts] + [n[0] for t in trends for n in t["news"]] + [c["title"] for c in checks])
    noise = toks("fact check फैक्ट चेक factcheck दावा वायरल claim viral false fake")
    for it in items:
        if not it.get("auto"):
            continue
        tks = [toks(t) for t in texts[it["id"]]]
        best = 0
        for t in trends:
            q = toks(t["q"])
            if (len(q) >= 2 and any(q <= k for k in tks)) or any(same(toks(n[0]), k) for n in t["news"] for k in tks):
                best = max(best, t["n"])
        if best > it.get("gt", 0):
            it["gt"] = best
        for c in checks:
            if any(same(toks(c["title"]) - noise, k) for k in tks):
                it["fc"] = [c["title"], c["source"], c["url"]]
                break
        if it["c"] in ("राष्ट्रीय", "विदेश", "मेरा विषय") and it.get("f") != 92:
            it["c"] = better_cat("राष्ट्रीय", it["t"])
        if "n" in it:
            growth(it)


def merge(old, new, corpus=(), mode="p"):
    keep = {}
    for it in old:
        age = NOW - parse_iso(it.get("ts"))
        limit = dt.timedelta(hours=KEEP_AUTO_H) if it.get("auto") else dt.timedelta(days=KEEP_DAYS)
        if it.get("auto") and (JUNK.search(it.get("t", "")) or all(x[1].lower() in SKIP_SOURCES for x in it.get("src", [])) or off_topic(it, mode) or it.get("src") and all(x[0] == "yt" for x in it["src"]) and yt_junk(it["t"]) or not (readable(it["t"]) or it.get("l") == ["en"])):
            continue
        if it.get("ever") or age < limit:
            keep[it["id"]] = it
    same = Same(list(corpus) + [i["t"] for i in list(keep.values()) + new])
    for it in new:
        urls, tk = {s[2] for s in it["src"]}, toks(it["t"])
        for k, o in list(keep.items()):  # वही ख़बर पहले से है तो उसी विषय में जोड़ो
            if o.get("auto") and (k == it["id"] or urls & {s[2] for s in o.get("src", [])} or same(tk, toks(o["t"]))):
                del keep[k]
                it = absorb(it, o)
                urls |= {s[2] for s in o.get("src", [])}
        keep[it["id"]] = it
    for it in keep.values():
        if it.get("auto"):
            it["src"] = it["src"][:MAX_SRC]
    items = sorted(keep.values(), key=lambda x: x["ts"], reverse=True)
    cur = [i for i in items if not i.get("auto")]
    auto = [i for i in items if i.get("auto")]
    return cur + auto[: max(0, MAX_ITEMS - len(cur))]


def sound(d):
    """लिखने से पहले आख़िरी जाँच: डैशबोर्ड जिस ढाँचे पर टिका है वह पूरा है।"""
    for m in ("p", "m"):
        ids = [i["id"] for i in d[m]]
        assert len(ids) == len(set(ids)), "दोहराए गए id"
        for i in d[m]:
            assert i["t"] and i["src"] and parse_iso(i["ts"]) <= NOW + dt.timedelta(hours=2), i["id"]
            assert all(s[2].startswith("https://") for s in i["src"]), i["id"]


def save(d):
    sound(d)
    tmp = DATA.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DATA)


def tidy(d):
    """हाथ से डाले गए data.json की गड़बड़ियाँ सुधारो, ताकि एक ग़लत विषय सारे अपडेट न रोके।"""
    for m in ("p", "m"):
        out, seen = [], set()
        for it in d.get(m) or []:
            why = ""
            if not isinstance(it, dict) or not it.get("id") or not it.get("t"):
                why = "id या शीर्षक नहीं"
            elif it["id"] in seen:
                why = "दोहराया गया id"
            else:
                src = [list(s) for s in it.get("src") or [] if isinstance(s, (list, tuple)) and len(s) >= 3]
                for s in src:
                    s[2] = re.sub(r"^http://", "https://", str(s[2]).strip())
                it["src"] = [s + ["hi"] if len(s) == 3 else s for s in src if s[2].startswith("https://")]
                if not it["src"]:
                    why = "कोई सही स्रोत-लिंक नहीं"
            if why:
                print(f"  विषय छोड़ा गया ({why}): {str(it)[:100]}", file=sys.stderr)
                continue
            it["ts"] = iso(min(parse_iso(it.get("ts")), NOW))
            seen.add(it["id"])
            out.append(it)
        d[m] = out
    return d


def main():
    prev = tidy(json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {"p": [], "m": []})
    tr = Translator(prev.get("tx", {}))
    trends, checks = google_trends(), fact_checks()
    print(f"Google Trends: {len(trends)} सर्च, फ़ैक्ट-चेक: {len(checks)}")
    videos, prev["yt"] = youtube_all(prev.get("yt") or {})
    got = {m: collect(m, trends, videos.get(m, [])) for m in ("p", "m")}
    health = {"at": iso(NOW), "ok": FEED["ok"], "all": FEED["all"], "gt": len(trends)}
    print(f"फ़ीड: {FEED['ok']}/{FEED['all']} चलीं")
    if FEED["ok"] < 0.4 * FEED["all"]:
        prev["health"] = health
        save(prev)
        print("ज़्यादातर फ़ीड विफल — पुराने विषय जस के तस रखे गए")
        return 0
    changed = False
    for mode in ("p", "m"):
        cands = got[mode]
        tr.budget = MAX_TRANSLATE // 2   # दोनों अकाउंट को बराबर अनुवाद
        print(f"[{mode}] {len(cands)} ख़बरें, {len({c['lang'] for c in cands})} भाषाएँ")
        new = build(mode, verify(pick(clusters_of(cands)), cands), tr) if cands else []
        merged = merge(prev.get(mode, []), new, tr.cache.values(), mode)
        uncut(merged, tr.cache)
        enrich(merged, trends, checks)
        if json.dumps(merged, sort_keys=True, ensure_ascii=False) != json.dumps(prev.get(mode, []), sort_keys=True, ensure_ascii=False):
            changed = True
        prev[mode] = merged
        print(f"[{mode}] {len(new)} नए/ताज़ा विषय; 3+ प्रकाशन: {sum(i.get('n', 0) >= 3 for i in merged)}; सर्च-मेल: {sum(bool(i.get('gt')) for i in merged)}; फ़ैक्ट-चेक: {sum('fc' in i for i in merged)}")
        for i in new[:12]:
            print(f"    {i['n']:>2} · {i['c']} · {i['t'][:90]}")
    prev["tx"] = dict(list(tr.cache.items())[-1500:])
    prev["gt"] = trends or prev.get("gt", [])
    prev["health"] = health
    prev.pop("new", None)
    if changed or not prev.get("scan"):
        prev["scan"] = iso(NOW)
    prev.pop("h", None)
    save(prev)
    print("बदलाव सहेजे:" if changed else "कोई नई ख़बर नहीं", prev.get("scan"), f"(नए अनुवाद: {tr.used})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
