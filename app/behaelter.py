"""Die Dosen im Vorrat: aus Produktfotos werden Masse, Farben und ein Etikett fuer die 3D-Ansicht.

Ablauf einer Suche: ki.search() -> Shop-Seiten abrufen -> Fotos laden -> ki.look_at() -> build().
Mit eigenem Foto entfaellt der erste Teil. Ergebnis: eine Zeile in containers, gezeichnet in static/pillen.js.
"""
from __future__ import annotations

import html
import io
import ipaddress
import json
import logging
import math
import re
import socket
import threading
from urllib.parse import urljoin, urlsplit

import httpx
import numpy as np
from PIL import Image, ImageOps

from . import db, ki

log = logging.getLogger("supbot.behaelter")

PAGE_MAX = 4 * 1024 * 1024
PHOTO_MAX = 12 * 1024 * 1024
PIXELS_MAX = 40_000_000
PHOTOS = 6            # so viele Fotos sieht Claude hoechstens
PHOTO_EDGE = 2200     # laengste Kante, aus der das Etikett geschnitten wird
SENT_EDGE = 1400      # so gross sieht Claude die Fotos; darunter verkleinert die API nicht selbst
FRONT_ANGLE = 72      # Grad: so weit um die Dose herum ist das Etikett auf einem Frontfoto brauchbar
AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140 Safari/537.36"
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")

_jobs: dict[int, dict] = {}      # laufende und gescheiterte Suchen; Fertiges steht in containers
_lock = threading.Lock()
_slots = threading.Semaphore(2)


# --------------------------------------------------------------------------
# Abrufen: Adressen kommen aus dem Netz, also nur oeffentliche https-Ziele
# --------------------------------------------------------------------------
def _public_ip(host: str) -> str:
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except OSError as err:
        raise ValueError(f"{host} nicht gefunden") from err
    if not found or not all(ipaddress.ip_address(ip).is_global for ip in found):
        raise ValueError(f"{host} ist keine öffentliche Adresse")
    return sorted(found, key=lambda ip: ":" in ip)[0]


def fetch(url: str, limit: int) -> tuple[bytes, str]:
    """(Inhalt, endgueltige Adresse). Prueft jede Weiterleitung und verbindet genau mit der geprueften IP."""
    for _ in range(4):
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.port not in (None, 443) or parts.username:
            raise ValueError("nur https")
        ip = _public_ip(parts.hostname)
        target = httpx.URL(url).copy_with(host=ip)
        with httpx.Client(timeout=15, trust_env=False) as client, client.stream(
            "GET", target, headers={"Host": parts.hostname, "User-Agent": AGENT, "Accept-Language": "de-DE,de;q=0.9"},
            extensions={"sni_hostname": parts.hostname},
        ) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers.get("location", ""))
                continue
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_bytes():
                data += chunk
                if len(data) > limit:
                    raise ValueError("zu groß")
            return bytes(data), url
    raise ValueError("zu viele Weiterleitungen")


def photo_urls(page: str, base: str, words: list[str]) -> list[str]:
    """Kandidaten fuer Produktfotos: erst die Produktdaten (JSON-LD), dann passende Bilder, dann og:image."""
    urls: list[str] = []

    def walk(node, product=False):
        if isinstance(node, list):
            for item in node:
                walk(item, product)
        elif isinstance(node, dict):
            product = "Product" in str(node.get("@type", ""))
            if product:
                images = node.get("image")
                for image in images if isinstance(images, list) else [images]:
                    urls.append(image.get("url") or image.get("contentUrl") if isinstance(image, dict) else image)
            for value in node.values():
                if isinstance(value, (dict, list)):
                    walk(value)

    for block in re.findall(r"(?is)<script[^>]*application/ld\+json[^>]*>(.*?)</script>", page):
        try:
            walk(json.loads(block))
        except ValueError:
            continue
    for tag in re.findall(r"(?is)<img\b[^>]*>", page):
        fields = {k.lower(): html.unescape(v) for k, v in re.findall(r'(?s)([\w-]+)="([^"]*)"', tag)}
        if any(word in fields.get("alt", "").lower() for word in words):
            urls.append(fields.get("data-src") or fields.get("src"))
    for tag in re.findall(r"(?is)<meta\b[^>]*og:image[^>]*>", page):
        urls += re.findall(r'content="([^"]+)"', tag)

    out, seen = [], set()
    for url in urls:
        if not isinstance(url, str) or url.startswith("data:"):
            continue
        url = urljoin(base, html.unescape(url).strip())
        name = urlsplit(url).path.rsplit("/", 1)[-1]   # dasselbe Bild in mehreren Groessen nur einmal
        if name.lower().endswith((".svg", ".gif")) or name in seen:
            continue
        seen.add(name)
        out.append(url)
    return out


