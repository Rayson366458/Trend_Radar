"""LAB: sample pictures from inspiration sources - Huaban (its public search JSON),
Pinterest (SerpApi's Pinterest engine, 1 search), Shopify shops' public search (momoparty).
Writes a contact sheet per source."""
import io
import json
import os
import time
from pathlib import Path
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw

OUT = Path("ci_out")
OUT.mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36", "Accept-Language": "en-SG,en;q=0.9,zh;q=0.8"}
rep = {}


def sheet(items, name, side=150, cols=8):
    ims = []
    for it in items[:40]:
        try:
            r = requests.get(it["img"], headers={**UA, "Referer": it.get("referer", "")}, timeout=20)
            im = Image.open(io.BytesIO(r.content)).convert("RGB")
            im.thumbnail((side, side))
            ims.append((im, it.get("label", "")[:22]))
        except Exception:
            pass
        time.sleep(0.2)
    if not ims:
        return 0
    s = Image.new("RGB", (cols * side, ((len(ims) + cols - 1) // cols) * (side + 14)), "white")
    d = ImageDraw.Draw(s)
    for i, (im, lab) in enumerate(ims):
        x, y = (i % cols) * side, (i // cols) * (side + 14)
        s.paste(im, (x, y + 14))
        d.text((x + 2, y), lab, fill="blue")
    s.save(OUT / f"{name}.jpg", quality=85)
    return len(ims)


# --- Huaban
for q in ["沐浴礼盒", "个护包装设计", "洗护礼盒 包装"]:
    try:
        r = requests.get(f"https://huaban.com/v3/search/file?text={quote(q)}&sort=all&limit=40&page=1",
                         headers=UA, timeout=25)
        data = r.json()
        pins = data.get("pins", [])
        if pins:
            rep.setdefault("huaban_keys", sorted(pins[0].keys()))
            rep.setdefault("huaban_example", {k: pins[0].get(k) for k in ("raw_text", "created_at", "link", "source",
                                                                           "board_id", "pin_id", "orig_source")})
        items = [{"img": f"https://gd-hbimg.huaban.com/{p['file']['key']}_fw658webp",
                  "label": time.strftime("%Y-%m", time.gmtime(p.get("created_at", 0))) + " " + str(p.get("raw_text", ""))[:12],
                  "referer": "https://huaban.com/"} for p in pins if p.get("file", {}).get("key")]
        n = sheet(items, f"huaban_{len(rep)}")
        rep[f"huaban/{q}"] = {"total": data.get("total"), "pins": len(pins), "sheet_images": n,
                              "dates": [time.strftime("%Y-%m-%d", time.gmtime(p.get("created_at", 0))) for p in pins[:10]]}
    except Exception as e:
        rep[f"huaban/{q}"] = {"error": repr(e)[:200]}
    print(q, rep[f"huaban/{q}"], flush=True)
    time.sleep(3)

# --- Pinterest via SerpApi (1 search)
key = os.environ.get("SERPAPI_KEY")
if key:
    try:
        r = requests.get("https://serpapi.com/search.json", params={"engine": "pinterest", "q": "bath gift set packaging",
                                                                   "api_key": key}, timeout=60)
        d = r.json()
        res = d.get("pins_results") or d.get("organic_results") or d.get("results") or []
        rep["pinterest_top_keys"] = sorted(d.keys())
        rep["pinterest_example"] = res[0] if res else d.get("error")
        items = []
        for p in res:
            img = (p.get("image") or {}).get("original") if isinstance(p.get("image"), dict) else p.get("image") \
                or p.get("thumbnail") or p.get("original")
            if img:
                items.append({"img": img, "label": str(p.get("title", ""))[:22]})
        rep["pinterest"] = {"n": len(res), "sheet_images": sheet(items, "pinterest")}
    except Exception as e:
        rep["pinterest"] = {"error": repr(e)[:200]}
    print("pinterest", rep.get("pinterest"), json.dumps(rep.get("pinterest_example"), default=str)[:800], flush=True)

# --- Shopify shop search (momoparty, curiousdisplay)
for shop in ("https://www.momoparty.com", "https://curiousdisplay.com"):
    try:
        r = requests.get(f"{shop}/search/suggest.json?q={quote('bath gift')}&resources[type]=product&resources[limit]=10",
                         headers=UA, timeout=20)
        prods = r.json().get("resources", {}).get("results", {}).get("products", [])
        r2 = requests.get(f"{shop}/products.json?limit=40", headers=UA, timeout=20)
        allp = r2.json().get("products", []) if r2.ok else []
        items = [{"img": p["images"][0]["src"], "label": p.get("title", "")} for p in allp if p.get("images")]
        rep[shop] = {"suggest_status": r.status_code, "suggest_products": [p.get("title") for p in prods][:8],
                     "products_json": len(allp), "sheet_images": sheet(items, "shop_" + shop.split("//")[1].split(".")[-2])}
    except Exception as e:
        rep[shop] = {"error": repr(e)[:200]}
    print(shop, rep[shop], flush=True)

(OUT / "inspiration.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False, default=str))
