#!/usr/bin/env python3
"""प्रकाशन से पहले (GitHub Actions में): python3 scripts/stamp.py _site

1. data.json से अनुवाद-कैश (tx) हटाता है — साइट को उसकी ज़रूरत नहीं, और हर जाँच का डेटा आधे से कम रह जाता है।
2. ऐप-कोड की छाप index.html और data.json के "app" में लिखता है। सिर्फ़ ट्रेंड बदलने पर छाप नहीं बदलती;
   कोड बदलने पर इंस्टॉल ऐप को इसी से पता चलता है कि नया संस्करण आया है।
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT, SITE = Path(__file__).resolve().parent.parent, Path(sys.argv[1])
h = hashlib.sha256()
for name in ("index.html", "poster.js", "sw.js", "manifest.webmanifest"):
    h.update((SITE / name).read_bytes())
app = h.hexdigest()[:12]

page = (SITE / "index.html").read_text(encoding="utf-8")
mark = '<meta name="app-version" content="dev">'
if page.count(mark) != 1:
    sys.exit("index.html में app-version नहीं मिला")
(SITE / "index.html").write_text(page.replace(mark, mark.replace("dev", app)), encoding="utf-8")

d = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))
d.pop("tx", None)
d["app"] = app
(SITE / "data.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print("संस्करण:", app)
