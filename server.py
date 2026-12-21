#!/usr/bin/env python3
"""水槽管理 - small server + SQLite, Python standard library only.

Usage:
    python3 server.py

Environment variables:
    PORT               listen port (default 8080)
    HOST               bind address (default 0.0.0.0)
    AQUARIUM_DB        SQLite file path (default ./aquarium.db next to this file)
    AQUARIUM_PASSWORD  if set, require HTTP Basic auth (any username, this password)
"""
import base64
import hmac
import json
import os
import re
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("AQUARIUM_DB", BASE / "aquarium.db"))
SEED_PATH = BASE / "seed.json"
INDEX_PATH = BASE / "static" / "index.html"
FAVICON_PATH = BASE / "static" / "favicon.ico"
PASSWORD = os.environ.get("AQUARIUM_PASSWORD", "")

SCHEMA = """
CREATE TABLE IF NOT EXISTS tanks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    has_filter INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS creatures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    species TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    tank_id INTEGER REFERENCES tanks(id)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'その他',
    detail TEXT NOT NULL DEFAULT '',
    creature_id INTEGER REFERENCES creatures(id),
    tank_id INTEGER REFERENCES tanks(id)
);
CREATE TABLE IF NOT EXISTS maintenance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tank_id INTEGER NOT NULL REFERENCES tanks(id),
    kind TEXT NOT NULL CHECK (kind IN ('water_change', 'filter_change')),
    date TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);
"""


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = connect()
    conn.executescript(SCHEMA)
    empty = conn.execute("SELECT COUNT(*) FROM tanks").fetchone()[0] == 0
    if empty and SEED_PATH.exists():
        seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
        for t in seed.get("tanks", []):
            conn.execute(
                "INSERT INTO tanks (id, name, note, has_filter) VALUES (?, ?, ?, ?)",
                (t["id"], t["name"], t.get("note", ""), 1 if t.get("hasFilter") else 0),
            )
        for c in seed.get("creatures", []):
            conn.execute(
                "INSERT INTO creatures (id, species, count, detail, note, tank_id)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (c["id"], c["species"], c.get("count", 0), c.get("detail", ""),
                 c.get("note", ""), c.get("tankId")),
            )
        for e in seed.get("events", []):
            conn.execute(
                "INSERT INTO events (id, date, type, detail, creature_id, tank_id)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (e["id"], e["date"], e.get("type", "その他"), e.get("detail", ""),
                 e.get("creatureId"), e.get("tankId")),
            )
        for m in seed.get("maintenance", []):
            conn.execute(
                "INSERT INTO maintenance (id, tank_id, kind, date, note)"
                " VALUES (?, ?, ?, ?, ?)",
                (m["id"], m["tankId"], m["kind"], m["date"], m.get("note", "")),
            )
        print(f"Seeded database from {SEED_PATH.name}", file=sys.stderr)
    conn.commit()
    conn.close()


def overview(conn):
    tanks = [
        {"id": r["id"], "name": r["name"], "note": r["note"],
         "hasFilter": bool(r["has_filter"])}
        for r in conn.execute("SELECT * FROM tanks ORDER BY name")
    ]
    creatures = [
        {"id": r["id"], "species": r["species"], "count": r["count"],
         "detail": r["detail"], "note": r["note"], "tankId": r["tank_id"]}
        for r in conn.execute("SELECT * FROM creatures ORDER BY id")
    ]
    events = [
        {"id": r["id"], "date": r["date"], "type": r["type"], "detail": r["detail"],
         "creatureId": r["creature_id"], "tankId": r["tank_id"]}
        for r in conn.execute("SELECT * FROM events ORDER BY date DESC, id DESC")
    ]
    maintenance = [
        {"id": r["id"], "tankId": r["tank_id"], "kind": r["kind"],
         "date": r["date"], "note": r["note"]}
        for r in conn.execute("SELECT * FROM maintenance ORDER BY date DESC, id DESC")
    ]
    return {"tanks": tanks, "creatures": creatures,
            "events": events, "maintenance": maintenance}


