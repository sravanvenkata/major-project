import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import g

from db import audit, cfg, now, one, rows, sql, today
from hrms import WarningInput, appointments, doctors, states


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


def event(i, state, at=None):
    sql("update queue set state=? where id=?", state, i)
    sql(
        "insert into events values(?,?,?,?)",
        i,
        now() if at is None else at,
        state,
        g.user["name"],
    )
    audit(state, i)


def reason_required(f):
    reason = f.get("reason", "").strip()
    if not 0 < len(reason) <= 200:
        raise WarningInput("Enter a correction reason of up to 200 characters.")
    return reason


def journey_action(v, f):
    state = f.get("state", v["state"])
    if "repair_vitals" in f:
        repair_vitals(v, f)
    elif "correct" in f:
        if state != v["state"]:
            raise WarningInput(
                "Keep the current status when correcting an exit timestamp."
            )
        clinical(
            "doctor",
            v,
            {"correct": "", "exit": f["exit"], "reason": f.get("reason") or ""},
        )
    elif v["finish"] and state == states[7]:
        if g.user["role"] != "admin":
            raise WarningInput("Only an administrator can correct a premature closure.")
        reason = reason_required(f)
        if one(
            "select id from consult where did=? and id<>? and (start>=? or finish is null)",
            v["did"],
            v["id"],
            v["start"],
        ):
            raise WarningInput("Another consultation prevents reopening this record.")
        audit(
            "Correct status",
            f"{v['id']}: {v['state']} → {state}, {v['source']} exit {v['finish']} → unknown: {reason}",
        )
        sql("update consult set finish=null, source=null where id=?", v["id"])
        event(v["id"], state)
    elif state == states[7] and state != v["state"]:
        if g.user["role"] not in ("admin", "doctor"):
            raise WarningInput(
                "Only a doctor or administrator can start a consultation."
            )
        clinical("doctor", v, {**f, "start": ""})
        if "hall" in f:
            sql("update queue set hall=? where id=?", int(f["hall"]), v["id"])
    elif state == states[8] and v["state"] == states[7]:
        if g.user["role"] not in ("admin", "doctor"):
            raise WarningInput(
                "Only a doctor or administrator can complete a consultation."
            )
        clinical("doctor", v, {"close": ""})
    else:
        queue_action(v, f)


def queue_action(v, f):
    previous = v["state"]
    state = f.get("state", previous)
    if v["start"] or previous in states[-2:] or state in states[-2:]:
        raise WarningInput("Use consultation actions to update clinical records.")
    if state == "Reinsert" and previous in states[5:7]:
        state = states[3 if v["taken"] else 1]
    if state not in states:
        raise ValueError
    if (state in states[3:5] and not v["taken"]) or (
        state in states[:2] and v["taken"]
    ):
        raise WarningInput("The selected status conflicts with the recorded vitals.")
    if state != previous and state not in states[5:7]:
        forward = {
            states[0]: states[1:3],
            states[1]: states[2:3],
            states[2]: states[3:5],
            states[3]: states[4:5],
            states[5]: [states[3 if v["taken"] else 1]],
            states[6]: [states[3 if v["taken"] else 1]],
        }
        if state not in forward.get(previous, []):
            if g.user["role"] != "admin":
                raise WarningInput(
                    "This transition requires an administrator and a reason."
                )
            reason = reason_required(f)
            audit("Correct status", f"{v['id']}: {previous} → {state}: {reason}")
    did = int(f["did"]) if f.get("did") else None
    if "did" not in f:
        did = v["did"]
    if did and did != v["did"] and not doctors.getDoctorAvailability(did):
        raise WarningInput("Choose an available doctor.")
    allocation(v, did, f)
    sql(
        "update queue set hall=?,did=? where id=?",
        int(f.get("hall", v["hall"])),
        did,
        v["id"],
    )
    if state == previous:
        if did != v["did"] or int(f.get("hall", v["hall"])) != v["hall"]:
            sql(
                "insert into events values(?,?,?,?)",
                v["id"],
                now(),
                "Location or assignment updated",
                g.user["name"],
            )
        return
    at = now()
    if state == states[2] and not v["taken"]:
        if g.user["role"] not in ("admin", "nurse"):
            raise WarningInput(
                "Only a nurse or administrator can mark vitals completed."
            )
        if v["needs_repair"]:
            raise WarningInput(
                "Existing measurements require a verified completion time."
            )
        sql(
            """insert into vitals(id,taken) values(?,?)
               on conflict(id) do update set taken=excluded.taken where taken is null""",
            v["id"],
            at,
        )
    if state == states[6]:
        sql("update queue set misses=misses+1 where id=?", v["id"])
    event(v["id"], state, at)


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


