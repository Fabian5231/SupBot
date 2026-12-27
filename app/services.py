"""Fachlogik: Tagesplan, Abhaken, Vorratsverwaltung und Reichweite."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, time, timedelta

from . import db, look

WEEKDAY_NAMES = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
WEEKDAY_LONG = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
# Kennungen der Pillenbox-Faecher, stehen so im Link auf dem NFC-Chip (/box/mo …)
BOX_KEYS = [name.lower() for name in WEEKDAY_NAMES]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
          "September", "Oktober", "November", "Dezember"]
# So weit im Voraus laesst sich ein Tag ansehen (z. B. zum Befuellen der Pillenbox).
# Ohne Grenze legt jeder Aufruf eines spaeteren Tages Zeilen in intakes an.
MAX_DAYS_AHEAD = 7
# Ab so vielen Tagen ohne Einnahme zeigt die Heute-Seite die Neustart-Karte
COMEBACK_DAYS = 4


# --------------------------------------------------------------------------
# Hilfsfunktionen
# --------------------------------------------------------------------------
def parse_hhmm(value: str, fallback: time | None = None) -> time:
    try:
        hour, _, minute = value.strip().partition(":")
        return time(int(hour), int(minute))
    except (ValueError, AttributeError):
        if fallback is None:
            raise
        return fallback


def fmt_amount(value: float) -> str:
    """1.0 -> 1, 1.5 -> 1,5"""
    if value == int(value):
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


UNIT_PLURALS = {"Kapsel": "Kapseln", "Tablette": "Tabletten", "Softgel": "Softgels"}


def fmt_unit(unit: str, value: float) -> str:
    """'Kapsel' bei genau 1, sonst 'Kapseln' (Tropfen, Gramm, ml bleiben gleich)."""
    return unit if value == 1 else UNIT_PLURALS.get(unit, unit)


def weekdays_label(weekdays: str) -> str:
    if weekdays == "1234567":
        return "täglich"
    return ", ".join(WEEKDAY_NAMES[int(d) - 1] for d in weekdays if d.isdigit())


# --------------------------------------------------------------------------
# Tagesplan
# --------------------------------------------------------------------------
def ensure_day(day: date) -> None:
    """Legt die Einnahme-Zeilen fuer einen Tag aus dem Plan an bzw. raeumt auf.

    Bereits abgehakte Zeilen bleiben unangetastet, damit die Historie stabil ist.
    """
    iso = str(day.isoweekday())
    day_s = day.isoformat()

    db.execute(
        """
        INSERT OR IGNORE INTO intakes (day, slot_id, supplement_id, amount, taken)
        SELECT ?, p.slot_id, p.supplement_id, p.amount, 0
        FROM plan p
        JOIN supplements s ON s.id = p.supplement_id
        JOIN slots sl      ON sl.id = p.slot_id
        WHERE s.active = 1 AND sl.active = 1 AND instr(p.weekdays, ?) > 0
        """,
        (day_s, iso),
    )
    # Menge offener Einnahmen an den aktuellen Plan angleichen
    db.execute(
        """
        UPDATE intakes
           SET amount = (SELECT p.amount FROM plan p
                          WHERE p.slot_id = intakes.slot_id
                            AND p.supplement_id = intakes.supplement_id)
         WHERE day = ? AND taken = 0
           AND EXISTS (SELECT 1 FROM plan p
                        WHERE p.slot_id = intakes.slot_id
                          AND p.supplement_id = intakes.supplement_id)
        """,
        (day_s,),
    )
    # Nicht mehr geplante, noch offene Zeilen entfernen
    db.execute(
        """
        DELETE FROM intakes
         WHERE day = ? AND taken = 0
           AND NOT EXISTS (
               SELECT 1 FROM plan p
               JOIN supplements s ON s.id = p.supplement_id
               JOIN slots sl      ON sl.id = p.slot_id
               WHERE p.supplement_id = intakes.supplement_id
                 AND p.slot_id = intakes.slot_id
                 AND s.active = 1 AND sl.active = 1
                 AND instr(p.weekdays, ?) > 0
           )
        """,
        (day_s, iso),
    )


def day_plan(day: date) -> list[dict]:
    """Slots des Tages inkl. Einnahmen, chronologisch sortiert."""
    if day >= db.today():
        ensure_day(day)

    rows = db.query(
        """
        SELECT i.id, i.slot_id, i.supplement_id, i.amount, i.taken, i.taken_at, i.source,
               sl.name AS slot_name, sl.time AS slot_time, sl.sort AS slot_sort,
               s.name AS supplement_name, s.unit, s.brand, s.notes, s.shape, s.color, s.color2
          FROM intakes i
          JOIN slots sl      ON sl.id = i.slot_id
          JOIN supplements s ON s.id = i.supplement_id
         WHERE i.day = ?
         ORDER BY sl.time, sl.sort, s.name COLLATE NOCASE
        """,
        (day.isoformat(),),
    )

    slots: dict[int, dict] = {}
    for row in rows:
        slot = slots.setdefault(
            row["slot_id"],
            {
                "slot_id": row["slot_id"],
                "name": row["slot_name"],
                "time": row["slot_time"],
                "items": [],
            },
        )
        item = dict(row)
        item["look"] = look.look({**item, "id": row["supplement_id"], "name": row["supplement_name"]})
        item["pieces"] = look.pieces(row["amount"], row["unit"])
        slot["items"].append(item)

    result = []
    for slot in slots.values():
        slot["total"] = len(slot["items"])
        slot["done"] = sum(1 for i in slot["items"] if i["taken"])
        slot["open"] = slot["total"] - slot["done"]
        slot["complete"] = slot["open"] == 0
        result.append(slot)
    result.sort(key=lambda s: (s["time"], s["name"]))
    return result


def day_stats(day: date) -> dict:
    row = db.one(
        "SELECT COUNT(*) AS total, COALESCE(SUM(taken), 0) AS done "
        "FROM intakes WHERE day = ?",
        (day.isoformat(),),
    )
    total, done = row["total"], row["done"]
    return {
        "total": total,
        "done": done,
        "open": total - done,
        "percent": round(done * 100 / total) if total else 100,
    }


def week(day: date) -> list[dict]:
    """Montag bis Sonntag der Woche von day, fuer die Wochenleiste."""
    monday = day - timedelta(days=day.weekday())
    days = [monday + timedelta(days=i) for i in range(7)]
    rows = db.query(
        "SELECT day, COUNT(*) AS total, COALESCE(SUM(taken), 0) AS done "
        "FROM intakes WHERE day BETWEEN ? AND ? GROUP BY day",
        (days[0].isoformat(), days[-1].isoformat()),
    )
    by_day = {row["day"]: row for row in rows}
    today = db.today()
    out = []
    for current in days:
        row = by_day.get(current.isoformat())
        total, done = (row["total"], row["done"]) if row else (0, 0)
        out.append(
            {
                "day": current,
                "weekday": WEEKDAY_NAMES[current.weekday()],
                "total": total,
                "done": done,
                "percent": round(done * 100 / total) if total else 0,
                "is_today": current == today,
                "locked": current > today + timedelta(days=MAX_DAYS_AHEAD),
            }
        )
    return out


def due_slots(now: datetime) -> list[dict]:
    """Slots von heute, deren Uhrzeit erreicht ist und die noch offen sind."""
    out = []
    for slot in day_plan(now.date()):
        if slot["complete"]:
            continue
        if parse_hhmm(slot["time"], time(0, 0)) <= now.time():
            out.append(slot)
    return out


# --------------------------------------------------------------------------
# Abhaken
# --------------------------------------------------------------------------
def set_intake(intake_id: int, taken: bool, source: str = "web") -> sqlite3.Row | None:
    row = db.one("SELECT * FROM intakes WHERE id = ?", (intake_id,))
    if row is None or bool(row["taken"]) == taken:
        return row
    if taken:
        stamp = db.now().isoformat(timespec="seconds")
        missing = consume_stock(row["supplement_id"], row["amount"], stamp)
        db.execute(
            "UPDATE intakes SET taken = 1, taken_at = ?, source = ?, booked = ? WHERE id = ?",
            (stamp, source, round(row["amount"] - missing, 4), intake_id),
        )
    else:
        db.execute(
            "UPDATE intakes SET taken = 0, taken_at = NULL, source = NULL, booked = NULL "
            "WHERE id = ?",
            (intake_id,),
        )
        # Nur zurueckgeben, was beim Abhaken wirklich abgebucht wurde
        booked = row["booked"] if row["booked"] is not None else row["amount"]
        restore_stock(row["supplement_id"], booked, row["taken_at"])
    return db.one("SELECT * FROM intakes WHERE id = ?", (intake_id,))


def complete_slot(day: date, slot_id: int, source: str = "telegram") -> list[str]:
    """Hakt alle offenen Einnahmen eines Slots ab, gibt die Namen zurueck."""
    rows = db.query(
        """
        SELECT i.id, s.name
          FROM intakes i JOIN supplements s ON s.id = i.supplement_id
         WHERE i.day = ? AND i.slot_id = ? AND i.taken = 0
        """,
        (day.isoformat(), slot_id),
    )
    for row in rows:
        set_intake(row["id"], True, source)
    return [row["name"] for row in rows]


def complete_day(day: date, source: str = "web") -> list[str]:
    """Hakt alle offenen Einnahmen eines Tages ab (ein Pillenbox-Fach = ein Tag)."""
    names = []
    for slot in day_plan(day):
        names += complete_slot(day, slot["slot_id"], source)
    return names


def box_day(key: str, today: date) -> date | None:
    """Zu welchem Datum gehoert das gescannte Fach? Das naechstgelegene mit dem
    Wochentag (max. 3 Tage zurueck/voraus): Montagsfach am Dienstag = gestern
    vergessen, Mittwochsfach am Dienstag = morgen."""
    if key not in BOX_KEYS:
        return None
    delta = (BOX_KEYS.index(key) + 1 - today.isoweekday() + 3) % 7 - 3
    return today + timedelta(days=delta)


def complete_all_due(now: datetime, source: str = "telegram") -> list[tuple[str, list[str]]]:
    """Hakt alle faelligen, offenen Slots des Tages ab."""
    done = []
    for slot in due_slots(now):
        names = complete_slot(now.date(), slot["slot_id"], source)
        if names:
            done.append((slot["name"], names))
    return done


# --------------------------------------------------------------------------
# Vorrat
# --------------------------------------------------------------------------
def consume_stock(supplement_id: int, amount: float, stamp: str | None = None) -> float:
    """Bucht die Menge von den Packungen ab. Rueckgabe: ungedeckter Rest.

    stamp wird als opened_at neu angebrochener Packungen gesetzt (= taken_at der Einnahme).
    """
    remaining = float(amount)
    rows = db.query(
        """
        SELECT * FROM packages
         WHERE supplement_id = ? AND status IN ('open', 'sealed') AND units_left > 0
         ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END,
                  COALESCE(opened_at, bought_at, created_at), id
        """,
        (supplement_id,),
    )
    stamp = stamp or db.now().isoformat(timespec="seconds")
    for pkg in rows:
        if remaining <= 0:
            break
        take = min(pkg["units_left"], remaining)
        left = round(pkg["units_left"] - take, 4)
        db.execute(
            "UPDATE packages SET units_left = ?, status = ?, opened_at = COALESCE(opened_at, ?) "
            "WHERE id = ?",
            (left, "empty" if left <= 0 else "open", stamp, pkg["id"]),
        )
        remaining -= take
    return round(remaining, 4)


def restore_stock(supplement_id: int, amount: float, taken_at: str | None = None) -> None:
    """Macht consume_stock rueckgaengig (zuletzt angebrochene Packung zuerst).

    Eine Packung, die erst durch diese Einnahme (opened_at == taken_at) angebrochen wurde,
    gilt wieder als ungeoeffnet. Vorher schon angebrochene Packungen bleiben angebrochen.
    """
    remaining = float(amount)
    rows = db.query(
        """
        SELECT * FROM packages
         WHERE supplement_id = ? AND status IN ('open', 'empty')
         ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END,
                  COALESCE(opened_at, bought_at, created_at) DESC, id DESC
        """,
        (supplement_id,),
    )
    for pkg in rows:
        if remaining <= 0:
            break
        space = pkg["units_total"] - pkg["units_left"]
        give = min(space, remaining)
        if give <= 0:
            continue
        left = round(pkg["units_left"] + give, 4)
        opened_at = pkg["opened_at"]
        if left < pkg["units_total"]:
            status = "open"
        elif opened_at and opened_at != taken_at:
            status = "open"
        else:
            status, opened_at = "sealed", None
        db.execute(
            "UPDATE packages SET units_left = ?, status = ?, opened_at = ? WHERE id = ?",
            (left, status, opened_at, pkg["id"]),
        )
        remaining -= give


def daily_usage(supplement_id: int) -> float:
    """Durchschnittlicher Verbrauch pro Tag (beruecksichtigt Wochentage)."""
    rows = db.query(
        """
        SELECT p.amount, p.weekdays
          FROM plan p JOIN slots sl ON sl.id = p.slot_id
         WHERE p.supplement_id = ? AND sl.active = 1
        """,
        (supplement_id,),
    )
    total = 0.0
    for row in rows:
        days = sum(1 for c in row["weekdays"] if c.isdigit())
        total += row["amount"] * days / 7
    return round(total, 6)


def _fill(packages: list, stock: float) -> float:
    """Fuellstand 0..1 der nicht leeren Packungen (fuer die Dose auf der Vorrat-Seite)."""
    total = sum(p["units_total"] for p in packages if p["status"] != "empty")
    return round(min(1.0, stock / total), 3) if total else 0.0


def stock_overview() -> list[dict]:
    """Pro Supplement: Vorrat, Tagesverbrauch, Reichweite, Datum leer-am."""
    supplements = db.query(
        "SELECT * FROM supplements ORDER BY active DESC, name COLLATE NOCASE"
    )
    today = db.today()
    out = []
    for sup in supplements:
        packages = db.query(
            """
            SELECT * FROM packages WHERE supplement_id = ?
             ORDER BY CASE status WHEN 'open' THEN 0 WHEN 'sealed' THEN 1 ELSE 2 END,
                      COALESCE(opened_at, bought_at, created_at) DESC, id DESC
            """,
            (sup["id"],),
        )
        stock = sum(p["units_left"] for p in packages if p["status"] != "empty")
        usage = daily_usage(sup["id"])
        days_left = stock / usage if usage > 0 else None
        empty_on = today + timedelta(days=int(days_left)) if days_left is not None else None
        out.append(
            {
                "supplement": dict(sup),
                "packages": [dict(p) for p in packages],
                "open_packages": [dict(p) for p in packages if p["status"] != "empty"],
                "look": look.look(dict(sup)),
                "fill": _fill(packages, stock),
                "stock": round(stock, 2),
                "usage": usage,
                "days_left": None if days_left is None else int(days_left),
                "empty_on": empty_on,
                "plan": [
                    dict(r)
                    for r in db.query(
                        """
                        SELECT p.amount, p.weekdays, sl.name AS slot_name, sl.time AS slot_time
                          FROM plan p JOIN slots sl ON sl.id = p.slot_id
                         WHERE p.supplement_id = ? ORDER BY sl.time
                        """,
                        (sup["id"],),
                    )
                ],
            }
        )
    out.sort(
        key=lambda e: (
            not e["supplement"]["active"],
            e["days_left"] if e["days_left"] is not None else 10**6,
            e["supplement"]["name"].lower(),
        )
    )
    return out


def first_empty(overview: list[dict]) -> dict | None:
    """Das aktive Supplement, das nach Plan als erstes ausgeht."""
    entries = [e for e in overview if e["supplement"]["active"] and e["days_left"] is not None]
    return min(entries, key=lambda e: e["days_left"], default=None)


def low_stock(threshold_days: int, overview: list[dict] | None = None) -> list[dict]:
    return [
        entry
        for entry in (stock_overview() if overview is None else overview)
        if entry["supplement"]["active"]
        and entry["usage"] > 0
        and entry["days_left"] is not None
        and entry["days_left"] <= threshold_days
    ]


# --------------------------------------------------------------------------
# Historie
# --------------------------------------------------------------------------
def history(days: int = 30) -> list[dict]:
    end = db.today()
    start = end - timedelta(days=days - 1)
    rows = db.query(
        """
        SELECT day, COUNT(*) AS total, COALESCE(SUM(taken), 0) AS done
          FROM intakes WHERE day BETWEEN ? AND ?
         GROUP BY day
        """,
        (start.isoformat(), end.isoformat()),
    )
    by_day = {row["day"]: row for row in rows}
    out = []
    for offset in range(days):
        current = start + timedelta(days=offset)
        row = by_day.get(current.isoformat())
        total = row["total"] if row else 0
        done = row["done"] if row else 0
        # missed = nichts genommen; heute gilt erst als verpasst, wenn der Tag vorbei ist
        if not total:
            status = "none"
        elif done >= total:
            status = "full"
        elif current == end:
            status = "open"
        elif done == 0:
            status = "missed"
        else:
            status = "partial"
        out.append(
            {
                "day": current,
                "total": total,
                "done": done,
                "percent": round(done * 100 / total) if total else None,
                "status": status,
                "weekday": WEEKDAY_NAMES[current.weekday()],
            }
        )
    return out


def calendar_weeks(entries: list[dict]) -> list[dict]:
    """Tage aus history() als Kalenderwochen (Spalten) mit je sieben Feldern Mo-So."""
    weeks: list[dict] = []
    for entry in entries:
        weekday = entry["day"].weekday()
        if not weeks or weekday == 0:
            weeks.append({"days": [None] * 7, "month": ""})
        weeks[-1]["days"][weekday] = entry
        if entry["day"].day == 1 or len(weeks) == 1 and not weeks[0]["month"]:
            weeks[-1]["month"] = MONTHS[entry["day"].month - 1][:3]
    # Beginnt gleich nach der ersten Spalte ein neuer Monat, stiessen die Namen aneinander
    if len(weeks) > 1 and weeks[1]["month"]:
        weeks[0]["month"] = ""
    return weeks


def streak() -> int:
    """Anzahl aufeinanderfolgender vollstaendiger Tage (heute zaehlt nur wenn fertig)."""
    today = db.today()
    rows = db.query(
        "SELECT day, COUNT(*) AS total, COALESCE(SUM(taken), 0) AS done "
        "FROM intakes WHERE day BETWEEN ? AND ? GROUP BY day ORDER BY day DESC",
        ((today - timedelta(days=3651)).isoformat(), today.isoformat()),
    )
    count = 0
    expected = today - timedelta(days=1)
    for row in rows:
        complete = row["done"] >= row["total"]
        if row["day"] == today.isoformat():
            count += int(complete)
            continue
        if row["day"] != expected.isoformat() or not complete:
            break
        count += 1
        if count > 3650:
            break
        expected -= timedelta(days=1)
    return count


def longest_streak() -> int:
    """Laengste Reihe vollstaendiger Tage bisher."""
    best = run = 0
    previous = None
    for row in db.query(
        "SELECT day, COUNT(*) AS total, COALESCE(SUM(taken), 0) AS done "
        "FROM intakes WHERE day <= ? GROUP BY day ORDER BY day",
        (db.today().isoformat(),),
    ):
        current = date.fromisoformat(row["day"])
        if row["done"] < row["total"]:
            run = 0
        elif previous is not None and current - previous == timedelta(days=1):
            run += 1
        else:
            run = 1
        previous = current
        best = max(best, run)
    return best


def supplement_rates(days: int) -> list[dict]:
    """Einnahmequote je Supplement in den letzten Tagen, beste zuerst.

    Heute zaehlt nur mit, was schon genommen ist - sonst drueckt der offene Abend die Quote.
    """
    today = db.today()
    rows = db.query(
        """
        SELECT s.id, s.name, s.unit, s.shape, s.color, s.color2,
               COUNT(*) AS total, COALESCE(SUM(i.taken), 0) AS done
          FROM intakes i JOIN supplements s ON s.id = i.supplement_id
         WHERE i.day BETWEEN ? AND ? AND (i.day < ? OR i.taken = 1)
         GROUP BY s.id
        """,
        ((today - timedelta(days=days - 1)).isoformat(), today.isoformat(), today.isoformat()),
    )
    out = [
        {**dict(row), "look": look.look(dict(row)), "percent": round(row["done"] * 100 / row["total"])}
        for row in rows
    ]
    out.sort(key=lambda r: (-r["percent"], r["name"].lower()))
    return out


def pieces_taken() -> float:
    """Alles, was je abgehakt wurde, in Stueck (ohne Pulver und Fluessiges)."""
    row = db.one(
        """
        SELECT COALESCE(SUM(i.amount), 0) AS n
          FROM intakes i JOIN supplements s ON s.id = i.supplement_id
         WHERE i.taken = 1 AND s.unit NOT IN ('Gramm', 'ml', 'Messlöffel', 'Beutel')
        """
    )
    return row["n"]


def comeback(overview: list[dict]) -> dict | None:
    """Nach einer Pause: wie lange sie war und ob der Vorrat fuer den Neustart reicht."""
    today = db.today()
    last = db.one(
        "SELECT MAX(day) AS day FROM intakes WHERE taken = 1 AND day <= ?", (today.isoformat(),)
    )["day"]
    if last is None:
        return None
    if last == db.get_setting("comeback_hidden"):
        return None  # weggeklickt; nach der naechsten Pause kommt die Karte wieder
    last_day = date.fromisoformat(last)
    gap = (today - last_day).days
    if gap < COMEBACK_DAYS:
        return None
    planned = [e for e in overview if e["supplement"]["active"] and e["usage"] > 0]
    if not planned:
        return None
    planned.sort(key=lambda e: e["days_left"])
    return {
        "last_day": last_day,
        "gap": gap,
        "missing": [e["supplement"]["name"] for e in planned if e["days_left"] < 1],
        "first_empty": planned[0],
        "count": len(planned),
    }
