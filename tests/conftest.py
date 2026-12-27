"""Jeder Lauf nutzt eine leere Datenbank im Temp-Ordner; Telegram, Zentrale und authgate sind aus."""
import os
import tempfile

for key in ("SUPBOT_TELEGRAM_TOKEN", "SUPBOT_TELEGRAM_CHAT_ID", "SUPBOT_ZENTRALE_TOKEN",
            "SUPBOT_AUTHGATE_URL", "SUPBOT_PASSWORD"):
    os.environ[key] = ""
os.environ["SUPBOT_DATA_DIR"] = tempfile.mkdtemp(prefix="supbot-test-")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import config, db, main  # noqa: E402

assert not config.TELEGRAM_TOKEN and not config.ZENTRALE_TOKEN


@pytest.fixture(scope="session")
def client():
    with TestClient(main.app, follow_redirects=False) as c:
        yield c


@pytest.fixture(autouse=True)
def leer(client):
    for table in ("intakes", "plan", "packages", "supplements", "measurements", "weight_reminders"):
        db.execute(f"DELETE FROM {table}")
    db.set_setting("comeback_hidden", "")


@pytest.fixture
def anlegen(client):
    def _anlegen(name="Omega 3", amount="2", **felder):
        slot = db.one("SELECT id FROM slots ORDER BY time LIMIT 1")["id"]
        daten = {"name": name, "unit": "Kapsel", f"slot_{slot}": "1", f"amount_{slot}": amount,
                 f"days_{slot}": list("1234567"), **felder}
        assert client.post("/supplemente/speichern", data=daten).status_code == 303
        return db.one("SELECT * FROM supplements WHERE name = ?", (name,))
    return _anlegen
