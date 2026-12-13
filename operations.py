import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import g

from db import audit, cfg, now, one, rows, sql, today
from hrms import WarningInput, appointments, doctors

states = [
    "Registered",
    "Waiting for Vitals",
    "Vitals Completed",
    "Waiting for Doctor",
    "Called",
    "Temporarily Away",
    "Missed",
    "In Consultation",
    "Completed",
]


def slot(ts, c):
    dt = datetime.fromtimestamp(ts, ZoneInfo(c["zone"]))
    a, b, r, z = [
        dt.replace(hour=int(c[k][:2]), minute=int(c[k][3:]), second=0, microsecond=0)
        for k in ["opening", "lunch", "resume", "closing"]
    ]
    if dt < a:
        return int(a.timestamp())
    if b <= dt < r:
        return int(r.timestamp())
    if dt >= z:
        return int((a + timedelta(days=1)).timestamp())
    return ts


def schedule(visits, docs, t, c):
    free = {}
    for d in docs:
        i = d["id"]
        d.update(load=0, next=None)
        if d["available"]:
            free[i] = slot(max(t, d.get("started", 0) + d["duration"]), c)
    for v in visits:
        v.update(eta=None, wait=None, position=None)
        if v["state"] in states[5:]:
            continue
        i = v["did"] or min(free, key=free.get, default=None)
        if not i:
            continue
        d = next(x for x in docs if x["id"] == i)
        d["load"] += 1
        v["position"] = d["load"]
        if i not in free:
            continue
        start = free[i]
        v.update(eta=start, wait=(start - t + 59) // 60, forecast=d["doctor"])
        free[i] = slot(start + d["duration"], c)
    for d in docs:
        d["next"] = free.get(d["id"])


def board():
    visits = appointments.getAppointments(today())
    docs = doctors.getDoctors()
    c = cfg()
    for d in docs:
        times = rows(
            "select finish-start seconds from consult where did=? and source='Recorded' and finish>start order by finish desc limit 15",
            d["id"],
        )
        current = one(
            "select name,start,c.id from consult c join visits using(id) join patients using(pid) where did=? and finish is null",
            d["id"],
        )
        d.update(
            current=current,
            started=current.get("start", 0),
            duration=(
                round(sum(x["seconds"] for x in times) / len(times))
                if len(times) >= 3
                else c["minutes"] * 60
            ),
        )
    schedule(visits, docs, now(), c)
    return visits, docs


def event(i, state):
    sql("update queue set state=? where id=?", state, i)
    sql("insert into events values(?,?,?,?)", i, now(), state, g.user["name"])
    audit(state, i)


def queue_action(v, f):
    if v["state"] in states[-2:]:
        raise ValueError
    state = f.get("state", v["state"])
    if state == "Reinsert":
        state = states[3 if v["taken"] else 1]
    if v["state"] in states[5:7] and f.get("state") not in [v["state"], "Reinsert"]:
        raise ValueError
    if state not in [
        v["state"],
        *states[5:7],
        *([states[3], states[4]] if v["taken"] else [states[1]]),
    ]:
        raise ValueError
    if state == "Missed" and v["state"] != state:
        sql("update queue set misses=misses+1 where id=?", v["id"])
    did = int(f["did"]) if f.get("did") else None
    if did and did != v["did"] and not doctors.getDoctorAvailability(did):
        raise ValueError
    allocation(v, did, f)
    sql("update queue set hall=?,did=? where id=?", int(f["hall"]), did, v["id"])
    event(v["id"], state)


def recommend(h, docs):
    if not h:
        return {}
    available = [d for d in docs if d["available"] and d["specialty"] == h["specialty"]]
    return min(available, key=lambda d: (d["id"] != h["did"], d["next"]), default={})


def allocation(v, did, f):
    if did and did != v["did"] and v["past"] and did != v["rec"].get("id"):
        reason = f.get("reason", "").strip()
        if not reason or len(reason) > 200:
            raise WarningInput("Give a reason for overriding the recommendation.")
        audit("Allocation override", f"{v['id']} → {did}: {reason}")


def clinical(page, v, f):
    i = v["id"]
    t = now()
    if page == "nurse":
        if v["taken"] or v["state"] not in states[:2]:
            raise ValueError
        h, w, temp, o = [float(f[k]) for k in ("height", "weight", "temp", "oxygen")]
        if not (
            20 <= h <= 260
            and 0 < w <= 500
            and 25 <= temp <= 50
            and 0 <= o <= 100
            and re.fullmatch(r"[1-9]\d{1,2}/[1-9]\d{1,2}", f["bp"])
        ):
            raise WarningInput("Check measurements and BP format (120/80).")
        sql(
            "insert into vitals values(?,?,?,?,?,?,?,?)",
            i,
            t,
            f["bp"],
            h,
            w,
            temp,
            o,
            round(w / (h / 100) ** 2, 1),
        )
        event(i, states[2])
        return
    if "start" in f:
        if v["state"] not in states[2:5]:
            raise ValueError
        did = int(f["did"])
        if not doctors.getDoctorAvailability(did):
            raise ValueError
        allocation(v, did, f)
        current = one("select * from consult where did=? and finish is null", did)
        if current:
            sql(
                "update consult set finish=?,source='Inferred' where id=?",
                t,
                current["id"],
            )
            event(current["id"], "Completed")
        sql("update queue set did=? where id=?", did, i)
        sql("insert into consult(id,did,start) values(?,?,?)", i, did, t)
        event(i, "In Consultation")
    elif "notes" in f:
        if not v["start"]:
            raise ValueError
        due = f.get("due") or None
        if due:
            datetime.strptime(due, "%Y-%m-%d")
        sql(
            "update consult set summary=?,report=? where id=?",
            f["summary"][:300],
            f["report"][:300],
            i,
        )
        if due or f["assessment"]:
            sql("insert into instructions values(?,?,?)", i, due, f["assessment"][:300])
        for test in f["tests"][:300].split(","):
            if test.strip():
                sql("insert into investigations values(?,?)", i, test.strip())
    else:
        if not v["start"]:
            raise ValueError
        if "correct" in f:
            if g.user["role"] != "admin":
                raise ValueError
            t = int(
                datetime.fromisoformat(f["exit"])
                .replace(tzinfo=ZoneInfo(cfg()["zone"]))
                .timestamp()
            )
            if t > now() or one(
                "select id from consult where did=? and id<>? and start>=? and start<?",
                v["did"],
                i,
                v["start"],
                t,
            ):
                raise ValueError
            audit("Correct exit", f"{i}: {v['finish']} → {t}")
        elif v["finish"] or "close" not in f:
            raise ValueError
        sql("update consult set finish=?,source='Recorded' where id=?", t, i)
        event(i, "Completed")
