"""FastAPI-Anwendung: Weboberflaeche + Start der Telegram-Tasks."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import secrets
import time as time_module
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import behaelter, config, db, ki, look, ocr, services, telegram, weight, zentrale

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s"
)
# httpx loggt jede Request-URL – bei Telegram steht dort der Bot-Token drin
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("supbot")

BASE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE / "templates"))

UNITS = ["Kapsel", "Tablette", "Softgel", "Tropfen", "Messlöffel", "Gramm", "ml", "Beutel"]
WEEKDAYS = list(zip("1234567", services.WEEKDAY_NAMES))


# --------------------------------------------------------------------------
# Login
# --------------------------------------------------------------------------
def _sign(payload: str) -> str:
    return hmac.new(config.SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()


def make_token() -> str:
    issued = str(int(time_module.time()))
    return f"{issued}.{_sign(issued)}"


def token_valid(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    issued, _, signature = token.partition(".")
    if not hmac.compare_digest(_sign(issued), signature):
        return False
    try:
        return int(issued) + config.COOKIE_MAX_AGE > time_module.time()
    except ValueError:
        return False


class AuthgateDown(Exception):
    """authgate antwortet nicht - lieber 503 als ungeschuetzt."""


authgate_client = httpx.AsyncClient(timeout=5)
_authgate_cache: dict[str, float] = {}


async def authgate_ok(request: Request) -> bool:
    """Fragt authgate, ob das Login-Cookie gilt (Ergebnis kurz zwischengespeichert).

    nginx prueft das schon fuer die oeffentliche Adresse; hier nochmal, damit auch
    ein direkter Zugriff auf 127.0.0.1 geschuetzt bleibt.
    """
    cookie = request.headers.get("cookie") or ""
    if not cookie:
        return False
    digest = hashlib.sha256(cookie.encode()).hexdigest()
    if _authgate_cache.get(digest, 0) > time_module.monotonic():
        return True
    try:
        response = await authgate_client.get(config.AUTHGATE_CHECK_URL, headers={"Cookie": cookie})
    except httpx.HTTPError as exc:
        raise AuthgateDown from exc
    if response.status_code != 200:
        return False
    if len(_authgate_cache) > 1000:
        _authgate_cache.clear()
    _authgate_cache[digest] = time_module.monotonic() + config.AUTHGATE_CACHE_SECONDS
    return True


async def logged_in(request: Request) -> bool:
    if config.AUTHGATE_CHECK_URL:
        return await authgate_ok(request)
    if not config.WEB_PASSWORD:
        return True
    return token_valid(request.cookies.get(config.COOKIE_NAME))


def same_origin(request: Request) -> bool:
    """Das authgate-Cookie gilt fuer alle *.fabian-social.dev-Seiten (SameSite=Lax
    zaehlt die als gleiche Site) - aendernde Anfragen nur von dieser Seite annehmen."""
    site = request.headers.get("sec-fetch-site")
    origin = request.headers.get("origin")
    if site and site not in ("same-origin", "none"):
        return False
    return not origin or urlsplit(origin).netloc == request.headers.get("host", "")


# --------------------------------------------------------------------------
# App
# --------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    services.ensure_day(db.today())
    config.IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    weight.cleanup_orphan_images()
    if not config.TESSERACT_CMD:
        log.warning("Tesseract nicht gefunden – Gewicht nur manuell erfassbar")
    tasks = []
    if telegram.enabled():
        tasks.append(asyncio.create_task(telegram.poll_loop(), name="telegram-poll"))
    if telegram.enabled() or zentrale.enabled():
        tasks.append(asyncio.create_task(telegram.reminder_loop(), name="telegram-reminder"))
        log.info("Erinnerungs-Tasks gestartet")
    else:
        log.warning("SUPBOT_TELEGRAM_TOKEN und Zentrale fehlen – nur Weboberfläche aktiv")
    if config.AUTHGATE_CHECK_URL:
        log.info("Login über authgate (%s)", config.AUTHGATE_CHECK_URL)
    elif not config.WEB_PASSWORD:
        log.warning("SUPBOT_PASSWORD ist leer – die Oberfläche ist ungeschützt!")
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        await telegram.bot.aclose()
        await zentrale.client.aclose()
        await authgate_client.aclose()


app = FastAPI(title="SupBot", lifespan=lifespan, docs_url=None, redoc_url=None)
# nginx komprimiert hier nur HTML; die 3D-Bibliothek schrumpft von 640 auf rund 170 KB
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path
    if path.startswith("/static/"):
        response = await call_next(request)
        if request.query_params.get("v") and response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response
    # /zentrale/ weist sich per Token aus, nicht per Login-Cookie
    if path.startswith(("/login", "/logout", "/healthz", "/zentrale/")):
        return await call_next(request)
    try:
        ok = await logged_in(request)
    except AuthgateDown:
        log.warning("authgate nicht erreichbar")
        return JSONResponse({"error": "login check unavailable"}, status_code=503)
    if ok:
        if config.AUTHGATE_CHECK_URL and request.method not in ("GET", "HEAD") and not same_origin(request):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return RedirectResponse(login_url(path), status_code=303)


def login_url(next_path: str = "/") -> str:
    if config.AUTHGATE_CHECK_URL:
        # authgate liest next roh; quote() laesst "/" stehen, der Browser versteht beides
        return f"{config.AUTHGATE_LOGIN}?next={quote(next_path)}"
    return "/login" if next_path == "/" else f"/login?next={quote(next_path)}"


def _safe_next(value: str | None) -> str:
    """Nur relative Pfade dieser Seite als Ziel nach dem Login zulassen."""
    if value and value.startswith("/") and not value.startswith(("//", "/\\")):
        return value
    return "/"


def render(request: Request, template: str, **context) -> HTMLResponse:
    context.setdefault("today", db.today())
    context.setdefault("now", db.now())
    context.setdefault("nav", "")
    context.setdefault("confetti", db.get_setting("confetti", "1") == "1")
    return templates.TemplateResponse(request, template, context)


templates.env.filters["amount"] = services.fmt_amount
templates.env.filters["unit"] = services.fmt_unit
templates.env.filters["weekdays"] = services.weekdays_label
templates.env.filters["de_date"] = lambda d: d.strftime("%d.%m.%Y") if d else "–"
templates.env.filters["de_short"] = lambda d: d.strftime("%d.%m.") if d else "–"
templates.env.filters["de_long"] = lambda d: f"{d.day}. {services.MONTHS[d.month - 1]}"
templates.env.filters["de_weekday"] = lambda d: services.WEEKDAY_LONG[d.weekday()]
templates.env.filters["look"] = look.look
templates.env.filters["euro"] = (
    lambda v: f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".") + " €"
)


def _de_iso(value: str | None) -> str:
    """'2026-09-01' bzw. '2026-09-01T08:00:00' -> '01.09.2026'"""
    try:
        return date.fromisoformat((value or "")[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return value or "–"


templates.env.filters["de_iso"] = _de_iso
templates.env.filters["de_weight"] = (
    lambda v: "–" if v is None else f"{v:.1f}".replace(".", ",")
)
templates.env.filters["de_delta"] = (
    lambda v: "–" if v is None
    else f"{'+' if v > 0 else ''}{v:.1f}".replace(".", ",")
)
templates.env.globals["units"] = UNITS
templates.env.globals["weekday_options"] = WEEKDAYS
templates.env.globals["shapes"] = look.SHAPES


def _static_url(name: str) -> str:
    """/static/<name>?v=<Inhalts-Hash>: Nach einem Update laedt der Browser die Datei
    neu, statt eine alte Version aus dem Cache zur neuen Seite zu verwenden."""
    try:
        digest = hashlib.sha1((BASE / "static" / name).read_bytes()).hexdigest()[:10]
    except OSError:
        return f"/static/{name}"
    return f"/static/{name}?v={digest}"


templates.env.globals["static_url"] = {
    path.name: _static_url(path.name) for path in (BASE / "static").iterdir() if path.is_file()
}


# --------------------------------------------------------------------------
# Auth-Routen
# --------------------------------------------------------------------------
@app.get("/login", response_class=HTMLResponse)
async def login_form(request: Request, next: str | None = None):
    if config.AUTHGATE_CHECK_URL:
        return RedirectResponse(login_url(_safe_next(next)), status_code=303)
    if await logged_in(request):
        return RedirectResponse(_safe_next(next), status_code=303)
    return render(request, "login.html", error=None, next=_safe_next(next))


@app.post("/login")
async def login(request: Request, password: str = Form(""), next: str = Form("/")):
    if config.AUTHGATE_CHECK_URL:
        return RedirectResponse(login_url(_safe_next(next)), status_code=303)
    if not config.WEB_PASSWORD or secrets.compare_digest(password, config.WEB_PASSWORD):
        response = RedirectResponse(_safe_next(next), status_code=303)
        response.set_cookie(
            config.COOKIE_NAME,
            make_token(),
            max_age=config.COOKIE_MAX_AGE,
            httponly=True,
            samesite="lax",
        )
        return response
    return render(request, "login.html", error="Falsches Passwort.", next=_safe_next(next))


@app.get("/logout")
async def logout():
    target = config.AUTHGATE_LOGOUT if config.AUTHGATE_CHECK_URL else "/login"
    response = RedirectResponse(target, status_code=303)
    response.delete_cookie(config.COOKIE_NAME)
    return response


@app.get("/healthz")
async def healthz():
    return {"ok": True, "time": db.now().isoformat(timespec="seconds")}


@app.post("/zentrale/aktion")
async def zentrale_action(request: Request):
    """Knopfdruck in einer Benachrichtigung der Zentrale (app.fabian-social.dev)."""
    if not zentrale.token_ok(request.headers.get("authorization")):
        return JSONResponse({"ok": False, "text": "Token fehlt oder ist falsch"}, status_code=401)
    try:
        data = await request.json()
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("action"), str):
        return JSONResponse({"ok": False, "text": "action fehlt"}, status_code=400)
    return await telegram.handle_zentrale_action(data["action"])


# --------------------------------------------------------------------------
# Heute
# --------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
async def today_page(request: Request, day: str | None = None):
    try:
        current = date.fromisoformat(day) if day else db.today()
    except ValueError:
        current = db.today()
    today = db.today()
    last_day = today + timedelta(days=services.MAX_DAYS_AHEAD)
    current = min(current, last_day)
    plan = services.day_plan(current)
    overview = services.stock_overview()
    threshold = db.get_int_setting("low_stock_days", 10)
    w_stats = weight.stats(weight.list_all())
    weight_summary = (
        {
            "latest": w_stats["latest"],
            "latest_day": date.fromisoformat(w_stats["latest_day"]),
            "delta7": w_stats.get("delta7"),
        }
        if w_stats.get("count")
        else None
    )
    return render(
        request,
        "today.html",
        nav="today",
        day=current,
        prev_day=current - timedelta(days=1),
        next_day=current + timedelta(days=1) if current < last_day else None,
        is_today=current == today,
        week=services.week(current),
        plan=plan,
        stats=services.day_stats(current),
        streak=services.streak(),
        best_streak=services.longest_streak(),
        low=services.low_stock(threshold, overview),
        first_empty=services.first_empty(overview),
        comeback=services.comeback(overview) if current == today else None,
        weight_summary=weight_summary,
        weight_day=weight.day_status(current),
    )


@app.post("/api/intake/{intake_id}/toggle")
async def api_toggle(intake_id: int, request: Request):
    row = db.one("SELECT * FROM intakes WHERE id = ?", (intake_id,))
    if row is None:
        raise HTTPException(404, "Einnahme nicht gefunden")
    updated = services.set_intake(intake_id, not row["taken"], "web")
    day = date.fromisoformat(row["day"])
    return {
        "id": intake_id,
        "taken": bool(updated["taken"]),
        "stats": services.day_stats(day),
        "streak": services.streak(),
    }


@app.post("/api/slot/{slot_id}/done")
async def api_slot_done(slot_id: int, day: str | None = None):
    current = date.fromisoformat(day) if day else db.today()
    services.complete_slot(current, slot_id, "web")
    return {"ok": True, "stats": services.day_stats(current), "streak": services.streak()}


@app.post("/api/day/done")
async def api_day_done(day: str, source: str = "web"):
    try:
        current = date.fromisoformat(day)
    except ValueError:
        raise HTTPException(400, "Ungültiges Datum")
    if current > db.today():
        raise HTTPException(400, "Zukünftige Tage können nicht abgehakt werden")
    names = services.complete_day(current, "nfc" if source == "nfc" else "web")
    return {"ok": True, "done": names, "stats": services.day_stats(current), "streak": services.streak()}


@app.post("/api/neustart/ausblenden")
async def api_comeback_hide():
    last = db.one(
        "SELECT MAX(day) AS day FROM intakes WHERE taken = 1 AND day <= ?", (db.today().isoformat(),)
    )["day"]
    db.set_setting("comeback_hidden", last or "")
    return {"ok": True}


# --------------------------------------------------------------------------
# Pillenbox (NFC-Chips an den Faechern)
# --------------------------------------------------------------------------
@app.get("/box/{key}", response_class=HTMLResponse)
async def box_page(request: Request, key: str):
    key = key.lower()
    today = db.today()
    day = services.box_day(key, today)
    if day is None:
        raise HTTPException(404, "Unbekanntes Fach")
    weekday = services.BOX_KEYS.index(key)
    return render(
        request,
        "box.html",
        nav="today",
        key=key,
        box_name=services.WEEKDAY_LONG[weekday],
        today_name=services.WEEKDAY_LONG[today.isoweekday() - 1],
        today_key=services.BOX_KEYS[today.isoweekday() - 1],
        day=day,
        offset=(day - today).days,
        plan=services.day_plan(day),
        stats=services.day_stats(day),
    )


# --------------------------------------------------------------------------
# Supplemente
# --------------------------------------------------------------------------
@app.get("/supplemente", response_class=HTMLResponse)
async def supplements_page(request: Request, edit: int | None = None, neu: int = 0):
    supplements = db.query(
        "SELECT * FROM supplements ORDER BY active DESC, name COLLATE NOCASE"
    )
    slots = db.query("SELECT * FROM slots WHERE active = 1 ORDER BY time, sort")
    plan_rows = db.query("SELECT * FROM plan")
    plan_map: dict[int, dict[int, dict]] = {}
    for row in plan_rows:
        plan_map.setdefault(row["supplement_id"], {})[row["slot_id"]] = dict(row)
    editing = None
    if edit:
        editing = db.one("SELECT * FROM supplements WHERE id = ?", (edit,))
    return render(
        request,
        "supplements.html",
        nav="supplements",
        supplements=[dict(s) for s in supplements],
        slots=[dict(s) for s in slots],
        plan_map=plan_map,
        editing=dict(editing) if editing else None,
        form_open=bool(editing or neu or not supplements),
    )


@app.post("/supplemente/speichern")
async def supplement_save(request: Request):
    form = await request.form()
    sup_id = form.get("id")
    name = (form.get("name") or "").strip()
    if not name:
        return RedirectResponse("/supplemente", status_code=303)

    values = (
        name,
        (form.get("brand") or "").strip(),
        (form.get("unit") or "Kapsel").strip(),
        (form.get("notes") or "").strip(),
        (form.get("url") or "").strip(),
        " ".join(str(form.get("benefit") or "").split()),
        *look.clean(
            str(form.get("shape") or ""), str(form.get("color") or ""), str(form.get("color2") or "")
        ),
    )
    if sup_id:
        db.execute(
            "UPDATE supplements SET name=?, brand=?, unit=?, notes=?, url=?, benefit=?, "
            "shape=?, color=?, color2=? WHERE id=?",
            (*values, int(sup_id)),
        )
        supplement_id = int(sup_id)
    else:
        cursor = db.execute(
            "INSERT INTO supplements (name, brand, unit, notes, url, benefit, shape, color, color2, "
            "active, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (*values, db.now().isoformat(timespec="seconds")),
        )
        supplement_id = cursor.lastrowid

    # Plan je Slot aktualisieren
    for slot in db.query("SELECT id FROM slots"):
        slot_id = slot["id"]
        active = form.get(f"slot_{slot_id}")
        if not active:
            db.execute(
                "DELETE FROM plan WHERE supplement_id = ? AND slot_id = ?",
                (supplement_id, slot_id),
            )
            continue
        try:
            amount = float(str(form.get(f"amount_{slot_id}", "1")).replace(",", "."))
        except ValueError:
            amount = 1.0
        amount = max(amount, 0.01)
        days = "".join(sorted(form.getlist(f"days_{slot_id}"))) or "1234567"
        db.execute(
            "INSERT INTO plan (supplement_id, slot_id, amount, weekdays) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(supplement_id, slot_id) DO UPDATE SET "
            "amount = excluded.amount, weekdays = excluded.weekdays",
            (supplement_id, slot_id, amount, days),
        )

    services.ensure_day(db.today())
    return RedirectResponse("/supplemente", status_code=303)


@app.post("/supplemente/{supplement_id}/aktiv")
async def supplement_toggle(supplement_id: int):
    db.execute("UPDATE supplements SET active = 1 - active WHERE id = ?", (supplement_id,))
    services.ensure_day(db.today())
    return RedirectResponse("/supplemente", status_code=303)


@app.post("/supplemente/{supplement_id}/loeschen")
async def supplement_delete(supplement_id: int):
    db.execute("DELETE FROM intakes WHERE supplement_id = ?", (supplement_id,))
    db.execute("DELETE FROM supplements WHERE id = ?", (supplement_id,))
    return RedirectResponse("/supplemente", status_code=303)


# --------------------------------------------------------------------------
# Vorrat / Packungen
# --------------------------------------------------------------------------
def _dose(entry: dict, container: dict | None) -> dict:
    """Was pillen.js fuer die Dose braucht."""
    sup = entry["supplement"]
    size = entry["packages"][0]["units_total"] if entry["packages"] else None
    return {
        "id": sup["id"], "name": sup["name"], "brand": sup["brand"], "look": entry["look"], "fill": entry["fill"],
        "packung": f"{services.fmt_amount(size)} {services.fmt_unit(sup['unit'], size)}" if size else "",
        "container": container,
    }


@app.get("/vorrat", response_class=HTMLResponse)
async def stock_page(request: Request):
    containers = behaelter.all_containers()
    overview = services.stock_overview()
    total_value = sum(
        p["price"] or 0 for e in overview for p in e["packages"] if p["status"] != "empty"
    )
    return render(
        request,
        "stock.html",
        nav="stock",
        overview=overview,
        doses={e["supplement"]["id"]: _dose(e, containers.get(e["supplement"]["id"])) for e in overview},
        threshold=db.get_int_setting("low_stock_days", 10),
        total_value=round(total_value, 2),
        first_empty=services.first_empty(overview),
        ki=ki.available(),
    )


def _supplement(supplement_id: int) -> dict:
    row = db.one("SELECT * FROM supplements WHERE id = ?", (supplement_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Supplement nicht gefunden")
    return dict(row)


def _pack_size(supplement_id: int) -> float | None:
    row = db.one(
        "SELECT units_total FROM packages WHERE supplement_id = ? "
        "ORDER BY status = 'open' DESC, id DESC LIMIT 1", (supplement_id,),
    )
    return row["units_total"] if row else None


@app.get("/api/behaelter/{supplement_id}")
async def api_container(supplement_id: int):
    return behaelter.status(_supplement(supplement_id)["id"])


@app.get("/api/behaelter/{supplement_id}/etikett")
async def api_container_label(supplement_id: int):
    label = behaelter.label_image(supplement_id)
    if not label:
        raise HTTPException(status_code=404, detail="Kein Etikett")
    return Response(label, media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=31536000, immutable"})


@app.post("/api/behaelter/{supplement_id}/suchen")
async def api_container_search(supplement_id: int, hint: str = Form("", max_length=200)):
    sup = _supplement(supplement_id)
    if not ki.available():
        raise HTTPException(status_code=503, detail="Kein Claude-Schlüssel hinterlegt.")
    if not behaelter.start(sup, hint=" ".join(hint.split()), count=_pack_size(supplement_id)):
        raise HTTPException(status_code=409, detail="Die Suche läuft schon.")
    return behaelter.status(supplement_id)


@app.post("/api/behaelter/{supplement_id}/foto")
async def api_container_photo(supplement_id: int, image: UploadFile = File(...)):
    sup = _supplement(supplement_id)
    if not ki.available():
        raise HTTPException(status_code=503, detail="Kein Claude-Schlüssel hinterlegt.")
    data = await image.read(behaelter.PHOTO_MAX + 1)
    if len(data) > behaelter.PHOTO_MAX:
        raise HTTPException(status_code=413, detail="Das Foto ist zu groß.")
    try:
        photo = await asyncio.to_thread(behaelter.open_photo, data)
    except ValueError as err:
        raise HTTPException(status_code=400, detail="Das Foto lässt sich nicht lesen.") from err
    if not behaelter.start(sup, photo=photo, count=_pack_size(supplement_id)):
        raise HTTPException(status_code=409, detail="Die Suche läuft schon.")
    return behaelter.status(supplement_id)


@app.delete("/api/behaelter/{supplement_id}")
async def api_container_delete(supplement_id: int):
    behaelter.remove(_supplement(supplement_id)["id"])
    return {"ok": True}


@app.post("/vorrat/packung")
async def package_add(
    supplement_id: int = Form(...),
    label: str = Form(""),
    units_total: str = Form("0"),
    price: str = Form(""),
    bought_at: str = Form(""),
    status: str = Form("sealed"),
):
    try:
        total = float(units_total.replace(",", "."))
    except ValueError:
        total = 0.0
    if total <= 0:
        return RedirectResponse("/vorrat", status_code=303)
    try:
        price_value = float(price.replace(",", ".")) if price.strip() else None
    except ValueError:
        price_value = None
    now = db.now().isoformat(timespec="seconds")
    db.execute(
        "INSERT INTO packages (supplement_id, label, units_total, units_left, price, "
        "status, bought_at, opened_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            supplement_id,
            label.strip(),
            total,
            total,
            price_value,
            "open" if status == "open" else "sealed",
            bought_at or None,
            now if status == "open" else None,
            now,
        ),
    )
    return RedirectResponse("/vorrat", status_code=303)


@app.post("/vorrat/packung/{package_id}/korrigieren")
async def package_correct(package_id: int, units_left: str = Form("0")):
    pkg = db.one("SELECT * FROM packages WHERE id = ?", (package_id,))
    if pkg is None:
        raise HTTPException(404)
    try:
        left = float(units_left.replace(",", "."))
    except ValueError:
        return RedirectResponse("/vorrat", status_code=303)
    left = max(0.0, min(left, pkg["units_total"]))
    status = "empty" if left <= 0 else ("sealed" if left >= pkg["units_total"] else "open")
    opened = pkg["opened_at"] or (db.now().isoformat(timespec="seconds") if status == "open" else None)
    db.execute(
        "UPDATE packages SET units_left = ?, status = ?, opened_at = ? WHERE id = ?",
        (left, status, opened, package_id),
    )
    return RedirectResponse("/vorrat", status_code=303)


@app.post("/vorrat/packung/{package_id}/loeschen")
async def package_delete(package_id: int):
    db.execute("DELETE FROM packages WHERE id = ?", (package_id,))
    return RedirectResponse("/vorrat", status_code=303)


# --------------------------------------------------------------------------
# Verlauf
# --------------------------------------------------------------------------
@app.get("/verlauf", response_class=HTMLResponse)
async def history_page(request: Request, days: int = 30):
    days = max(7, min(days, 180))
    entries = services.history(days)
    tracked = [e for e in entries if e["total"]]
    average = round(sum(e["percent"] for e in tracked) / len(tracked)) if tracked else None
    return render(
        request,
        "history.html",
        nav="history",
        entries=list(reversed(entries)),
        weeks=services.calendar_weeks(entries),
        days=days,
        average=average,
        full_days=sum(1 for e in tracked if e["status"] == "full"),
        streak=services.streak(),
        best_streak=services.longest_streak(),
        pieces=services.pieces_taken(),
        rates=services.supplement_rates(days),
    )


# --------------------------------------------------------------------------
# Einstellungen
# --------------------------------------------------------------------------
@app.get("/einstellungen", response_class=HTMLResponse)
async def settings_page(request: Request, sent: str | None = None):
    slots = db.query("SELECT * FROM slots ORDER BY time, sort")
    settings = {row["key"]: row["value"] for row in db.query("SELECT * FROM settings")}
    return render(
        request,
        "settings.html",
        nav="settings",
        slots=[dict(s) for s in slots],
        settings=settings,
        telegram_on=telegram.enabled(),
        chat_id=telegram.chat_id(),
        sent=sent,
        tz=config.TZ_NAME,
        boxes=list(zip(services.BOX_KEYS, services.WEEKDAY_LONG)),
        weight_today=weight.day_status(db.today()),
    )


@app.post("/einstellungen/speichern")
async def settings_save(
    reminder_interval_min: str = Form("30"),
    max_reminders: str = Form("24"),
    codewords: str = Form("genommen"),
    quiet_from: str = Form("22:30"),
    quiet_to: str = Form("06:30"),
    low_stock_days: str = Form("10"),
    chat_id: str = Form(""),
):
    db.set_setting("reminder_interval_min", max(1, int(float(reminder_interval_min or 30))))
    db.set_setting("max_reminders", max(1, int(float(max_reminders or 24))))
    db.set_setting("codewords", codewords.strip() or "genommen")
    db.set_setting("quiet_from", quiet_from or "22:30")
    db.set_setting("quiet_to", quiet_to or "06:30")
    db.set_setting("low_stock_days", max(0, int(float(low_stock_days or 10))))
    db.set_setting("chat_id", chat_id.strip())
    return RedirectResponse("/einstellungen", status_code=303)


@app.post("/einstellungen/darstellung")
async def settings_display(confetti: str = Form("0")):
    db.set_setting("confetti", "1" if confetti == "1" else "0")
    return RedirectResponse("/einstellungen", status_code=303)


@app.post("/einstellungen/gewicht")
async def settings_weight_reminder(request: Request):
    form = await request.form()
    enabled = "1" if form.get("weight_reminder_enabled") else "0"
    raw_time = str(form.get("weight_reminder_time") or "08:00").strip()
    parsed = services.parse_hhmm(raw_time, time(8, 0))
    time_value = f"{parsed.hour:02d}:{parsed.minute:02d}"
    raw_until = str(form.get("weight_reminder_until") or "23:00").strip()
    parsed_until = services.parse_hhmm(raw_until, time(23, 0))
    until_value = f"{parsed_until.hour:02d}:{parsed_until.minute:02d}"
    days = "".join(sorted(d for d in form.getlist("weight_reminder_weekdays") if d in "1234567")) or "1234567"
    db.set_setting("weight_reminder_enabled", enabled)
    db.set_setting("weight_reminder_time", time_value)
    db.set_setting("weight_reminder_until", until_value)
    db.set_setting("weight_reminder_weekdays", days)
    return RedirectResponse("/einstellungen", status_code=303)


@app.post("/gewicht/ueberspringen")
async def weight_skip_day(day: str = Form(""), skip: str = Form("1")):
    try:
        day_s = weight.valid_day(day.strip() or None)
    except ValueError:
        day_s = db.today().isoformat()
    target = date.fromisoformat(day_s)
    do_skip = skip != "0"
    weight.set_skipped(target, do_skip)
    if do_skip:
        await telegram.close_weight_reminder(telegram.chat_id(), target)
    return RedirectResponse("/" if target == db.today() else f"/?day={day_s}", status_code=303)


@app.post("/einstellungen/slot")
async def slot_save(
    id: str = Form(""),
    name: str = Form(...),
    time: str = Form(...),
    active: str = Form(""),
):
    parsed = services.parse_hhmm(time, None)
    value = f"{parsed.hour:02d}:{parsed.minute:02d}"
    if id:
        db.execute(
            "UPDATE slots SET name = ?, time = ?, active = ? WHERE id = ?",
            (name.strip(), value, 1 if active else 0, int(id)),
        )
    else:
        db.execute(
            "INSERT INTO slots (name, time, sort, active) VALUES (?, ?, 0, 1)",
            (name.strip(), value),
        )
    services.ensure_day(db.today())
    return RedirectResponse("/einstellungen", status_code=303)


@app.post("/einstellungen/slot/{slot_id}/loeschen")
async def slot_delete(slot_id: int):
    db.execute("DELETE FROM intakes WHERE slot_id = ?", (slot_id,))
    db.execute("DELETE FROM slots WHERE id = ?", (slot_id,))
    return RedirectResponse("/einstellungen", status_code=303)


@app.post("/einstellungen/test")
async def telegram_test():
    ok = await telegram.send_test_message()
    return RedirectResponse(f"/einstellungen?sent={'ok' if ok else 'fail'}", status_code=303)


# --------------------------------------------------------------------------
# Gewicht
# --------------------------------------------------------------------------
MAX_UPLOAD_BYTES = 12 * 1024 * 1024


@app.get("/gewicht", response_class=HTMLResponse)
async def weight_page(request: Request):
    return render(
        request,
        "weight.html",
        nav="weight",
        tesseract=bool(config.TESSERACT_CMD),
        min_kg=config.WEIGHT_MIN_KG,
        max_kg=config.WEIGHT_MAX_KG,
    )


@app.get("/api/gewicht")
async def api_weight_data():
    rows = weight.list_all()
    return {"measurements": rows, "stats": weight.stats(rows)}


@app.post("/api/gewicht/ocr")
async def api_weight_ocr(image: UploadFile = File(...), crop: str = Form("")):
    data = await image.read()
    if not data:
        raise HTTPException(status_code=400, detail="Leeres Bild")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Bild ist zu gross")

    box = None
    if crop:
        try:
            parsed = json.loads(crop)
            box = {k: float(parsed[k]) for k in ("x", "y", "w", "h")}
        except (ValueError, TypeError, KeyError):
            box = None

    last = weight.latest()
    hint = float(last["weight_kg"]) if last else None

    try:
        # Tesseract braucht Sekunden – im Thread, damit die Bot-Tasks weiterlaufen.
        result = await asyncio.to_thread(ocr.read_weight, data, box, hint)
    except ocr.TesseractMissing as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # defektes Bild, unbekanntes Format
        raise HTTPException(status_code=400, detail=f"Bild nicht lesbar: {exc}") from exc

    payload = result.as_dict()
    payload["hint"] = hint
    payload["image_token"] = None

    if config.KEEP_IMAGES:
        config.IMAGE_DIR.mkdir(parents=True, exist_ok=True)
        token = f"{uuid.uuid4().hex}.jpg"
        try:
            ocr.load_image(data).save(config.IMAGE_DIR / token, "JPEG", quality=85)
            payload["image_token"] = token
        except OSError:
            log.warning("Foto konnte nicht gespeichert werden", exc_info=True)

    return JSONResponse(payload)


@app.post("/api/gewicht")
async def api_weight_save(request: Request):
    payload = await request.json()
    try:
        day = weight.valid_day(str(payload.get("day") or "").strip())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        kilos = float(str(payload.get("weight_kg")).replace(",", "."))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Gewicht fehlt") from exc
    if not config.WEIGHT_MIN_KG <= kilos <= config.WEIGHT_MAX_KG:
        raise HTTPException(
            status_code=400,
            detail=f"Gewicht muss zwischen {config.WEIGHT_MIN_KG:g} und "
            f"{config.WEIGHT_MAX_KG:g} kg liegen",
        )

    token = payload.get("image_token") or None
    if token and not weight.IMAGE_NAME_RE.match(str(token)):
        raise HTTPException(status_code=400, detail="Ungueltiges Bild-Token")

    source = payload.get("source")
    row = weight.save(
        day,
        kilos,
        source=source if source in {"ocr", "manual"} else "manual",
        ocr_raw=payload.get("ocr_raw"),
        ocr_confidence=payload.get("ocr_confidence"),
        image_path=token,
    )
    await telegram.close_weight_reminder(telegram.chat_id(), date.fromisoformat(day))
    rows = weight.list_all()
    return {"measurement": row, "stats": weight.stats(rows)}


@app.delete("/api/gewicht/{day}")
async def api_weight_delete(day: str):
    try:
        day = weight.valid_day(day)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not weight.delete_day(day):
        raise HTTPException(status_code=404, detail="Kein Eintrag an diesem Tag")
    return {"deleted": day}


@app.get("/api/gewicht/bild/{token}")
async def api_weight_image(token: str):
    if not weight.IMAGE_NAME_RE.match(token):
        raise HTTPException(status_code=400, detail="Ungueltiges Token")
    path = config.IMAGE_DIR / token
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Bild nicht gefunden")
    return FileResponse(path, media_type="image/jpeg")


def run() -> None:
    import uvicorn

    uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="info")


if __name__ == "__main__":
    run()
