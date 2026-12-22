import os
import sqlite3
from datetime import datetime, timezone

import requests
from flask import Flask, redirect, jsonify

app = Flask(__name__)

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
DATABASE = os.environ.get("DATABASE_PATH", "/tmp/visits.db")
DESTINATION = "https://t.me/incolex"


def notify(message: str) -> None:
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    response = requests.post(
        url,
        json={"chat_id": CHAT_ID, "text": message},
        timeout=15,
    )
    response.raise_for_status()


def init_db() -> None:
    with sqlite3.connect(DATABASE) as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visited_at TEXT NOT NULL
            )
            """
        )


@app.get("/")
def track():
    visited_at = datetime.now(timezone.utc).astimezone().strftime("%d.%m.%Y %H:%M:%S %Z")
    with sqlite3.connect(DATABASE) as db:
        db.execute(
            "INSERT INTO visits (visited_at) VALUES (?)",
            (visited_at,),
        )

    try:
        notify(f"🔔 Переход по твоей ссылке!\n🕒 {visited_at}")
    except requests.RequestException:
        app.logger.exception("Не удалось отправить уведомление в Telegram")

    return redirect(DESTINATION, code=302)


@app.get("/count")
def count():
    with sqlite3.connect(DATABASE) as db:
        total = db.execute("SELECT COUNT(*) FROM visits").fetchone()[0]
    return jsonify({"visits": total})


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


init_db()

if __name__ == "__main__":
    from waitress import serve
    serve(app, host="0.0.0.0", port=int(os.environ.get("PORT", "10000")))
