from datetime import datetime
from zoneinfo import ZoneInfo

from flask import g
from werkzeug.security import generate_password_hash

from db import audit, sql


def settings(f):
    if "toggle" in f:
        sql("update doctors set available=1-available where id=?", int(f["toggle"]))
    elif "account" in f:
        if f["account"] == g.user["name"]:
            raise ValueError
        sql("update users set active=1-active where name=?", f["account"])
    elif "password" in f:
        if not 10 <= len(f["password"]) <= 300 or not 0 < len(f["name"].strip()) <= 60:
            raise ValueError
        sql(
            "insert into users values(?,?,?,1)",
            f["name"].strip(),
            generate_password_hash(f["password"]),
            f["role"],
        )
    elif "doctor" in f:
        if not all(0 < len(f[k].strip()) <= 80 for k in ["doctor", "specialty"]):
            raise ValueError
        sql(
            "insert into doctors(doctor,specialty) values(?,?)",
            f["doctor"].strip(),
            f["specialty"].strip(),
        )
    else:
        times = [f[k] for k in ["opening", "lunch", "resume", "closing"]]
        for x in times:
            if len(x) != 5:
                raise ValueError
            datetime.strptime(x, "%H:%M")
        ZoneInfo(f["zone"])
        if sorted(set(times)) != times or not 1 <= int(f["minutes"]) <= 120:
            raise ValueError
        sql(
            "update config set opening=?,lunch=?,resume=?,closing=?,minutes=?,zone=?",
            *times,
            int(f["minutes"]),
            f["zone"]
        )
    audit(
        "Settings",
        f.get("toggle")
        or f.get("account")
        or f.get("name")
        or f.get("doctor")
        or "Schedule",
    )
