import os
import re
import secrets
import sqlite3

from flask import Flask, abort, flash, g, redirect, render_template, request, session
from werkzeug.security import check_password_hash

from admin import settings
from db import audit, cfg, connect, local, now, one, rows, sql, today
from hrms import WarningInput, appointments, patients
from metrics import categories, report, stats
from operations import board, clinical, journey_action, recommend, states

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("HTTPS") == "1",
    PERMANENT_SESSION_LIFETIME=28800,
    MAX_CONTENT_LENGTH=32768,
)
pages = {
    "home": "OP Dashboard",
    "add": "OP Addition",
    "journey": "Patient Journey",
    "follow": "Follow-up Management",
    "nurse": "Nurse Dashboard",
    "doctor": "Doctor Dashboard",
    "analytics": "Analytics",
    "settings": "Settings",
}
rights = {
    "admin": list(pages),
    "receptionist": ["home", "add", "journey", "follow"],
    "doctor": ["home", "journey", "follow", "doctor"],
    "nurse": ["home", "journey", "follow", "nurse"],
}


@app.teardown_request
def close(error):
    if "db" in g:
        g.db.close()


@app.after_request
def secure(response):
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; form-action 'self'; base-uri 'none'",
        }
    )
    return response


@app.template_filter()
def clock(t):
    return local(t).strftime("%H:%M:%S") if t else "—"


@app.template_filter()
def stamp(t):
    return local(t).strftime("%d %b %H:%M") if t else "—"


def field(k):
    v = request.form.get(k, "").strip()
    if not v or len(v) > 300:
        raise ValueError
    return v


@app.route("/", defaults={"page": "home"}, methods=["GET", "POST"])
@app.route("/<page>", methods=["GET", "POST"])
def view(page):
    g.db = connect()
    session.setdefault("csrf", secrets.token_urlsafe())
    f = request.form
    post = request.method == "POST"
    asynchronous = request.headers.get("Accept") == "application/json"
    if post and f.get("csrf") != session["csrf"]:
        abort(403)
    if page == "login":
        if post:
            user = one("select * from users where name=? and active=1", f.get("name"))
            if user and check_password_hash(user["password"], f.get("password", "")):
                session.clear()
                session.permanent = True
                session["name"] = user["name"]
                g.user = user
                audit("Login")
                g.db.commit()
                return redirect("/")
            flash("Invalid login")
        return render_template("base.html")
    if post:
        g.db.execute("BEGIN IMMEDIATE")
    g.user = one(
        "select name,role from users where name=? and active=1", session.get("name")
    )
    if not g.user:
        return redirect("/login")
    if post and page == "logout":
        session.clear()
        return redirect("/login")
    nav = rights[g.user["role"]]
    if page not in nav:
        abort(403)
    data = {}
    message = "Saved successfully"
    try:
        if post and page in ["home", "follow", "analytics"]:
            abort(405)
        if page == "add":
            if post and "search" in f:
                mobile = field("mobile")
                if not re.fullmatch("[0-9]{10}", mobile):
                    raise WarningInput("Enter a 10-digit number.")
                session["mobile"] = mobile
                if asynchronous:
                    return {"message": "Search complete"}
                return redirect("/add")
            if post:
                pid = (
                    int(field("pid"))
                    if "pid" in f
                    else patients.createPatient(
                        *(field(k) for k in ["name", "age", "sex", "mobile", "address"])
                    )["pid"]
                )
                i, token = appointments.createAppointment(pid)
                audit("Register", i)
                g.db.commit()
                flash(f"Registered · Token #{token}")
                session.pop("mobile", None)
                return redirect("/journey")
            data.update(
                matches=patients.searchByMobile(session.get("mobile")),
                history=patients.getPatientHistory,
            )
        visits, docs = board()
        data.update(visits=visits, docs=docs, states=states)
        data.update(
            recommend=recommend,
            clinicalAccess=g.user["role"] in ["admin", "doctor"],
            patients=patients,
        )
        if page in ("journey", "doctor", "nurse"):
            # A monotonic event ID protects an open form against concurrent updates.
            activity = {
                r["id"]: r
                for r in rows(
                    """select e.id, max(e.rowid) revision,
                   max(case when e.action=? then e.at end) called,
                       case when count(case when e.action=? then 1 end)=1
                       then min(case when e.action=? then e.at end) end event_time
                   from events e join visits v using(id) where v.day=? group by e.id""",
                    states[4],
                    states[2],
                    states[2],
                    today(),
                )
            }
            for v in visits:
                v.update(
                    activity.get(
                        v["id"], {"revision": 0, "called": None, "event_time": None}
                    )
                )
                v["needs_repair"] = (
                    v["taken"] is None
                    and (
                        v["measured"]
                        or v["event_time"]
                        or v["state"] in states[2:5] + states[7:]
                    )
                ) or (v["taken"] is not None and v["state"] in states[:2])
        for v in visits:
            past = next(
                (h for h in patients.getPatientHistory(v["pid"]) if h["id"] != v["id"]),
                {},
            )
            v.update(past=past, rec=recommend(past, docs))
            if page in ("doctor", "nurse"):
                v["measure"] = one("select * from vitals where id=?", v["id"])
            if page == "journey":
                v["issues"] = one(
                    "select count(*) as n from issues where id=?", v["id"]
                )["n"]
            if page == "doctor":
                v["notes"] = one(
                    "select summary,report from consult where id=?", v["id"]
                )
        if post and page in ("journey", "doctor", "nurse"):
            v = next((v for v in visits if str(v["id"]) == field("id")), {})
            if not v:
                raise WarningInput("This visit is no longer on today's board.")
            if "revision" in f and int(f["revision"]) != v["revision"]:
                raise WarningInput(
                    "The record changed. Refresh and review it before saving."
                )
            if page != "journey":
                saved = clinical(page, v, f)
                if page == "nurse":
                    message = f"Saved successfully · #{v['token']} · Vitals completed at {clock(saved)}"
            elif "category" in f:
                minutes = float(f["minutes"]) if f.get("minutes") else None
                if field("category") not in categories or (
                    minutes is not None and not 0 <= minutes <= 1440
                ):
                    raise ValueError
                sql(
                    "insert into issues values(?,?,?,?,?,?)",
                    v["id"],
                    now(),
                    g.user["name"],
                    f["category"],
                    minutes,
                    f.get("notes", "")[:300],
                )
            else:
                journey_action(v, f)
        data.update(categories=categories, counts=stats(visits)[0])
        if page == "analytics":
            data.update(report(request.args.get("date") or today()))
        if page == "settings":
            if post:
                settings(f)
            data.update(
                users=rows("select name,role,active from users"),
                roles=rights,
                logs=rows("select * from audit order by rowid desc limit 100"),
            )
        if post:
            audit(page, str(int(f["id"])) if "id" in f else "")
            g.db.commit()
            if asynchronous:
                return {"message": message}
            flash(message)
            return redirect("/" + page)
    except (
        ValueError,
        StopIteration,
        sqlite3.IntegrityError,
        KeyError,
        OverflowError,
    ) as e:
        g.db.rollback()
        message = (
            str(e)
            if isinstance(e, WarningInput)
            else "Check the values or current patient status."
        )
        if asynchronous:
            return {"message": message}, 422
        flash(message)
        return redirect("/" + page)
    return render_template(
        "base.html",
        nav=nav,
        pages=pages,
        page=page,
        day=today(),
        configRow=cfg(),
        **data,
    )
