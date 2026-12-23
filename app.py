
import os
import re
import json
import hmac
import hashlib
import sqlite3
import ipaddress
from datetime import datetime, timezone
from urllib.parse import parse_qsl

import requests
from flask import Flask, request, jsonify, Response
from werkzeug.middleware.proxy_fix import ProxyFix

app = Flask(__name__)

# Настройки Render
BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
DATABASE = os.environ.get("DATABASE_PATH", "/tmp/visits.db")
DESTINATION = "https://t.me/incolex"

# Render работает через прокси
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)


def notify(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    response = requests.post(
        url,
        json={"chat_id": CHAT_ID, "text": message},
        timeout=15,
    )
    response.raise_for_status()


def verify_telegram_data(init_data):
    try:
        values = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = values.pop("hash", None)

        if not received_hash:
            return None

        # Проверяем подпись Telegram
        secret_key = hmac.new(
            BOT_TOKEN.encode(),
            b"WebAppData",
            hashlib.sha256,
        ).digest()

        data_check_string = "\n".join(
            f"{key}={value}"
            for key, value in sorted(values.items())
        )

        calculated_hash = hmac.new(
            secret_key,
            data_check_string.encode(),
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(calculated_hash, received_hash):
            return None

        # Проверяем свежесть данных
        auth_date = int(values.get("auth_date", "0"))
        now = int(datetime.now(timezone.utc).timestamp())

        if auth_date <= 0 or now - auth_date > 86400 or auth_date > now + 60:
            return None

        user = json.loads(values.get("user", "{}"))

        if not user.get("id"):
            return None

        return user

    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def get_ip_location(ip):
    """Получаем приблизительную страну и город по IP."""
    try:
        address = ipaddress.ip_address(ip)

        if not address.is_global:
            return "не определено", "не определён"

        response = requests.get(
            f"https://ipwho.is/{ip}",
            params={"fields": "success,country,city"},
            timeout=5,
        )
        response.raise_for_status()
        data = response.json()

        if data.get("success"):
            return (
                data.get("country") or "не определена",
                data.get("city") or "не определён",
            )

    except (ValueError, requests.RequestException):
        app.logger.exception("Не удалось определить геолокацию IP")

    return "не определена", "не определён"


def get_device_info(user_agent):
    """Извлекаем модель и ОС, если они доступны в User-Agent."""
    ua = user_agent[:500]

    # Telegram Android: модель; Android версия
    match = re.search(
        r"Telegram-Android/[^ ]+\s+\(([^;]+);\s*([^;]+);",
        ua,
    )

    if match:
        return match.group(1).strip(), match.group(2).strip()

    if "iPhone" in ua:
        return "iPhone (модель не указана)", "iOS"

    if "iPad" in ua:
        return "iPad (модель не указана)", "iPadOS"

    if "Android" in ua:
        return "Android (модель не указана)", "Android"

    if "Windows" in ua:
        return "Модель не определяется", "Windows"

    if "Mac OS" in ua or "Macintosh" in ua:
        return "Модель не определяется", "macOS"

    if "Linux" in ua:
        return "Модель не определяется", "Linux"

    return "не определено", "не определена"


@app.get("/")
def home():
    page = """
    <!DOCTYPE html>
    <html lang="ru">
    <head>
      <meta charset="UTF-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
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
        }
      </style>
    </head>
    <body>
      <h2>Переход в Telegram</h2>
      <p id="info">
        Нажмите кнопку ниже, чтобы перейти в Telegram-канал.
      </p>
      <button id="continue">Продолжить</button>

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

        button.addEventListener("click", async () => {
          button.disabled = true;
          button.textContent = "Загрузка...";

          try {
            const response = await fetch("/visit", {
              method: "POST",
              headers: {"Content-Type": "application/json"},
              body: JSON.stringify({
                initData: tg.initData,
                platform: tg.platform || "не определена",
                userAgent: navigator.userAgent || ""
              })
            });

            if (!response.ok) {
              throw new Error("Не удалось проверить данные Telegram");
            }

            window.location.href = "https://t.me/incolex";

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

    # Проверяем настоящие данные Telegram
    user = verify_telegram_data(data.get("initData", ""))

    if not user:
        return jsonify({"error": "Данные Telegram не прошли проверку"}), 403

    visited_at = datetime.now(timezone.utc).astimezone().strftime(
        "%d.%m.%Y %H:%M:%S %Z"
    )

    # Данные платформы и устройства поступают от клиента
    platform = str(data.get("platform", "не определена"))[:50]
    user_agent = str(data.get("userAgent", ""))[:500]

    device, operating_system = get_device_info(user_agent)

    # Приблизительная геолокация по IP
    ip = request.remote_addr or ""
    country, city = get_ip_location(ip)

    username = (
        "@" + user["username"]
        if user.get("username")
        else "не установлен"
    )

    full_name = " ".join(
        part for part in [
            user.get("first_name", ""),
            user.get("last_name", "")
        ] if part
    ) or "не указано"

    language = user.get("language_code", "не определён")

    premium = (
        "Да" if user.get("is_premium") is True
        else "Нет" if user.get("is_premium") is False
        else "неизвестно"
    )

    message = (
        "🔔 Новый переход по ссылке!\n\n"
        f"🕒 Время: {visited_at}\n"
        f"👤 Имя: {full_name}\n"
        f"🔗 Username: {username}\n"
        f"🆔 Telegram ID: {user['id']}\n\n"
        f"🌍 Страна: {country}\n"
        f"🏙 Город: {city}\n"
        f"🗣 Язык Telegram: {language}\n"
        f"⭐ Telegram Premium: {premium}\n\n"
        f"📱 Платформа Telegram: {platform}\n"
        f"💻 Устройство: {device}\n"
        f"⚙️ Операционная система: {operating_system}\n"
        "ℹ️ Геолокация приблизительная, устройство определяется по доступным данным."
    )

    try:
        notify(message)
    except requests.RequestException:
        app.logger.exception("Ошибка отправки уведомления")

    with sqlite3.connect(DATABASE) as db:
        db.execute(
            "INSERT INTO visits (visited_at) VALUES (?)",
            (visited_at,),
        )

    return jsonify({"status": "ok"})


@app.get("/count")
def count():
    with sqlite3.connect(DATABASE) as db:
        total = db.execute(
            "SELECT COUNT(*) FROM visits"
        ).fetchone()[0]

    return jsonify({"visits": total})


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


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
