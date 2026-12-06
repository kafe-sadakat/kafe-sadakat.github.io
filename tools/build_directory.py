#!/usr/bin/env python3
"""
Mührüm merkezi işletme dizini üreticisi.

`isletmeler.json` içindeki her işletme sunucusunun herkese açık `GET {url}/api/public-info` (ad, konum, logo, kapak)
ve anonim `GET {url}/api/home-data` (menü + aktif kampanyalar, görselleriyle) yanıtlarını okur ve mobil
uygulamanın `DirectoryCafe` biçiminde `dizin.json` yazar (GitHub Pages: https://kafe-sadakat.github.io/dizin.json).
Mobil uygulama bu dosyayı derleme ortamındaki `APP_DIRECTORY_URL` ile okur (cafe-loyalty-mobile/src/services/
cafeDirectory.ts `fetchRemoteDirectory`). Sunucu tarafı: cafe-loyalty-template/docs/LOCATION.md.

Kullanım:  python tools/build_directory.py            (dizin.json'u günceller; değişiklik yoksa dosyaya dokunmaz)
           python tools/build_directory.py --check    (yazmaz; değişecekse çıkış kodu 1)

Kurallar:
- Yalnızca https adresleri. Sunucudan gelen her alan doğrulanır, uzunluğu kısılır (işletme sunucusu dizine istediği
  metni / adresi sokamaz). Logo, kapak, ürün ve kampanya görselleri yalnızca işletmenin kendi alan adındaysa alınır;
  kampanyaların dış bağlantısı (`action_url`) dizine taşınmaz. Ürün / kampanya sayısı sınırlıdır.
- Menü alınamazsa (eski sunucu, geçici hata) önceki dizindeki menü ve kampanyalar korunur.
- Bir sunucuya ulaşılamazsa önceki dizindeki kaydı korunur (`staleSince` ile); 14 günden uzun süredir ulaşılamayan
  kayıt düşer. Böylece kısa kesintide işletme dizinden kaybolmaz.
- Yalnızca Python standart kitaplığı; dış bağımlılık yok.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "isletmeler.json"
OUTPUT = ROOT / "dizin.json"

TIMEOUT = 12
MAX_BYTES = 64 * 1024
MAX_HOME_BYTES = 512 * 1024   # home-data menü + KVKK metni içerir
MAX_PRODUCTS = 120
MAX_CAMPAIGNS = 10
STALE_DROP_DAYS = 14
USER_AGENT = "MuhrumDirectoryBot/1.0 (+https://kafe-sadakat.github.io/)"

SECTOR_LABELS = {"food_coffee": "Yeme-içme", "local_shop": "Bakım & esnaf", "": "İşletme"}
LAT_RANGE = (35.8, 42.2)
LNG_RANGE = (25.6, 44.9)
HEX_RE = re.compile(r"^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
DEFAULT_ACCENT = "#5B2EFF"


def clean_text(value, limit: int) -> str:
    return " ".join(CTRL_RE.sub(" ", str(value or "")).split())[:limit]


def normalize_https(url: str) -> str | None:
    """Mobil `normalizeServerUrl` ile aynı biçim: https, küçük harf host, varsayılan port yok, sonda / yok."""
    try:
        u = urllib.parse.urlsplit(str(url or "").strip())
        port = u.port
    except ValueError:
        return None
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.query or u.fragment:
        return None
    host = u.hostname.lower()
    port_s = f":{port}" if port and port != 443 else ""
    path = re.sub(r"/{2,}", "/", u.path or "").rstrip("/")
    path = re.sub(r"/api(/home-data)?$", "", path, flags=re.I).rstrip("/")
    return f"https://{host}{port_s}{path}"


def cafe_id(server_url: str) -> str:
    slug = re.sub(r"[^a-z0-9._-]+", "_", server_url.split("://", 1)[-1].lower()).strip("_")[:40]
    return f"dir_{slug}"


def _get_json(url: str, max_bytes: int) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as res:  # noqa: S310 (yalnız https, normalize_https)
        if res.status != 200:
            raise ValueError(f"HTTP {res.status}")
        body = res.read(max_bytes + 1)
    if len(body) > max_bytes:
        raise ValueError("yanıt çok büyük")
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("geçersiz yanıt")
    return data


def fetch_public_info(server_url: str) -> dict:
    data = _get_json(server_url + "/api/public-info", MAX_BYTES)
    if data.get("status") != "success":
        raise ValueError("geçersiz yanıt")
    return data


def fetch_menu(server_url: str) -> dict:
    """Anonim home-data (çerezsiz; müşteri oluşturmaz): yalnız products / campaigns / menu_note kullanılır."""
    data = _get_json(server_url + "/api/home-data", MAX_HOME_BYTES)
    if not isinstance(data.get("products"), list) or not isinstance(data.get("campaigns"), list):
        raise ValueError("menü yok")
    return data


def _coord(value, rng) -> float | None:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return round(num, 6) if rng[0] <= num <= rng[1] else None


def _same_host_https(url: str, server_url: str) -> bool:
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    return u.scheme == "https" and (u.hostname or "").lower() == (urllib.parse.urlsplit(server_url).hostname or "")


def asset_url(value, server_url: str) -> str | None:
    """Görsel adresi: göreli yol (`static/uploads/x.jpg`) → mutlak; mutlaksa yalnız işletmenin kendi alan adı."""
    raw = clean_text(value, 300)
    if not raw:
        return None
    if "://" in raw or raw.startswith("//"):
        return raw if _same_host_https(raw, server_url) else None
    rel = raw.lstrip("/")
    if rel.startswith("k/"):
        rel = rel[2:]
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", rel) or ".." in rel:
        return None
    return f"{server_url}/{rel}"


def _num(value, lo: float, hi: float) -> float | None:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return round(num, 2) if lo <= num <= hi else None


def _int(value, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def to_products(raw: list, server_url: str) -> list:
    out = []
    for p in raw:
        if not isinstance(p, dict) or not clean_text(p.get("name"), 80):
            continue
        out.append({
            "id": _int(p.get("id"), 0, 10**9, len(out) + 1),
            "name": clean_text(p.get("name"), 80),
            "description": clean_text(p.get("description"), 300) or None,
            "price": _num(p.get("price"), 0, 1_000_000),
            "category": clean_text(p.get("category"), 40) or None,
            "image_url": asset_url(p.get("image_url"), server_url),
            "is_new": bool(p.get("is_new")),
            "discount_price": _num(p.get("discount_price"), 0, 1_000_000),
            "discount_label": clean_text(p.get("discount_label"), 40) or None,
        })
        if len(out) >= MAX_PRODUCTS:
            break
    return out


def to_campaigns(raw: list, server_url: str) -> list:
    out = []
    for c in raw:
        if not isinstance(c, dict) or not clean_text(c.get("title"), 120) or not c.get("active", True):
            continue
        out.append({
            "id": _int(c.get("id"), 0, 10**9, len(out) + 1),
            "title": clean_text(c.get("title"), 120),
            "description": clean_text(c.get("description"), 600) or None,
            "image_url": asset_url(c.get("image_url"), server_url),
            "badge": clean_text(c.get("badge"), 20) or None,
            "active": True,
            "created_at": clean_text(c.get("created_at"), 40) or None,
            "reward_stamps": _int(c.get("reward_stamps"), 0, 30, 0),
            "action_url": None,
            "action_label": None,
        })
        if len(out) >= MAX_CAMPAIGNS:
            break
    return out


def to_directory_cafe(server_url: str, info: dict, entry: dict, menu: dict | None = None) -> dict:
    """public-info → mobil DirectoryCafe. Tüm alanlar doğrulanır."""
    name = clean_text(info.get("business_name"), 60) or "İşletme"
    sector = info.get("sector") if info.get("sector") in ("food_coffee", "local_shop") else ""
    loc = info.get("location") if isinstance(info.get("location"), dict) else {}
    city = clean_text(loc.get("city"), 40)
    district = clean_text(loc.get("district"), 40)
    address = clean_text(loc.get("address"), 200)
    lat = _coord(loc.get("lat"), LAT_RANGE)
    lng = _coord(loc.get("lng"), LNG_RANGE)
    located = lat is not None and lng is not None
    accent = str(info.get("accent_color") or "").strip()
    accent = accent if HEX_RE.match(accent) else DEFAULT_ACCENT
    try:
        stamp_target = max(1, min(30, int(info.get("stamp_target") or 5)))
    except (TypeError, ValueError):
        stamp_target = 5
    logo = clean_text(info.get("logo_url"), 300)
    if not (logo and _same_host_https(logo, server_url)):
        logo = ""
    cover = asset_url(info.get("cover_url"), server_url) or ""
    supports_nfc = info.get("supports_nfc") is True
    menu = menu or {}
    return {
        "id": cafe_id(server_url),
        "name": name,
        "sector": sector or "any",
        "categoryLabel": SECTOR_LABELS[sector],
        "district": district,
        "city": city,
        "address": address,
        "latitude": lat if located else 0,
        "longitude": lng if located else 0,
        "locationKnown": located,
        "distanceKm": 0,
        "distanceLabel": "",
        "isOpen": None,
        "isFeatured": bool(entry.get("featured")),
        "isNew": False,
        "openHours": "",
        "accentColor": accent,
        "logoUrl": logo,
        "coverUrl": cover,
        "stampTarget": stamp_target,
        "rewardName": clean_text(info.get("reward_name"), 80) or "Ödül",
        "supportsNfc": supports_nfc,
        "amenities": {"wifi": False, "work": False, "garden": False, "parking": False, "vegan": False, "meeting": False},
        "tags": ["QR", "NFC"] if supports_nfc else ["QR"],
        "serverUrl": server_url,
        "products": to_products(menu.get("products") or [], server_url),
        "campaigns": to_campaigns(menu.get("campaigns") or [], server_url),
        "menuNote": clean_text(menu.get("menu_note"), 300) or None,
    }


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def build(now: datetime, fetch=fetch_public_info, source_path: Path = SOURCE, output_path: Path = OUTPUT,
          fetch_menu_fn=fetch_menu):
    source = load_json(source_path, {"isletmeler": []})
    prev_cafes = (load_json(output_path, {}) or {}).get("cafes", [])
    previous = {c.get("serverUrl"): c for c in prev_cafes if isinstance(c, dict)}
    cafes, log, seen = [], [], set()
    for entry in source.get("isletmeler", []):
        if not isinstance(entry, dict) or entry.get("aktif") is False:
            continue
        server_url = normalize_https(entry.get("url", ""))
        if not server_url or server_url in seen:
            log.append(f"atlandı (geçersiz / yinelenen adres): {entry.get('url')!r}")
            continue
        seen.add(server_url)
        try:
            info = fetch(server_url)
            old = previous.get(server_url) or {}
            try:
                menu = fetch_menu_fn(server_url)
                menu_note = ""
            except (urllib.error.URLError, OSError, ValueError, TimeoutError) as exc:
                # Menü alınamadı: önceki dizindeki menü / kampanyalar korunur (zaten doğrulanmış veridir)
                menu = None
                menu_note = f" (menü alınamadı, önceki korundu: {exc})"
            cafe = to_directory_cafe(server_url, info, entry, menu)
            if menu is None:
                cafe.update({k: old.get(k, cafe[k]) for k in ("products", "campaigns", "menuNote")})
            log.append(f"ok  {server_url}  {cafe['name']} — {cafe['district']}, {cafe['city']} · "
                       f"{len(cafe['products'])} ürün, {len(cafe['campaigns'])} kampanya{menu_note}")
        except (urllib.error.URLError, OSError, ValueError, TimeoutError) as exc:
            old = previous.get(server_url)
            stale_since = (old or {}).get("staleSince") or now.date().isoformat()
            if old and now.date() - datetime.fromisoformat(stale_since).date() <= timedelta(days=STALE_DROP_DAYS):
                cafe = {**old, "staleSince": stale_since}
                log.append(f"ESKİ KAYIT KORUNDU ({stale_since}'den beri ulaşılamıyor) {server_url}: {exc}")
            else:
                log.append(f"HATA, dizine alınmadı {server_url}: {exc}")
                continue
        cafes.append(cafe)
    cafes.sort(key=lambda c: (c["city"] or "~", c["district"] or "~", c["name"].lower()))
    return {"version": 1, "cafes": cafes}, log


def main() -> int:
    parser = argparse.ArgumentParser(description="Mührüm merkezi işletme dizini üreticisi")
    parser.add_argument("--check", action="store_true", help="yazma; değişiklik varsa 1 ile çık")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    data, log = build(now)
    print("\n".join(log) or "isletmeler.json boş: dizin boş.")
    old = load_json(OUTPUT, None)
    if isinstance(old, dict) and {k: v for k, v in old.items() if k != "generated_at"} == data:
        print("dizin.json değişmedi.")
        return 0
    if args.check:
        print("dizin.json değişecek.")
        return 1
    out = {"generated_at": now.replace(microsecond=0).isoformat(), **data}
    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"dizin.json yazıldı: {len(out['cafes'])} işletme.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
