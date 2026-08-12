"""
Хранение лидов: SQLite + выгрузка в CSV.
Таблица leads — по одной строке на пользователя.
"""

import sqlite3
import csv
import os
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "leads.db")
CSV_PATH = os.path.join(os.path.dirname(__file__), "leads.csv")


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with _conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS leads (
                user_id     INTEGER PRIMARY KEY,
                username    TEXT,
                full_name   TEXT,
                phone       TEXT,
                interest    TEXT,
                subscribed  INTEGER DEFAULT 0,
                consent     INTEGER DEFAULT 0,
                created_at  TEXT,
                updated_at  TEXT
            )
        """)
        # Миграция: добавляем колонку consent в уже существующую базу.
        cols = [r["name"] for r in c.execute("PRAGMA table_info(leads)").fetchall()]
        if "consent" not in cols:
            c.execute("ALTER TABLE leads ADD COLUMN consent INTEGER DEFAULT 0")


def mark_consent(user_id: int, value: bool):
    with _conn() as c:
        c.execute("UPDATE leads SET consent=? WHERE user_id=?", (1 if value else 0, user_id))
        _touch(c, user_id)


def upsert_user(user_id: int, username: str, full_name: str):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _conn() as c:
        exists = c.execute("SELECT 1 FROM leads WHERE user_id=?", (user_id,)).fetchone()
        if exists:
            c.execute("UPDATE leads SET username=?, full_name=?, updated_at=? WHERE user_id=?",
                      (username, full_name, now, user_id))
        else:
            c.execute("""INSERT INTO leads (user_id, username, full_name, created_at, updated_at)
                         VALUES (?,?,?,?,?)""",
                      (user_id, username, full_name, now, now))


def _touch(c, user_id):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute("UPDATE leads SET updated_at=? WHERE user_id=?", (now, user_id))


def update_phone(user_id: int, phone: str):
    with _conn() as c:
        c.execute("UPDATE leads SET phone=? WHERE user_id=?", (phone, user_id))
        _touch(c, user_id)


def update_interest(user_id: int, interest: str):
    with _conn() as c:
        c.execute("UPDATE leads SET interest=? WHERE user_id=?", (interest, user_id))
        _touch(c, user_id)


def mark_subscribed(user_id: int, value: bool):
    with _conn() as c:
        c.execute("UPDATE leads SET subscribed=? WHERE user_id=?", (1 if value else 0, user_id))
        _touch(c, user_id)


def get_user(user_id: int):
    with _conn() as c:
        row = c.execute("SELECT * FROM leads WHERE user_id=?", (user_id,)).fetchone()
        return dict(row) if row else None


def stats():
    with _conn() as c:
        total = c.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
        with_phone = c.execute("SELECT COUNT(*) FROM leads WHERE phone IS NOT NULL AND phone<>''").fetchone()[0]
        subscribed = c.execute("SELECT COUNT(*) FROM leads WHERE subscribed=1").fetchone()[0]
        return total, with_phone, subscribed


def export_csv() -> str:
    """Выгружает всех лидов в CSV (для Excel/Google Sheets). Возвращает путь к файлу."""
    with _conn() as c:
        rows = c.execute("""SELECT user_id, full_name, username, phone, interest,
                                   subscribed, consent, created_at
                            FROM leads ORDER BY created_at DESC""").fetchall()
    with open(CSV_PATH, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["ID", "Имя", "Username", "Телефон", "Интерес", "Подписан", "Согласие", "Дата"])
        for r in rows:
            w.writerow([
                r["user_id"], r["full_name"], r["username"], r["phone"],
                r["interest"], "да" if r["subscribed"] else "нет",
                "да" if r["consent"] else "нет", r["created_at"],
            ])
    return CSV_PATH
