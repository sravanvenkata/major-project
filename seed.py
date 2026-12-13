from flask import g

from app import app
from db import audit, connect, local, migrate, now, one, sql, today
from hrms import appointments, patients
from metrics import categories
from operations import states

"""Synthetic fixtures only. Never overwrite an existing day's queue."""


def seed():
    migrate()
    with app.test_request_context():
        g.db = connect()
        g.user = {"name": "admin"}
        sql("begin immediate")
        if appointments.getAppointments(today()):
            return
        t = now()
        midnight = int(local(t).replace(hour=0, minute=0, second=0).timestamp())
        interval = min(60, (t - midnight) // 60)
        names = [
            "Ramesh Kumar",
            "Lakshmi Devi",
            "Anjali Kumar",
            "Madhav Rao",
            "Priya Reddy",
            "Varun Das",
            "Fatima Ali",
            "Sai Kiran",
            "Nisha Menon",
            "Rohit Sharma",
            "Deepa Naidu",
            "Vijay Rao",
            "Sneha Patel",
            "Aditya Singh",
            "Asha Devi",
            "Suresh Jain",
            "Pooja Sharma",
            "Karthik Rao",
            "Anita Roy",
            "Hari Kumar",
            "Sana Khan",
        ]
        for j, name in enumerate(names):
            mobile = "9876543210" if j < 3 else str(9000000000 + j)
            p = one("select * from patients where mobile=? and name=?", mobile, name)
            if not p:
                p = patients.createPatient(
                    name,
                    [54, 48, 19][j] if j < 3 else 20 + j * 2,
                    "Female" if j == 1 or j and j % 2 == 0 else "Male",
                    mobile,
                    "Demo Road, Hyderabad",
                )
            did = j % 4 + 1

            def visit(reg, state, unit, p=p, j=j, did=did):
                i, _ = appointments.createAppointment(p["pid"], reg)
                sql(
                    "update queue set state=?,hall=?,did=?,misses=? where id=?",
                    state,
                    j % 2 + 1,
                    did if j < 14 else None,
                    int(state == "Missed"),
                    i,
                )
                if state in states[2:5] + states[7:]:
                    sql(
                        "insert into vitals values(?,?,?,?,?,?,?,?)",
                        i,
                        reg + 5 * unit,
                        "120/80",
                        170,
                        68,
                        37,
                        98,
                        23.5,
                    )
                if state in states[7:]:
                    finish = reg + (16 + j % 5) * unit if state == "Completed" else None
                    sql(
                        "insert into consult values(?,?,?,?,?,?,?)",
                        i,
                        did,
                        reg + 12 * unit,
                        finish,
                        "Recorded" if finish else None,
                        "Synthetic review",
                        "Demo report",
                    )
                    sql(
                        "insert into instructions values(?,?,'SpO₂ assessment')",
                        i,
                        today(),
                    )
                    sql("insert into investigations values(?,'CBC blood test')", i)
                sql(
                    "insert into events values(?,?,?,?)",
                    i,
                    reg + 20 * unit,
                    state,
                    "admin",
                )
                return i

            if j in [0, 1, 4, 8, 11, 14] and not patients.previous(p["pid"]):
                visit(midnight - 7 * 86400 + 36000, "Completed", 60)
            if j < 3:
                continue
            state = (
                ["Completed"] * 5
                + ["In Consultation"] * 4
                + [
                    "Called",
                    "Waiting for Doctor",
                    "Vitals Completed",
                    "Missed",
                    "Temporarily Away",
                    "Waiting for Vitals",
                    "Registered",
                    "Registered",
                    "Registered",
                ]
            )[j - 3]
            if state == "In Consultation" and one(
                "select id from consult where did=? and finish is null", did
            ):
                state = "Waiting for Doctor"
            i = visit(t - (60 - j) * interval, state, interval)
            if j in [4, 5, 11, 15, 16]:
                sql(
                    "insert into issues values(?,?,?,?,?,?)",
                    i,
                    t - interval,
                    "admin",
                    categories[{4: 2, 5: 1, 11: 3, 15: 0, 16: 1}[j]],
                    None if j == 5 else j % 5 + 1,
                    "Synthetic scenario",
                )
        audit("Synthetic seed")
        g.db.commit()


if __name__ == "__main__":
    seed()
