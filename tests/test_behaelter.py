"""Dosen im Vorrat. Claude und das Netz sind hier immer ersetzt."""
import io
import time

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app import behaelter, db, ki

SEEN = {
    "front": {"image": 0, "container": {"x1": 100, "y1": 50, "x2": 500, "y2": 850}, "lid": {"x1": 160, "y1": 50, "x2": 440, "y2": 150},
              "label": {"x1": 100, "y1": 300, "x2": 500, "y2": 780}},
    "flat": None, "body_color": "#111111", "see_through": False, "lid_color": "schwarz", "label_color": "#ffffff",
    "label_text_color": "#222222", "accent_color": "#4a7c3a", "name": "Omega 3", "brand": "Muster", "count": 365,
    "dose": "2 Kapseln täglich", "facts": [{"name": "EPA", "amount": "360 mg"}], "note": "",
}
FOUND = {"found": True, "name": "Omega 3", "brand": "Muster", "count": 365, "dose": "2 täglich",
         "facts": [{"name": "DHA", "amount": "240 mg"}], "pages": ["https://shop.example/omega"], "note": ""}


def foto() -> Image.Image:
    image = Image.new("RGB", (600, 900), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((100, 50, 500, 850), fill="#111111")
    draw.rectangle((100, 300, 500, 780), fill="#f4f4f4")
    draw.rectangle((290, 400, 310, 700), fill="#cc0000")
    return image


def jpeg(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", quality=95)
    return out.getvalue()


def warten(client, sup_id: int) -> dict:
    for _ in range(100):
        stand = client.get(f"/api/behaelter/{sup_id}").json()
        if not stand["running"]:
            return stand
        time.sleep(0.02)
    raise AssertionError("Suche wird nicht fertig")


@pytest.fixture
def claude(monkeypatch):
    monkeypatch.setattr(ki, "available", lambda: True)
    monkeypatch.setattr(ki, "search", lambda product: FOUND)
    monkeypatch.setattr(ki, "look_at", lambda product, photos: SEEN)
    monkeypatch.setattr(behaelter, "_collect", lambda pages, words: [foto()])


def test_abwickeln_haelt_die_mitte_und_dehnt_den_rand():
    flat = np.asarray(behaelter.unroll(foto(), (100, 50, 500, 850), (100, 300, 500, 780))).astype(int)
    rot = np.where(flat[200, :, 0] - flat[200, :, 1] > 100)[0]
    assert abs(rot.mean() - flat.shape[1] / 2) < 3
    # 20 von 400 px in der Mitte sind 0,1 rad von 2,51 rad
    assert abs(len(rot) / flat.shape[1] - 0.1 / 2.513) < 0.01


def test_masse_und_farben():
    data, label = behaelter.build(SEEN, [foto()], FOUND)
    assert data["shape"] == {"height": 2.0, "lid_width": 0.7, "lid_height": 0.25, "label_top": 0.3125, "label_bottom": 0.9125}
    assert data["lid_color"] == "#222222"          # "schwarz" ist keine Farbe
    assert data["facts"] == [{"name": "DHA", "amount": "240 mg"}]
    assert Image.open(io.BytesIO(label)).height > 400


def test_suche_landet_im_vorrat(client, anlegen, claude):
    sup = anlegen()
    assert client.post(f"/api/behaelter/{sup['id']}/suchen", data={"hint": "365 Stück"}).json()["running"]
    stand = warten(client, sup["id"])
    assert stand["error"] == "" and stand["container"]["brand"] == "Muster"
    bild = client.get(stand["container"]["label"])
    assert bild.headers["content-type"] == "image/jpeg"
    assert stand["container"]["label"] in client.get("/vorrat").text
    assert client.delete(f"/api/behaelter/{sup['id']}").status_code == 200
    assert client.get(f"/api/behaelter/{sup['id']}").json()["container"] is None


def test_nicht_gefunden_sagt_warum(client, anlegen, claude, monkeypatch):
    monkeypatch.setattr(ki, "search", lambda product: {**FOUND, "found": False, "note": "Welche Marke ist es?"})
    sup = anlegen()
    client.post(f"/api/behaelter/{sup['id']}/suchen")
    assert warten(client, sup["id"])["error"] == "Welche Marke ist es?"


def test_eigenes_foto(client, anlegen, claude):
    sup = anlegen()
    url = f"/api/behaelter/{sup['id']}/foto"
    assert client.post(url, files={"image": ("x.jpg", b"kein bild", "image/jpeg")}).status_code == 400
    assert client.post(url, files={"image": ("x.jpg", jpeg(foto()), "image/jpeg")}).status_code == 200
    assert warten(client, sup["id"])["container"]["origin"] == "foto"


def test_ohne_schluessel_und_unbekannt(client, anlegen):
    assert client.post(f"/api/behaelter/{anlegen()['id']}/suchen").status_code == 503
    assert client.get("/api/behaelter/99999").status_code == 404


def test_loeschen_nimmt_die_dose_mit(client, anlegen):
    sup = anlegen()
    behaelter.save(sup["id"], *behaelter.build(SEEN, [foto()]), "foto")
    client.post(f"/supplemente/{sup['id']}/loeschen")
    assert db.one("SELECT COUNT(*) AS n FROM containers")["n"] == 0


@pytest.mark.parametrize("url", [
    "http://example.com/a", "https://127.0.0.1/a", "https://localhost/a", "https://10.0.0.5/a", "https://169.254.169.254/latest",
    "https://[::1]/a", "https://example.com:8443/a", "https://user:pw@example.com/a", "file:///etc/passwd",
])
def test_abruf_nur_oeffentlich_und_https(url):
    with pytest.raises(ValueError):
        behaelter.fetch(url, 1000)


def test_fotos_aus_der_shopseite():
    seite = """<script type="application/ld+json">{"@graph":[{"@type":"Product","image":["/a/dose.jpg"],"brand":{"@type":"Brand","image":"/marke.jpg"}}]}</script>
      <meta property="og:image" content="https://x.example/logo.svg">
      <img alt="Omega 3 Dose" src="https://x.example/klein/dose.jpg"><img alt="Omega 3 hinten" src="hinten.jpg?w=1&amp;h=2"><img alt="Banner" src="banner.jpg">"""
    assert behaelter.photo_urls(seite, "https://x.example/p/1", ["omega"]) == [
        "https://x.example/a/dose.jpg", "https://x.example/p/hinten.jpg?w=1&h=2"]
