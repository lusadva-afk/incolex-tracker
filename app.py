
import os
import sqlite3
import json
import hmac
import hashlib
from urllib.parse import parse_qsl
from datetime import datetime, timezone

import requests
from flask import Flask, jsonify, request, Response

app = Flask(__name__)

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
DATABASE = os.environ.get("DATABASE_PATH", "/tmp/visits.db")
DESTINATION = "https://t.me/inthecrematorium"


def notify(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    response = requests.post(
        url,
        json={
            "chat_id": CHAT_ID,
            "text": message
        },
        timeout=15,
    )

    response.raise_for_status()


def verify_telegram_data(init_data):
    try:
        values = dict(parse_qsl(
            init_data,
            keep_blank_values=True
        ))

        received_hash = values.pop("hash", None)

        if not received_hash:
            return None

        data_check_string = "\n".join(
            f"{key}={value}"
            for key, value in sorted(values.items())
        )

        secret_key = hmac.new(
            b"WebAppData",
            BOT_TOKEN.encode(),
            hashlib.sha256,
        ).digest()

        calculated_hash = hmac.new(
            secret_key,
            data_check_string.encode(),
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(
            calculated_hash,
            received_hash
        ):
            return None

        user = json.loads(values.get("user", "{}"))

        if not user.get("id"):
            return None

        return user

    except (ValueError, TypeError, json.JSONDecodeError):
        return None


@app.get("/")
def home():
    page = """
    <!DOCTYPE html>
    <html lang="ru">

    <head>
      <meta charset="UTF-8">

      <meta
        name="viewport"
        content="width=device-width, initial-scale=1"
      >

      <script src="https://telegram.org/js/telegram-web-app.js"></script>

      <title>Переход в Telegram</title>

      <style>
        body {
          font-family: Arial, sans-serif;
          text-align: center;
          padding: 35px 20px;
          background: #f3f5f7;
          color: #222;
        }

        button {
          padding: 14px 28px;
          border: 0;
          border-radius: 12px;
          background: #2481cc;
          color: white;
          font-size: 17px;
          cursor: pointer;
        }

        button:disabled {
          opacity: 0.6;
        }

        a {
          color: #2481cc;
        }
      </style>
    </head>

    <body>

      <h2>Переход в Telegram</h2>

      <p id="info">
        Нажмите кнопку ниже, чтобы перейти в Telegram-канал.
      </p>

      <button id="continue">
        Продолжить
      </button>

      <script>
        const tg = window.Telegram.WebApp;

        tg.ready();

        const button = document.getElementById("continue");
        const info = document.getElementById("info");

        if (!tg.initData) {
          info.textContent =
            "Откройте эту ссылку внутри Telegram, чтобы продолжить.";

          button.style.display = "none";
        }

        const sleep = ms =>
          new Promise(resolve => setTimeout(resolve, ms));


        async function waitForServer() {
          for (let attempt = 1; attempt <= 24; attempt++) {

            info.textContent =
              attempt === 1
                ? "Подключаемся..."
                : "Подождите, загружаем приложение...";

            try {
              const response = await fetch(
                "/health?t=" + Date.now(),
                {
                  cache: "no-store"
                }
              );

              if (response.ok) {
                const result = await response.json();

                if (result.status === "ok") {
                  return true;
                }
              }

            } catch (error) {
              // Сервер ещё запускается
            }

            await sleep(2500);
          }

          return false;
        }


        button.addEventListener("click", async () => {

          button.disabled = true;
          button.textContent = "Подождите...";

          try {

            info.textContent = "Проверяем соединение...";

            const ready = await waitForServer();

            if (!ready) {
              throw new Error(
                "Сервер пока не отвечает. Попробуйте ещё раз."
              );
            }


            info.textContent = "Проверяем данные Telegram...";

            const response = await fetch("/visit", {
              method: "POST",

              headers: {
                "Content-Type": "application/json"
              },

              body: JSON.stringify({
                initData: tg.initData
              })
            });


            if (!response.ok) {
              throw new Error(
                "Не удалось проверить данные Telegram."
              );
            }


            info.textContent = "Открываем канал...";

            window.location.replace(
              "https://t.me/inthecrematorium"
            );


          } catch (error) {

            info.textContent = error.message;

            button.disabled = false;
            button.textContent = "Попробовать ещё раз";

          }

        });

      </script>

    </body>
    </html>
    """

    return Response(page, mimetype="text/html")


@app.post("/visit")
def visit():

    data = request.get_json(silent=True) or {}

    user = verify_telegram_data(
        data.get("initData", "")
    )

    if not user:
        return jsonify({
            "error": "Данные Telegram не прошли проверку"
        }), 403


    visited_at = datetime.now(
        timezone.utc
    ).astimezone().strftime(
        "%d.%m.%Y %H:%M:%S %Z"
    )


    with sqlite3.connect(DATABASE) as db:
        db.execute(
            "INSERT INTO visits (visited_at) VALUES (?)",
            (visited_at,),
        )


    username = (
        "@" + user["username"]
        if user.get("username")
        else "не установлен"
    )


    message = (
        "🔔 Новый переход по ссылке!\n"
        f"🕒 Время: {visited_at}\n"
        f"🆔 Telegram ID: {user['id']}\n"
        f"👤 Username: {username}\n"
        f"Имя: {user.get('first_name', 'не указано')}"
    )


    try:
        notify(message)

    except requests.RequestException:
        app.logger.exception(
            "Ошибка отправки уведомления"
        )


    return jsonify({
        "status": "ok"
    })


@app.get("/count")
def count():

    with sqlite3.connect(DATABASE) as db:
        total = db.execute(
            "SELECT COUNT(*) FROM visits"
        ).fetchone()[0]

    return jsonify({
        "visits": total
    })


@app.get("/health")
def health():

    return jsonify({
        "status": "ok"
    })


with sqlite3.connect(DATABASE) as db:
    db.execute("""
        CREATE TABLE IF NOT EXISTS visits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            visited_at TEXT NOT NULL
        )
    """)


if __name__ == "__main__":

    from waitress import serve

    serve(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "10000"))
    )