def repair_vitals(v, f):
    """Only reconcile an existing assessment, never replace recorded measurements."""
    if g.user["role"] != "admin" or not v["needs_repair"]:
        raise WarningInput("Only administrators can reconcile flagged assessments.")
    reason = reason_required(f)
    at = v["taken"] or v["event_time"]
    if not at:
        try:
            local_time = datetime.fromisoformat(f.get("verified_time", ""))
            at = int(local_time.replace(tzinfo=ZoneInfo(cfg()["zone"])).timestamp())
        except ValueError:
            raise WarningInput(
                "Enter a verified hospital time for the assessment."
            ) from None
    if not v["registered"] <= at <= min(now(), v["start"] or now()):
        raise WarningInput("Check the time against registration and consultation.")
    i = v["id"]
    if not v["taken"]:
        sql(
            """insert into vitals(id,taken) values(?,?)
               on conflict(id) do update set taken=excluded.taken where taken is null""",
            i,
            at,
        )
    if v["state"] in states[:2]:
        sql("update queue set state=? where id=?", states[2], i)
    sql(
        "insert into events values(?,?,?,?)",
        i,
        now(),
        "Vitals reconciled",
        g.user["name"],
    )
    audit("Reconcile vitals", f"{i}: {v['state']}, {v['taken']} → {at}: {reason}")


def save_vitals(v, f):
    i = v["id"]
    if v["measured"]:
        raise WarningInput(
            "Measurements already saved for this visit. Review Patient Journey."
        )
    if v["needs_repair"]:
        raise WarningInput(
            "Ask an administrator to verify the missing assessment time first."
        )
    if v["state"] in states[5:7]:
        if f.get("returned") != "yes":
            raise WarningInput("Confirm the patient has returned before saving vitals.")
        queue_action(v, {"state": "Reinsert"})
    elif v["state"] not in states[:5]:
        raise WarningInput("This visit is already in consultation or completed.")
    try:
        h, w, temp, o = [float(f[k]) for k in ("height", "weight", "temp", "oxygen")]
    except (ValueError, KeyError):
        raise WarningInput(
            "Enter height, weight, temperature in °C and SpO₂ as numbers."
        ) from None
    if not (
        20 <= h <= 260
        and 0 < w <= 500
        and 25 <= temp <= 50
        and 0 <= o <= 100
        and re.fullmatch(r"[1-9]\d{1,2}/[1-9]\d{1,2}", f.get("bp", "").strip())
    ):
        raise WarningInput(
            "Check measurements, temperature in °C and BP format (120/80)."
        )
    at = now()
    saved = sql(
        """insert into vitals(id,taken,bp,height,weight,temp,oxygen,bmi)
           values(?,?,?,?,?,?,?,?)
           on conflict(id) do update set
             taken=coalesce(vitals.taken,excluded.taken),
             bp=excluded.bp,height=excluded.height,weight=excluded.weight,
             temp=excluded.temp,oxygen=excluded.oxygen,bmi=excluded.bmi
           returning taken""",
        i,
        at,
        f["bp"].strip(),
        h,
        w,
        temp,
        o,
        round(w / (h / 100) ** 2, 1),
    ).fetchone()["taken"]
    if v["taken"] is None:
        event(i, states[2], saved)
    else:
        sql(
            "insert into events values(?,?,?,?)",
            i,
            at,
            "Vitals measurements saved",
            g.user["name"],
        )
    return saved


def clinical(page, v, f):
    i = v["id"]
    t = now()
    if page == "nurse":
        return save_vitals(v, f)
    if "start" in f:
        if v["state"] not in states[2:5] or not v["taken"] or v["start"]:
            raise WarningInput(
                "Complete vitals and return the patient to the active queue first."
            )
        did = int(f.get("did") or v["did"] or 0)
        if not did:
            raise WarningInput("Assign a doctor before starting the consultation.")
        if not doctors.getDoctorAvailability(did):
            raise WarningInput("Choose an available doctor.")
        allocation(v, did, f)
        current = one("select * from consult where did=? and finish is null", did)
        if current:
            sql(
                "update consult set finish=?,source='Inferred' where id=?",
                t,
                current["id"],
            )
            event(current["id"], states[8], t)
        sql("update queue set did=? where id=?", did, i)
        sql("insert into consult(id,did,start) values(?,?,?)", i, did, t)
        event(i, states[7], t)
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
            if (
                t < v["start"]
                or t > now()
                or one(
                    "select id from consult where did=? and id<>? and start>=? and start<?",
                    v["did"],
                    i,
                    v["start"],
                    t,
                )
            ):
                raise ValueError
            reason = reason_required(f)
            audit(
                "Correct exit",
                f"{i}: {v['state']} → {states[8]}, {v['source']} exit {v['finish']} → {t}: {reason}",
            )
        elif v["finish"] or "close" not in f:
            raise ValueError
        sql("update consult set finish=?,source='Recorded' where id=?", t, i)
        event(i, states[8], t)