def open_photo(data: bytes) -> Image.Image:
    """Bild pruefen, drehen, auf weissen Grund legen und auf PHOTO_EDGE verkleinern."""
    try:
        image = Image.open(io.BytesIO(data))
        if image.width * image.height > PIXELS_MAX:
            raise ValueError("zu viele Pixel")
        image = ImageOps.exif_transpose(image)
        if image.mode in ("RGBA", "LA", "P"):
            image = image.convert("RGBA")
            ground = Image.new("RGBA", image.size, "white")
            image = Image.alpha_composite(ground, image)
        image = image.convert("RGB")
    except (OSError, SyntaxError, Image.DecompressionBombError) as err:
        raise ValueError("kein lesbares Bild") from err
    image.thumbnail((PHOTO_EDGE, PHOTO_EDGE), Image.Resampling.LANCZOS)
    return image


def _jpeg(image: Image.Image, quality: int = 88) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality, optimize=True)
    return out.getvalue()


def _collect(pages: list[str], words: list[str]) -> list[Image.Image]:
    photos: list[Image.Image] = []
    for page_url in pages[:4]:
        try:
            page, base = fetch(page_url, PAGE_MAX)
        except (ValueError, httpx.HTTPError, httpx.InvalidURL) as err:
            log.info("Seite übersprungen (%s): %s", urlsplit(page_url).hostname, err)
            continue
        for url in photo_urls(page.decode("utf-8", "replace"), base, words)[:5]:
            try:
                photo = open_photo(fetch(url, PHOTO_MAX)[0])
            except (ValueError, httpx.HTTPError, httpx.InvalidURL):
                continue
            if min(photo.size) >= 300:
                photos.append(photo)
            if len(photos) >= PHOTOS:
                return photos
    return photos


# --------------------------------------------------------------------------
# Aus Claudes Antwort die Dose bauen
# --------------------------------------------------------------------------
def _sent(image: Image.Image) -> bytes:
    small = image.copy()
    small.thumbnail((SENT_EDGE, SENT_EDGE), Image.Resampling.LANCZOS)
    return _jpeg(small, 85)


def _box(raw: dict, image: Image.Image) -> tuple[int, int, int, int] | None:
    """Rechteck aus Claudes Pixeln (SENT_EDGE) in Pixel des grossen Fotos umrechnen."""
    scale = max(1.0, max(image.size) / SENT_EDGE)
    x1, x2 = sorted(min(max(round(raw[k] * scale), 0), image.width) for k in ("x1", "x2"))
    y1, y2 = sorted(min(max(round(raw[k] * scale), 0), image.height) for k in ("y1", "y2"))
    return (x1, y1, x2, y2) if x2 - x1 >= 40 and y2 - y1 >= 20 else None


def _clamp(value: float, low: float, high: float) -> float:
    return round(min(high, max(low, value)), 4)


def unroll(image: Image.Image, container: tuple, label: tuple) -> Image.Image:
    """Frontfoto auf den Zylindermantel abwickeln: gleiche Winkel werden gleich breit."""
    centre, radius = (container[0] + container[2]) / 2, (container[2] - container[0]) / 2
    top, bottom = label[1], label[3]
    width = int(min(1400, max(400, radius * 2 * math.radians(FRONT_ANGLE) * 1.3)))
    angles = np.radians(np.linspace(-FRONT_ANGLE, FRONT_ANGLE, width))
    columns = np.clip(centre + radius * np.sin(angles), 0, image.width - 1.001)
    left = columns.astype(int)
    share = (columns - left)[None, :, None]
    pixels = np.asarray(image, dtype=np.float32)[top:bottom]
    flat = pixels[:, left] * (1 - share) + pixels[:, np.minimum(left + 1, image.width - 1)] * share
    return Image.fromarray(np.clip(flat, 0, 255).astype(np.uint8))


