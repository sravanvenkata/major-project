import os
import sqlite3
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import g
from werkzeug.security import generate_password_hash


def connect():
    c = sqlite3.connect(os.getenv("DATABASE", "demo.db"))
    c.row_factory = sqlite3.Row
    c.execute("pragma foreign_keys=on")
    return c


def sql(q, *a):
    return g.db.execute(q, a)


def rows(q, *a):
    return [dict(r) for r in sql(q, *a)]


def one(q, *a):
    return next(iter(rows(q, *a)), {})


def cfg():
    return one("select * from config")


def now():
    return int(time.time())


def local(t):
    return datetime.fromtimestamp(t, ZoneInfo(cfg()["zone"]))


def today():
    return str(local(now()).date())


def migrate():
    with connect() as c:
        if not c.execute("pragma user_version").fetchone()[0]:
            with open("schema.sql") as f:
                c.executescript(f.read())
        if not c.execute("select * from users").fetchone():
            for (role,) in c.execute("select role from roles"):
                c.execute(
                    "insert into users values(?,?,?,1)",
                    (
                        role,
                        generate_password_hash(
                            os.getenv("DEMO_PASSWORD", "KhimsDemo!42")
                        ),
                        role,
                    ),
                )
            c.executemany(
                "insert into doctors(doctor,specialty) values(?,'General medicine')",
                [
                    (f"Dr. {n}",)
                    for n in ["Srinivas", "Meera Rao", "Arjun Reddy", "Kavya Nair"]
                ],
            )


if __name__ == "__main__":
    migrate()


def audit(action, detail=""):
    sql("insert into audit values(?,?,?,?)", now(), g.user["name"], action, detail)
