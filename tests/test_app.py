import json
import re
from datetime import timedelta

import pytest

from app import db, services


def tage(sup, muster):
    """muster wie '110': Einnahmen der letzten Tage, das letzte Zeichen ist gestern."""
    slot = db.one("SELECT id FROM slots ORDER BY time LIMIT 1")["id"]
    for i, zeichen in enumerate(reversed(muster), start=1):
        db.execute(
            "INSERT INTO intakes (day, slot_id, supplement_id, amount, taken) VALUES (?, ?, ?, 1, ?)",
            ((db.today() - timedelta(days=i)).isoformat(), slot, sup["id"], int(zeichen)),
        )


@pytest.mark.parametrize("pfad", ["/", "/supplemente", "/supplemente?neu=1", "/vorrat", "/gewicht",
                                  "/verlauf", "/verlauf?days=180", "/einstellungen", "/box/mo", "/box/so"])
def test_seiten_leer_und_gefuellt(client, anlegen, pfad):
    assert client.get(pfad).status_code == 200
    sup = anlegen(name="Zink <b>&'\"")
    tage(sup, "110")
    antwort = client.get(pfad)
    assert antwort.status_code == 200
    assert "Zink <b>" not in antwort.text


def test_schale_bekommt_gueltige_daten(client, anlegen):
    anlegen(name="Omega </script>", amount="2")
    anlegen(name="Creatine", amount="3", unit="Tablette")
    html = client.get("/").text
    daten = json.loads(re.search(r'id="schale-daten">(.*?)</script>', html, re.S).group(1))
    assert {(d["shape"], d["anzahl"], d["taken"]) for d in daten} == {("softgel", 2, False), ("oblong", 3, False)}
    assert "3 Tabletten" in {d["text"] for d in daten}


def test_abhaken_bucht_vorrat_und_zurueck(client, anlegen):
    sup = anlegen(amount="2")
    client.post("/vorrat/packung", data={"supplement_id": sup["id"], "units_total": "10"})
    client.get("/")
    eintrag = db.one("SELECT id FROM intakes")["id"]
    rest = lambda: db.one("SELECT units_left FROM packages")["units_left"]  # noqa: E731
    daten = client.post(f"/api/intake/{eintrag}/toggle").json()
    assert daten["taken"] and daten["stats"] == {"total": 1, "done": 1, "open": 0, "percent": 100}
    assert daten["streak"] == 1
    assert rest() == 8
    assert client.post(f"/api/intake/{eintrag}/toggle").json()["taken"] is False
    assert rest() == 10


def test_ferne_tage_legen_nichts_an(client, anlegen):
    anlegen()
    client.get("/?day=2099-01-01")
    spaetester = db.one("SELECT MAX(day) AS d FROM intakes")["d"]
    assert spaetester <= (db.today() + timedelta(days=services.MAX_DAYS_AHEAD)).isoformat()


def test_serien(client, anlegen):
    sup = anlegen()
    tage(sup, "1110110")
    assert services.longest_streak() == 3
    assert services.streak() == 0


def test_neustart_nur_nach_pause(client, anlegen):
    sup = anlegen(amount="1")
    tage(sup, "11000")
    assert services.comeback(services.stock_overview())["gap"] == 4
    assert services.comeback(services.stock_overview())["missing"] == ["Omega 3"]
    client.post("/vorrat/packung", data={"supplement_id": sup["id"], "units_total": "30"})
    assert services.comeback(services.stock_overview())["missing"] == []
    assert "Bereit für den Neustart" in client.get("/").text
    client.post(f"/api/slot/{db.one('SELECT slot_id FROM plan')['slot_id']}/done")
    assert services.comeback(services.stock_overview()) is None


def test_neustart_weggeklickt_bis_zur_naechsten_pause(client, anlegen):
    sup = anlegen()
    tage(sup, "100000000")
    assert 'id="neustart-zu"' in client.get("/").text
    assert client.post("/api/neustart/ausblenden").status_code == 200
    assert 'id="neustart"' not in client.get("/").text
    db.execute("UPDATE intakes SET taken = 1 WHERE day = ?", ((db.today() - timedelta(days=5)).isoformat(),))
    assert 'id="neustart"' in client.get("/").text


def test_quote_zaehlt_offenen_tag_nicht(client, anlegen):
    sup = anlegen()
    tage(sup, "1100")
    client.get("/")
    assert services.supplement_rates(30)[0]["percent"] == 50


def test_kalender_wochen(client, anlegen):
    tage(anlegen(), "1")
    wochen = services.calendar_weeks(services.history(30))
    assert sum(1 for w in wochen for d in w["days"] if d) == 30
    assert all(d["day"].weekday() == i for w in wochen for i, d in enumerate(w["days"]) if d)


def test_aussehen_speichern(client, anlegen):
    sup = anlegen(name="Test", shape="tablette", color="#abcdef", color2="kaputt")
    assert (sup["shape"], sup["color"], sup["color2"]) == ("tablette", "#abcdef", "")


def test_nutzen_steht_auf_der_karte(client, anlegen):
    sup = anlegen(name="Test", benefit="Gut für\n <b>Knochen</b>")
    assert sup["benefit"] == "Gut für <b>Knochen</b>"
    assert "Gut für &lt;b&gt;Knochen" in client.get("/supplemente").text


def test_gewicht_schnittstelle_fuer_essen(client):
    """Die Essens-App liest measurements[].day und weight_kg."""
    tag = db.today().isoformat()
    assert client.post("/api/gewicht", json={"day": tag, "weight_kg": 70.5}).status_code == 200
    zeile = client.get("/api/gewicht").json()["measurements"][0]
    assert (zeile["day"], zeile["weight_kg"]) == (tag, 70.5)


def test_statische_dateien_mit_kennung_bleiben_im_cache(client):
    html = client.get("/").text
    pfad = re.search(r'"pillen": "([^"]+)"', html).group(1)
    assert "immutable" in client.get(pfad).headers["cache-control"]
    assert "immutable" not in client.get("/static/pillen.js").headers.get("cache-control", "")
