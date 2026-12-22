#!/usr/bin/env python3
"""
Mührüm merkezi işletme dizini üreticisi.

`isletmeler.json` içindeki her işletme sunucusunun herkese açık `GET {url}/api/public-info` yanıtını okur ve mobil
uygulamanın `DirectoryCafe` biçiminde `dizin.json` yazar (GitHub Pages: https://kafe-sadakat.github.io/dizin.json).
Mobil uygulama bu dosyayı derleme ortamındaki `APP_DIRECTORY_URL` ile okur (cafe-loyalty-mobile/src/services/
cafeDirectory.ts `fetchRemoteDirectory`). Sunucu tarafı: cafe-loyalty-template/docs/LOCATION.md.

Kullanım:  python tools/build_directory.py            (dizin.json'u günceller; değişiklik yoksa dosyaya dokunmaz)
           python tools/build_directory.py --check    (yazmaz; değişecekse çıkış kodu 1)

Kurallar:
- Yalnızca https adresleri. Sunucudan gelen her alan doğrulanır, uzunluğu kısılır (işletme sunucusu dizine istediği
  metni / adresi sokamaz). Logo yalnızca işletmenin kendi alan adındaysa alınır.
- Bir sunucuya ulaşılamazsa önceki dizindeki kaydı korunur (`staleSince` ile); 14 günden uzun süredir ulaşılamayan
  kayıt düşer. Böylece kısa kesintide işletme dizinden kaybolmaz.
- Çalışma saatleri `hours` olarak taşınır; `isOpen` hep None kalır. Dizin günde bir üretildiği için açık / kapalı
  durumu uygulamada, telefonda hesaplanır.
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
STALE_DROP_DAYS = 14
USER_AGENT = "MuhrumDirectoryBot/1.0 (+https://kafe-sadakat.github.io/)"

SECTOR_LABELS = {"food_coffee": "Yeme-içme", "local_shop": "Bakım & esnaf", "": "İşletme"}
# cafe-loyalty-template/app/services/venue_profile.py ile aynı liste: anahtar → (sektör, ad).
CATEGORIES = {
    "coffee": ("food_coffee", "Kahve"),
    "tea": ("food_coffee", "Çay evi"),
    "dessert": ("food_coffee", "Tatlı"),
    "bakery": ("food_coffee", "Fırın"),
    "ice_cream": ("food_coffee", "Dondurma"),
    "breakfast": ("food_coffee", "Kahvaltı"),
    "fast_food": ("food_coffee", "Burger & pizza"),
    "restaurant": ("food_coffee", "Restoran"),
    "barber": ("local_shop", "Berber"),
    "hairdresser": ("local_shop", "Kuaför"),
    "beauty": ("local_shop", "Güzellik"),
    "pet_care": ("local_shop", "Evcil hayvan"),
    "car_wash": ("local_shop", "Oto yıkama"),
    "dry_cleaning": ("local_shop", "Kuru temizleme"),
    "tailor": ("local_shop", "Terzi"),
    "florist": ("local_shop", "Çiçekçi"),
}
AMENITIES = ("wifi", "work", "garden", "parking", "vegan", "meeting")
TIME_RE = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
LAT_RANGE = (35.8, 42.2)
LNG_RANGE = (25.6, 44.9)
HEX_RE = re.compile(r"^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
DEFAULT_ACCENT = "#5B2EFF"


def clean_text(value, limit: int) -> str:
    return " ".join(CTRL_RE.sub(" ", str(value or "")).split())[:limit]


def to_hours(raw) -> list | None:
    """Pazartesiden başlayan 7 gün: {"open", "close"} ya da None (kapalı). Biçim bozuksa hiç taşınmaz."""
    if not isinstance(raw, list) or len(raw) != 7:
        return None
    days = []
    for day in raw:
        if day is None:
            days.append(None)
            continue
        times = [day.get("open"), day.get("close")] if isinstance(day, dict) else []
        if len(times) != 2 or not all(isinstance(t, str) and TIME_RE.fullmatch(t) for t in times):
            return None
        days.append({"open": times[0], "close": times[1]})
    return days if any(days) else None


def to_category(raw, sector: str) -> str:
    """Tanınmayan ya da sektörle çelişen kategori alınmaz (sektör adı gösterilir)."""
    key = raw if isinstance(raw, str) and raw in CATEGORIES else ""
    return key if key and sector in ("", CATEGORIES[key][0]) else ""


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


def fetch_public_info(server_url: str) -> dict:
    req = urllib.request.Request(
        server_url + "/api/public-info", headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as res:  # noqa: S310 (yalnız https, normalize_https)
        if res.status != 200:
            raise ValueError(f"HTTP {res.status}")
        body = res.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("yanıt çok büyük")
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict) or data.get("status") != "success":
        raise ValueError("geçersiz yanıt")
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


def to_directory_cafe(server_url: str, info: dict, entry: dict) -> dict:
    """public-info → mobil DirectoryCafe. Tüm alanlar doğrulanır."""
    name = clean_text(info.get("business_name"), 60) or "İşletme"
    sector = info.get("sector") if info.get("sector") in ("food_coffee", "local_shop") else ""
    category = to_category(info.get("category"), sector)
    amenities = info.get("amenities") if isinstance(info.get("amenities"), dict) else {}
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
    supports_nfc = info.get("supports_nfc") is True
    return {
        "id": cafe_id(server_url),
        "name": name,
        "sector": sector or "any",
        "category": category,
        "categoryLabel": CATEGORIES[category][1] if category else SECTOR_LABELS[sector],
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
        "hours": to_hours(info.get("hours")),
        "accentColor": accent,
        "logoUrl": logo,
        "stampTarget": stamp_target,
        "rewardName": clean_text(info.get("reward_name"), 80) or "Ödül",
        "supportsNfc": supports_nfc,
        "amenities": {key: amenities.get(key) is True for key in AMENITIES},
        "tags": ["QR", "NFC"] if supports_nfc else ["QR"],
        "serverUrl": server_url,
        "products": [],
        "campaigns": [],
        "menuNote": None,
    }


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def build(now: datetime, fetch=fetch_public_info, source_path: Path = SOURCE, output_path: Path = OUTPUT):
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
            cafe = to_directory_cafe(server_url, fetch(server_url), entry)
            log.append(f"ok  {server_url}  {cafe['name']} — {cafe['district']}, {cafe['city']}")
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