def tidy(label: Image.Image) -> Image.Image:
    """Raender knapp beschneiden und bei hellen Etiketten den Schatten des Fotos ausgleichen."""
    edge = round(label.height * 0.022)
    label = label.crop((0, edge, label.width, label.height - edge))
    pixels = np.asarray(label, dtype=np.float32)
    # Hellster Papierton je Spalte; nur sinnvoll, wenn ueberall helles Papier zu sehen ist
    paper = np.percentile(pixels.mean(axis=2), 96, axis=0)
    if paper.min() < 110 or np.median(paper) < 200:
        return label
    window = max(3, label.width // 40) | 1
    padded = np.pad(paper, window // 2, mode="edge")
    smooth = np.convolve(padded, np.ones(window) / window, mode="valid")
    gain = np.clip(250 / smooth, 1, 2)[None, :, None]
    return Image.fromarray(np.clip(pixels * gain, 0, 255).astype(np.uint8))


def _color(value: str, default: str) -> str:
    return value.lower() if COLOR.match(value or "") else default


def _short(value: str, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def build(seen: dict, photos: list[Image.Image], found: dict | None = None) -> tuple[dict, bytes | None]:
    """(Beschreibung fuer pillen.js, Etikett als JPEG oder None)."""
    found = found or {}
    shape, label, angle = None, None, 0
    front, flat = seen.get("front"), seen.get("flat")
    if front and 0 <= front["image"] < len(photos):
        image = photos[front["image"]]
        container, lid, tag = (_box(front[key], image) for key in ("container", "lid", "label"))
        if container and tag and tag[3] > container[1] and tag[1] < container[3]:
            width, height = container[2] - container[0], container[3] - container[1]
            lid = lid or (container[0], container[1], container[2], container[1] + height // 6)
            shape = {
                "height": _clamp(height / width, 0.8, 3.4),
                "lid_width": _clamp((lid[2] - lid[0]) / width, 0.35, 1.04),
                "lid_height": _clamp((lid[3] - lid[1]) / width, 0.08, 0.7),
                "label_top": _clamp((tag[1] - container[1]) / height, 0.12, 0.8),
                "label_bottom": _clamp((tag[3] - container[1]) / height, 0.3, 0.98),
            }
            label, angle = tidy(unroll(image, container, tag)), FRONT_ANGLE * 2
    if flat and 0 <= flat["image"] < len(photos):
        image = photos[flat["image"]]
        tag = _box(flat["label"], image)
        if tag and (tag[2] - tag[0]) > 1.6 * (tag[3] - tag[1]):
            label, angle = image.crop(tag), 360
            label.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    if label is None:
        raise ki.KiError(_short(seen.get("note"), 200) or "Auf den Fotos war keine passende Dose zu erkennen.")
    facts = [
        {"name": _short(f["name"], 40), "amount": _short(f["amount"], 24)}
        for f in (found.get("facts") or seen.get("facts") or [])[:8] if f.get("name")
    ]
    data = {
        "name": _short(found.get("name") or seen.get("name"), 80),
        "brand": _short(found.get("brand") or seen.get("brand"), 60),
        "count": found.get("count") or seen.get("count"),
        "dose": _short(found.get("dose") or seen.get("dose"), 80),
        "facts": facts,
        "shape": shape,
        "label_angle": angle,
        "body_color": _color(seen.get("body_color"), "#2a2a2a"),
        "see_through": bool(seen.get("see_through")),
        "lid_color": _color(seen.get("lid_color"), "#222222"),
        "label_color": _color(seen.get("label_color"), "#ffffff"),
        "label_text_color": _color(seen.get("label_text_color"), "#222222"),
        "accent_color": _color(seen.get("accent_color"), "#c44613"),
    }
    return data, _jpeg(label)


# --------------------------------------------------------------------------
# Speichern und Auftraege
# --------------------------------------------------------------------------
def save(supplement_id: int, data: dict, label: bytes | None, origin: str, source_url: str = "") -> None:
    db.execute(
        "INSERT INTO containers (supplement_id, data, label, origin, source_url, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(supplement_id) DO UPDATE SET data = excluded.data, label = excluded.label, "
        "origin = excluded.origin, source_url = excluded.source_url, updated_at = excluded.updated_at",
        (supplement_id, json.dumps(data, ensure_ascii=False), label, origin, source_url,
         db.now().isoformat(timespec="seconds")),
    )


def all_containers() -> dict[int, dict]:
    rows = db.query("SELECT supplement_id, data, label IS NOT NULL AS has_label, origin, source_url, updated_at FROM containers")
    return {row["supplement_id"]: _public(row) for row in rows}


def _public(row) -> dict:
    data = json.loads(row["data"])
    data["origin"], data["source_url"] = row["origin"], row["source_url"]
    version = re.sub(r"\D", "", row["updated_at"])
    data["label"] = f"/api/behaelter/{row['supplement_id']}/etikett?v={version}" if row["has_label"] else None
    return data


def label_image(supplement_id: int) -> bytes | None:
    row = db.one("SELECT label FROM containers WHERE supplement_id = ?", (supplement_id,))
    return row["label"] if row else None


def remove(supplement_id: int) -> None:
    db.execute("DELETE FROM containers WHERE supplement_id = ?", (supplement_id,))
    with _lock:
        if not _jobs.get(supplement_id, {}).get("running"):
            _jobs.pop(supplement_id, None)


def status(supplement_id: int) -> dict:
    with _lock:
        job = dict(_jobs.get(supplement_id, {}))
    return {"running": job.get("running", False), "step": job.get("step", ""), "error": job.get("error", ""),
            "container": all_containers().get(supplement_id)}


def describe(sup: dict, hint: str = "", count: float | None = None) -> str:
    lines = [f"Name: {sup['name']}", f"Marke: {sup['brand'] or 'unbekannt'}", f"Einheit: {sup['unit']}"]
    if count:
        lines.append(f"Packungsgröße: etwa {count:g} Stück")
    if sup.get("url"):
        lines.append(f"Artikel-Link: {sup['url']}")
    if hint:
        lines.append(f"Hinweis: {hint}")
    return "\n".join(lines)


def start(sup: dict, hint: str = "", photo: Image.Image | None = None, count: float | None = None) -> bool:
    """Suche (oder Auswertung eines eigenen Fotos) im Hintergrund starten. False, wenn schon eine laeuft."""
    with _lock:
        if _jobs.get(sup["id"], {}).get("running"):
            return False
        _jobs[sup["id"]] = {"running": True, "step": "Foto wird ausgewertet" if photo else "Suche das Produkt im Netz"}
    threading.Thread(target=_run, args=(sup, hint, photo, count), daemon=True).start()
    return True


def _step(supplement_id: int, text: str) -> None:
    with _lock:
        _jobs[supplement_id]["step"] = text


def _run(sup: dict, hint: str, photo: Image.Image | None, count: float | None) -> None:
    error = ""
    try:
        with _slots:
            _work(sup, hint, photo, count)
    except ki.KiError as err:
        error = str(err)
    except Exception:  # Hintergrund: sonst bliebe die Anzeige ewig auf "laeuft"
        log.exception("Dose für %s fehlgeschlagen", sup["id"])
        error = "Das hat nicht geklappt. Bitte noch einmal versuchen."
    with _lock:
        _jobs[sup["id"]] = {"running": False, "error": error}


def _work(sup: dict, hint: str, photo: Image.Image | None, count: float | None) -> None:
    product = describe(sup, hint, count)
    found, source, photos = None, "", [photo] if photo else []
    if photo is None:
        found = ki.search(product)
        pages = [p for p in found["pages"] if p.startswith("https://")]
        if not found["found"] or not pages:
            raise ki.KiError(_short(found["note"], 240) or "Dazu habe ich kein passendes Produkt gefunden.")
        _step(sup["id"], "Lade die Produktfotos")
        words = [w for w in re.findall(r"\w{4,}", f"{found['name']} {found['brand']} {sup['name']}".lower())]
        photos, source = _collect(pages, words), pages[0]
        if not photos:
            raise ki.KiError("Produkt gefunden, aber keine Seite gibt ihre Fotos her. Mach am besten selbst eins.")
        product += f"\nGefunden: {found['brand']} {found['name']}"
    else:
        product += ("\nDas Foto hat der Besitzer selbst von seiner Dose gemacht. Es gilt, auch wenn auf der Packung "
                    "ein anderer Name, eine andere Marke oder Größe steht.")
    _step(sup["id"], "Messe Dose und Etikett aus")
    data, label = build(ki.look_at(product, [_sent(p) for p in photos]), photos, found)
    if db.one("SELECT id FROM supplements WHERE id = ?", (sup["id"],)):
        save(sup["id"], data, label, "foto" if photo else "suche", source)
