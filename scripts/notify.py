#!/usr/bin/env python3
"""
वेब पुश: साइट प्रकाशित होते ही नए विषयों की सूचना — ऐप बंद हो तब भी।

हर डिवाइस का एक “डिवाइस कोड” GitHub Secret PUSH_1 … PUSH_6 में रहता है (डैशबोर्ड → सेटिंग → सूचना से मिलता है)।
कोड में उस डिवाइस का पुश-पता और उसी की अपनी चाबी है; लॉग में सिर्फ़ नतीजा लिखा जाता है, कोड कभी नहीं।
"""
import base64
import json
import os
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data.json"
CONTACT = "https://themooknayak101-debug.github.io"   # पुश-सेवा के लिए पहचान; लाइब्रेरी पथ वाला पता नहीं मानती
LIMIT = 2900   # एन्क्रिप्शन के बाद भी 4 KB के भीतर रहे


def message(d, test=False):
    new = d.get("new") or {}
    items = [(m, i) for m in ("p", "m") for i in d.get(m, []) if i["id"] in set(new.get(m, []))]
    msg = {"at": new.get("at"), "p": len(new.get("p", [])), "m": len(new.get("m", [])), "i": []}
    if test:
        msg["test"] = 1
    # पहले ज़्यादा प्रकाशनों वाली ख़बर; दोनों अकाउंट बारी-बारी
    rank = {m: sorted((i for k, i in items if k == m), key=lambda i: (-i.get("n", 1), -i.get("e", 0))) for m in ("p", "m")}
    for k in range(max(map(len, rank.values()))):
        for m in ("p", "m"):
            if k < len(rank[m]):
                i = rank[m][k]
                msg["i"].append({"id": i["id"], "m": m, "c": i["c"], "t": i["t"][:100]})
                if len(json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode()) > LIMIT:
                    msg["i"].pop()
                    return msg
    return msg


def main():
    from pywebpush import WebPushException, webpush
    test = os.getenv("TR_TEST") == "1"
    msg = message(json.loads(DATA.read_text(encoding="utf-8")), test)
    if not msg["i"] and not test:
        print("कोई नया विषय नहीं — सूचना नहीं भेजी")
        return 0
    body = json.dumps(msg, ensure_ascii=False, separators=(",", ":"))
    for n in range(1, 7):
        code = "".join(os.getenv(f"PUSH_{n}", "").split())
        if not code:
            continue
        try:
            dev = json.loads(base64.urlsafe_b64decode(code + "=" * (-len(code) % 4)))
            sub, key = dev["s"], dev["d"]
        except Exception:
            print(f"PUSH_{n}: कोड अधूरा या ग़लत है — डैशबोर्ड से दोबारा कॉपी करके डालें")
            continue
        try:
            webpush(sub, body, vapid_private_key=key, vapid_claims={"sub": CONTACT}, ttl=6 * 3600,
                    headers={"Urgency": "high", "Topic": "trends"}, timeout=20)
            print(f"PUSH_{n}: भेजी ({msg['p'] + msg['m']} नए विषय)")
        except WebPushException as e:
            st = e.response.status_code if e.response is not None else "?"
            print(f"PUSH_{n}: " + ("यह डिवाइस अब जुड़ा नहीं है — डैशबोर्ड से नया कोड बनाकर डालें" if st in (404, 410) else f"नहीं भेजी जा सकी (HTTP {st})"))
        except Exception as e:
            print(f"PUSH_{n}: नहीं भेजी जा सकी ({type(e).__name__})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
