"""Single-host storage. Money is USD cents, rates are basis points."""

import hashlib
import hmac
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")


def today():
    return datetime.now(CT).date()


def stamp():
    return datetime.now(UTC).isoformat(timespec="seconds")


def daylist(start, end):
    return [(start + timedelta(days=n)).isoformat() for n in range((end - start).days + 1)]


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode(),
        salt=salt.encode(),
        n=32768,
        r=8,
        p=1,
        maxmem=64 * 1024 * 1024,
    )
    return salt + ":" + digest.hex()


def verify(password, stored):
    return hmac.compare_digest(password_hash(password, stored.split(":")[0]), stored)


def database_path():
    return Path(os.environ.get("HARBOR_DATA", Path.home() / ".harbor-wfs")) / "harbor.sqlite3"


@contextmanager
def connect():
    path = database_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=12, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def rows(db, sql, *args):
    return [dict(row) for row in db.execute(sql, args)]


def audit(db, store, user, action):
    db.execute(
        "INSERT INTO log(store,actor,action,at) VALUES(?,?,?,?)",
        (store, user, action, stamp()),
    )


def init():
    with connect() as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users(
          id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, password TEXT NOT NULL,
          role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS sessions(
          hash TEXT PRIMARY KEY, user INTEGER REFERENCES users, expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS phone_devices(
          id TEXT PRIMARY KEY, hash TEXT NOT NULL UNIQUE, user INTEGER NOT NULL REFERENCES users,
          label TEXT NOT NULL, network TEXT NOT NULL, stores TEXT NOT NULL,
          paired INTEGER NOT NULL, expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS phone_startup(
          user INTEGER PRIMARY KEY REFERENCES users, network TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS stores(
          id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, demo INTEGER NOT NULL DEFAULT 0,
          lead INTEGER DEFAULT 45, safety INTEGER DEFAULT 10, cycle INTEGER DEFAULT 15);
        CREATE TABLE IF NOT EXISTS products(
          store INTEGER REFERENCES stores, sku TEXT, title TEXT NOT NULL, price INTEGER,
          stock INTEGER, inbound INTEGER DEFAULT 0, eta TEXT, asof TEXT,
          listing TEXT DEFAULT 'UNKNOWN', icon TEXT, PRIMARY KEY(store,sku));
        CREATE TABLE IF NOT EXISTS variants(
          store INTEGER, sku TEXT, parent TEXT NOT NULL, parent_title TEXT NOT NULL,
          source TEXT NOT NULL DEFAULT 'manual',
          PRIMARY KEY(store,sku), FOREIGN KEY(store,sku) REFERENCES products);
        CREATE TABLE IF NOT EXISTS sales_cache(
          store INTEGER REFERENCES stores, day TEXT, at TEXT NOT NULL, counts TEXT NOT NULL,
          PRIMARY KEY(store,day));
        CREATE TABLE IF NOT EXISTS order_imports(
          store INTEGER REFERENCES stores, day TEXT, at TEXT NOT NULL, source TEXT NOT NULL,
          PRIMARY KEY(store,day));
        CREATE TABLE IF NOT EXISTS costs(
          store INTEGER, sku TEXT, effective TEXT, purchase INTEGER, freight INTEGER,
          duty INTEGER, wfs INTEGER, storage INTEGER, fee INTEGER,
          PRIMARY KEY(store,sku,effective), FOREIGN KEY(store,sku) REFERENCES products);
        CREATE TABLE IF NOT EXISTS orders(
          store INTEGER, po TEXT, line TEXT, sku TEXT, day TEXT, units INTEGER,
          sales INTEGER, status TEXT, PRIMARY KEY(store,po,line),
          FOREIGN KEY(store,sku) REFERENCES products);
        CREATE INDEX IF NOT EXISTS orders_period ON orders(store,day,sku);
        CREATE TABLE IF NOT EXISTS refunds(
          store INTEGER, event TEXT, day TEXT, sku TEXT, amount INTEGER, reason TEXT,
          PRIMARY KEY(store,event), FOREIGN KEY(store,sku) REFERENCES products);
        CREATE TABLE IF NOT EXISTS ads(
          store INTEGER, day TEXT, sku TEXT, campaign TEXT, term TEXT, clicks INTEGER,
          spend INTEGER, attributed INTEGER, PRIMARY KEY(store,day,sku,campaign,term),
          FOREIGN KEY(store,sku) REFERENCES products);
        CREATE TABLE IF NOT EXISTS ad_formats(
          store INTEGER REFERENCES stores, day TEXT, scope TEXT NOT NULL, report TEXT NOT NULL,
          attribution TEXT NOT NULL, keys_used TEXT NOT NULL, PRIMARY KEY(store,day,scope));
        CREATE TABLE IF NOT EXISTS ad_breakdowns(
          store INTEGER REFERENCES stores, day TEXT, report TEXT, attribution TEXT,
          campaign TEXT, term TEXT, clicks INTEGER, spend INTEGER, attributed INTEGER,
          PRIMARY KEY(store,day,report,attribution,campaign,term));
        CREATE TABLE IF NOT EXISTS ad_periods(
          id INTEGER PRIMARY KEY, store INTEGER REFERENCES stores, slot TEXT NOT NULL,
          saved TEXT NOT NULL, summary TEXT NOT NULL, payload BLOB NOT NULL, UNIQUE(store,slot));
        CREATE TABLE IF NOT EXISTS ad_references(
          store INTEGER REFERENCES stores, item TEXT, sku TEXT NOT NULL, PRIMARY KEY(store,item));
        CREATE TABLE IF NOT EXISTS item_links(
          store INTEGER, item TEXT, sku TEXT NOT NULL, PRIMARY KEY(store,item),
          FOREIGN KEY(store,sku) REFERENCES products);
        CREATE TABLE IF NOT EXISTS ad_goals(
          store INTEGER PRIMARY KEY REFERENCES stores, target_bp INTEGER NOT NULL,
          min_clicks INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS ad_memories(
          store INTEGER REFERENCES stores, user INTEGER REFERENCES users,
          version INTEGER NOT NULL, items TEXT NOT NULL, PRIMARY KEY(store,user));
        CREATE TABLE IF NOT EXISTS brief_settings(
          store INTEGER REFERENCES stores, user INTEGER REFERENCES users,
          layout TEXT NOT NULL, version INTEGER NOT NULL, PRIMARY KEY(store,user));
        CREATE TABLE IF NOT EXISTS brief_entries(
          store INTEGER, user INTEGER, start TEXT, end TEXT, entries TEXT NOT NULL,
          PRIMARY KEY(store,user,start,end), FOREIGN KEY(store,user) REFERENCES brief_settings);
        CREATE TABLE IF NOT EXISTS coverage(
          store INTEGER REFERENCES stores, day TEXT, PRIMARY KEY(store,day));
        CREATE TABLE IF NOT EXISTS payouts(
          store INTEGER, day TEXT, sku TEXT, net INTEGER, PRIMARY KEY(store,day,sku),
          FOREIGN KEY(store,sku) REFERENCES products);
        CREATE TABLE IF NOT EXISTS rivals(
          store INTEGER, day TEXT, sku TEXT, rival TEXT, price INTEGER,
          PRIMARY KEY(store,day,sku,rival), FOREIGN KEY(store,sku) REFERENCES products);
        CREATE TABLE IF NOT EXISTS log(
          id INTEGER PRIMARY KEY, store INTEGER REFERENCES stores,
          actor TEXT, action TEXT, at TEXT);
        """)