# table -> (columns accepted from JSON body, json key -> column)
RESOURCES = {
    "tanks": {"name": "name", "note": "note", "hasFilter": "has_filter"},
    "creatures": {"species": "species", "count": "count", "detail": "detail",
                  "note": "note", "tankId": "tank_id"},
    "events": {"date": "date", "type": "type", "detail": "detail",
               "creatureId": "creature_id", "tankId": "tank_id"},
    "maintenance": {"tankId": "tank_id", "kind": "kind", "date": "date", "note": "note"},
}
REQUIRED = {
    "tanks": ["name"],
    "creatures": ["species"],
    "events": ["date"],
    "maintenance": ["tankId", "kind", "date"],
}


def clean_value(key, value):
    if key == "hasFilter":
        return 1 if value else 0
    if key == "count":
        return int(value or 0)
    if key in ("tankId", "creatureId"):
        return int(value) if value not in (None, "") else None
    return "" if value is None else str(value)


class Handler(BaseHTTPRequestHandler):
    server_version = "AquariumManager/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def authorized(self):
        if not PASSWORD:
            return True
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(header[6:]).decode("utf-8")
        except Exception:
            return False
        _, _, password = decoded.partition(":")
        return hmac.compare_digest(password, PASSWORD)

    def send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def handle_all(self, method):
        if not self.authorized():
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="aquarium"')
            self.end_headers()
            return
        path = self.path.split("?", 1)[0]
        try:
            if method == "GET" and path == "/favicon.ico":
                if not FAVICON_PATH.exists():
                    self.send_json({"error": "not found"}, 404)
                    return
                body = FAVICON_PATH.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/x-icon")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                self.wfile.write(body)
                return
            if method == "GET" and path in ("/", "/index.html"):
                body = INDEX_PATH.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            conn = connect()
            try:
                if method == "GET" and path == "/api/overview":
                    self.send_json(overview(conn))
                    return
                m = re.fullmatch(r"/api/(tanks|creatures|events|maintenance)(?:/(\d+))?", path)
                if not m:
                    self.send_json({"error": "not found"}, 404)
                    return
                table, row_id = m.group(1), m.group(2)
                fields = RESOURCES[table]
                if method == "POST" and row_id is None:
                    data = self.read_json()
                    for key in REQUIRED[table]:
                        if data.get(key) in (None, ""):
                            self.send_json({"error": f"{key} is required"}, 400)
                            return
                    cols = [fields[k] for k in fields if k in data]
                    vals = [clean_value(k, data[k]) for k in fields if k in data]
                    cur = conn.execute(
                        f"INSERT INTO {table} ({', '.join(cols)})"
                        f" VALUES ({', '.join('?' * len(cols))})", vals)
                    conn.commit()
                    self.send_json({"id": cur.lastrowid}, 201)
                    return
                if method == "PUT" and row_id is not None:
                    data = self.read_json()
                    cols = [fields[k] for k in fields if k in data]
                    if not cols:
                        self.send_json({"error": "no fields"}, 400)
                        return
                    vals = [clean_value(k, data[k]) for k in fields if k in data]
                    cur = conn.execute(
                        f"UPDATE {table} SET {', '.join(c + ' = ?' for c in cols)}"
                        " WHERE id = ?", vals + [int(row_id)])
                    conn.commit()
                    if cur.rowcount == 0:
                        self.send_json({"error": "not found"}, 404)
                    else:
                        self.send_json({"ok": True})
                    return
                if method == "DELETE" and row_id is not None:
                    cur = conn.execute(f"DELETE FROM {table} WHERE id = ?", (int(row_id),))
                    conn.commit()
                    if cur.rowcount == 0:
                        self.send_json({"error": "not found"}, 404)
                    else:
                        self.send_json({"ok": True})
                    return
                self.send_json({"error": "method not allowed"}, 405)
            finally:
                conn.close()
        except (ValueError, json.JSONDecodeError) as e:
            self.send_json({"error": str(e)}, 400)
        except sqlite3.IntegrityError as e:
            self.send_json({"error": str(e)}, 400)

    def do_GET(self):
        self.handle_all("GET")

    def do_POST(self):
        self.handle_all("POST")

    def do_PUT(self):
        self.handle_all("PUT")

    def do_DELETE(self):
        self.handle_all("DELETE")


def main():
    init_db()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"水槽管理 listening on http://{host}:{port} (db: {DB_PATH})", file=sys.stderr)
    if not PASSWORD:
        print("WARNING: AQUARIUM_PASSWORD is not set; anyone who can reach"
              " this port can read and edit the data.", file=sys.stderr)
    server.serve_forever()


if __name__ == "__main__":
    main()
