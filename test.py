import os
import tempfile
import unittest

from flask import g

from app import app, pages
from db import cfg, connect, local, migrate, now, one, sql
from hrms import appointments, doctors, patients
from metrics import categories, stats
from operations import board, schedule
from seed import seed

app.testing = True


def client(role):
    c = app.test_client()
    c.get("/login")
    with c.session_transaction() as s:
        token = s["csrf"]
    assert (
        c.post(
            "/login",
            data={
                "csrf": token,
                "name": role,
                "password": os.getenv("DEMO_PASSWORD", "KhimsDemo!42"),
            },
        ).status_code
        == 302
    )
    assert c.get("/").status_code == 200
    return c


def send(c, page, **kw):
    with c.session_transaction() as s:
        kw["csrf"] = s["csrf"]
    return c.post("/" + page, data=kw, follow_redirects=True)


class Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.environ["DATABASE"] = tmp.name + "/test.db"
        migrate()

    def test_access(self):
        assert app.test_client().get("/").status_code == 302
        c = client("nurse")
        assert c.get("/settings").status_code == 403
        assert c.post("/nurse").status_code == 403
        assert b"OP Dashboard" in client("admin").get("/").data

    def test_registration(self):
        c = client("receptionist")
        fields = {
            "name": "Test Rao",
            "mobile": "9000000000",
            "age": 30,
            "sex": "Male",
            "address": "Demo",
        }
        assert b"Test Rao" in send(c, "add", **fields).data
        assert b"duplicate" in send(c, "add", **fields).data
        with app.test_request_context():
            g.db = connect()
            pid = patients.createPatient(
                "Family", 23, "Other", fields["mobile"], "Demo"
            )["pid"]
            g.db.commit()
        html = send(c, "add", search="", mobile=fields["mobile"]).data
        assert b"Family" in html and b"Test Rao" in html
        assert b"Family" in send(c, "add", pid=pid).data
        assert b"Already registered" in send(c, "add", pid=pid).data

    def test_schedule(self):
        with app.test_request_context():
            g.db = connect()
            docs = doctors.getDoctors()
            for d in docs:
                d["duration"] = 300
            t = int(local(now()).replace(hour=14, minute=25, second=0).timestamp())
            vs = [{"state": "Registered", "did": None} for _ in range(9)]
            schedule(vs, docs, t, cfg())
            assert [v["wait"] for v in vs] == [0] * 4 + [45] * 4 + [50]
            docs[0]["available"] = 0
            vs[0]["did"] = 1
            vs[1]["state"] = "Missed"
            schedule(vs, docs, t, cfg())
            assert not vs[0]["eta"] and not vs[1]["eta"] and vs[5]["wait"] == 45
        c = client("admin")
        for name in ["First", "Second"]:
            send(
                c,
                "add",
                name=name,
                age=25,
                sex="Other",
                address="Demo",
                mobile="9111111111",
            )
        assert (
            send(c, "journey", id=1, state="Missed", hall=2, did=3).data.count(
                b"Missed"
            )
            > 1
        )
        with connect() as db:
            assert tuple(
                db.execute("select state,hall,did from queue where id=1").fetchone()
            ) == ("Missed", 2, 3)
            assert (
                db.execute(
                    "select count(*) from queue where state='Missed'"
                ).fetchone()[0]
                == 1
            )
        assert (
            b"Waiting for Vitals"
            in send(c, "journey", id=1, state="Reinsert", hall=2, did=3).data
        )

    def test_workflow(self):
        c = client("receptionist")
        n = client("nurse")
        d = client("doctor")
        for name in ["Riya", "Ravi"]:
            send(
                c,
                "add",
                name=name,
                age=25,
                sex="Other",
                address="Demo",
                mobile="9111111111",
            )
            with connect() as db:
                i = db.execute("select max(id) from visits").fetchone()[0]
            assert (
                b"Saved successfully"
                in send(
                    n,
                    "nurse",
                    id=i,
                    bp="120/80",
                    height=170,
                    weight=65,
                    temp=37,
                    oxygen=98,
                ).data
            )
            assert (
                b"Saved successfully" in send(d, "doctor", id=i, start="", did=1).data
            )
        with connect() as db:
            a, b = db.execute(
                "select * from consult order by id desc limit 2"
            ).fetchall()
            assert (
                a["finish"] is None
                and b["source"] == "Inferred"
                and b["finish"] == a["start"]
            )

    def test_xfollow(self):
        with app.test_request_context():
            g.db = connect()
            g.user = {"name": "admin"}
            p = patients.createPatient("Veena", 35, "Female", "9123456789", "Demo")
            i, _ = appointments.createAppointment(p["pid"], now() - 86400)
            sql(
                "insert into consult values(?,?,?,?,?,?,?)",
                i,
                2,
                now() - 86000,
                now() - 85700,
                "Recorded",
                "private",
                "test",
            )
            sql("insert into investigations values(?,'CBC')", i)
            g.db.commit()
        c = client("receptionist")
        assert b"Meera" in send(c, "add", mobile=p["mobile"], search="").data
        resp = send(c, "add", pid=p["pid"])
        assert b"CBC" in resp.data
        assert b"CBC" in client("nurse").get("/nurse").data
        assert b"private" not in c.get("/follow").data
        assert b"private" in client("doctor").get("/follow").data

    def test_metrics(self):
        v = {
            "registered": 60,
            "taken": 180,
            "start": 480,
            "finish": 780,
            "source": "Recorded",
            "kind": "New",
        }
        counts, stages = stats(
            [
                v,
                dict(v, taken=None, finish=None, start=None),
                dict(v, source="Inferred"),
            ]
        )
        assert counts["Avg wait · min"] == 7 and list(stages.values()) == [
            (2, 2),
            (5, 2),
            (5, 1),
            (5, 1),
        ]
        c = client("admin")
        assert c.get("/analytics").status_code == 200
        send(
            c,
            "add",
            name="Incident",
            age=24,
            sex="Other",
            mobile="9888888888",
            address="Demo",
        )
        for m in ["3", ""]:
            assert (
                b"Saved successfully"
                in send(c, "journey", id=1, category=categories[0], minutes=m).data
            )
        assert b"3.0 min mean (n=1)" in c.get("/analytics").data

    def test_seed(self):
        seed()
        seed()
        with connect() as db:
            assert not db.execute("pragma foreign_key_check").fetchall()
            assert db.execute("select count(*) from patients").fetchone()[0] == 21
        c = client("admin")
        for page in pages:
            assert c.get("/" + page, follow_redirects=True).status_code == 200
        assert b"Saved successfully" in send(c, "settings", toggle=1).data
        html = send(c, "add", search="", mobile="9876543210").data
        assert b"Recommended \xc2\xb7 Dr. Srinivas" not in html and b"CBC" in html
        assert b"Saved successfully" in send(c, "settings", toggle=1).data
        with connect() as db:
            i = db.execute("select id from consult where finish is null").fetchone()[0]
        assert (
            b"Saved successfully"
            in send(
                c,
                "doctor",
                id=i,
                notes="",
                assessment="BP",
                tests="CBC, ECG",
                summary="review",
                report="",
                due="",
            ).data
        )
        assert b"Saved successfully" in send(c, "doctor", id=i, close="").data
        with connect() as db:
            assert (
                db.execute("select source from consult where id=?", (i,)).fetchone()[0]
                == "Recorded"
            )

    def test_parallel(self):
        c = client("admin")
        for i in range(1, 6):
            send(
                c,
                "add",
                name="Test " + str(i),
                age=25,
                sex="Other",
                address="Demo",
                mobile="9111111111",
            )
            send(
                c, "nurse", id=i, bp="120/80", height=170, weight=65, temp=37, oxygen=98
            )
            send(c, "journey", id=i, state="Waiting for Doctor", did=min(i, 4), hall=1)
            if i < 5:
                send(c, "doctor", id=i, start="", did=i)
        with app.test_request_context():
            g.db = connect()
            vs, ds = board()
            assert (
                all(d["current"] for d in ds) and vs[-1]["eta"] >= vs[-2]["start"] + 300
            )
            assert one("select bmi from vitals where id=1")["bmi"] == 22.5

    def test_override_and_correction(self):
        from seed import seed

        seed()
        c = client("admin")
        with connect() as db:
            pid = db.execute(
                "select pid from patients where name='Ramesh Kumar'"
            ).fetchone()[0]
        result = send(c, "add", pid=pid)
        assert b"Suggest" in result.data
        with connect() as db:
            i = db.execute("select max(id) from visits").fetchone()[0]
        assert b"Give a reason" in send(c, "journey", id=i, did=2, hall=2).data
        assert (
            b"Saved successfully"
            in send(c, "journey", id=i, did=2, hall=2, reason="Patient preference").data
        )
        with app.test_request_context():
            g.db = connect()
            current = one("select id,start from consult where finish is null limit 1")
            stamp = local(current["start"]).isoformat()[:19]
        assert (
            b"Saved successfully"
            in send(
                c,
                "doctor",
                id=current["id"],
                correct="",
                exit=stamp,
                reason="Corrected check-out",
            ).data
        )
        with connect() as db:
            assert (
                db.execute(
                    "select count(*) from audit where action in ('Correct exit','Allocation override')"
                ).fetchone()[0]
                == 2
            )

    def test_journey_quick_actions_and_incident(self):
        seed()
        admin = client("admin")
        with connect() as db:
            visit = db.execute(
                """select v.id,q.state,v.registered from visits v join patients using(pid)
                join queue q using(id) where name='Rohit Sharma' and state='In Consultation'"""
            ).fetchone()
            self.assertIsNotNone(visit)
            waiting = db.execute(
                "select id from queue where state='Waiting for Vitals' limit 1"
            ).fetchone()[0]
        receptionist = client("receptionist")
        self.assertIn(
            b"Only a doctor",
            send(receptionist, "journey", id=visit["id"], state="Completed").data,
        )
        with admin.session_transaction() as session:
            csrf = session["csrf"]

        def quick(visit_id, **fields):
            return admin.post(
                "/journey",
                headers={"Accept": "application/json"},
                data={"csrf": csrf, "id": visit_id, **fields},
            )

        before = now()
        self.assertEqual(quick(waiting, state="Vitals Completed").status_code, 200)
        self.assertEqual(quick(waiting, state="Called").status_code, 200)
        self.assertEqual(
            quick(
                waiting, category=categories[0], notes="Quick action test"
            ).status_code,
            200,
        )
        self.assertEqual(
            quick(waiting, state="Registered", reason="Invalid").status_code, 422
        )
        self.assertEqual(quick(visit["id"], state="Completed").status_code, 200)
        self.assertEqual(quick(visit["id"], state="In Consultation").status_code, 422)
        with connect() as db:
            self.assertEqual(
                db.execute("select state from queue where id=?", (waiting,)).fetchone()[
                    0
                ],
                "Called",
            )
            self.assertGreaterEqual(
                db.execute(
                    "select taken from vitals where id=?", (waiting,)
                ).fetchone()[0],
                before,
            )
            self.assertGreaterEqual(
                db.execute(
                    "select at from events where id=? and action='Called'", (waiting,)
                ).fetchone()[0],
                before,
            )
            issue = db.execute(
                "select * from issues where id=? and notes='Quick action test'",
                (waiting,),
            ).fetchone()
            self.assertEqual(issue["staff"], "admin")
            self.assertIsNone(issue["minutes"])
            self.assertGreaterEqual(issue["at"], before)
            consult = db.execute(
                "select * from consult where id=?", (visit["id"],)
            ).fetchone()
            self.assertEqual(consult["source"], "Recorded")
            self.assertGreaterEqual(consult["finish"], before)
            self.assertEqual(
                db.execute(
                    "select registered from visits where id=?", (visit["id"],)
                ).fetchone()[0],
                visit["registered"],
            )
        self.assertIn(b"Rohit Sharma", admin.get("/doctor").data)
        self.assertIn(b"Quick action test", admin.get("/analytics").data)

    def test_journey_start_and_audited_status_correction(self):
        receptionist = client("receptionist")
        admin = client("admin")
        send(
            receptionist,
            "add",
            name="Queue Test",
            mobile="9000000001",
            age=24,
            sex="Other",
            address="Demo",
        )
        self.assertIn(
            b"Saved successfully",
            send(admin, "journey", id=1, state="Waiting for Vitals").data,
        )
        self.assertIn(
            b"administrator",
            send(receptionist, "journey", id=1, state="Registered").data,
        )
        self.assertIn(
            b"correction reason", send(admin, "journey", id=1, state="Registered").data
        )
        self.assertIn(
            b"Saved successfully",
            send(
                admin,
                "journey",
                id=1,
                state="Registered",
                reason="Wrong queue stage selected",
            ).data,
        )
        self.assertIn(
            b"Saved successfully",
            send(admin, "journey", id=1, state="Vitals Completed").data,
        )
        self.assertIn(
            b"Saved successfully",
            send(admin, "journey", id=1, state="In Consultation", did=1, hall=2).data,
        )
        with connect() as db:
            self.assertEqual(
                db.execute("select hall from queue where id=1").fetchone()[0], 2
            )
            start = db.execute("select start from consult where id=1").fetchone()[0]
            self.assertEqual(
                db.execute(
                    "select at from events where id=1 and action='In Consultation'"
                ).fetchone()[0],
                start,
            )
            correction = db.execute(
                "select staff,detail from audit where action='Correct status'"
            ).fetchone()
            self.assertEqual(correction["staff"], "admin")
            self.assertIn("Waiting for Vitals → Registered", correction["detail"])

    def test_stale_update_and_late_measurements(self):
        admin = client("admin")
        send(
            admin,
            "add",
            name="Timeline",
            mobile="9000000001",
            age=24,
            sex="Other",
            address="Demo",
        )
        with connect() as db:
            original = db.execute(
                "select max(rowid) from events where id=1"
            ).fetchone()[0]
        send(admin, "journey", id=1, state="Vitals Completed", revision=original)
        with connect() as db:
            taken = db.execute("select taken from vitals where id=1").fetchone()[0]
        stale = send(admin, "journey", id=1, revision=original, state="Missed")
        self.assertIn(b"The record changed", stale.data)
        send(admin, "journey", id=1, state="Called")
        response = send(
            client("nurse"),
            "nurse",
            id=1,
            bp="120/80",
            height=170,
            weight=65,
            temp=37,
            oxygen=98,
        )
        self.assertIn(b"Saved successfully", response.data)
        with connect() as db:
            row = db.execute(
                "select taken, bp, state from vitals join queue using(id) where id=1"
            ).fetchone()
            self.assertEqual(tuple(row), (taken, "120/80", "Called"))

    def test_admin_can_correct_premature_exit(self):
        admin = client("admin")
        send(
            admin,
            "add",
            name="Correction",
            mobile="9000000001",
            age=24,
            sex="Other",
            address="Demo",
        )
        send(admin, "journey", id=1, state="Vitals Completed")
        send(admin, "journey", id=1, state="In Consultation", did=1)
        send(admin, "journey", id=1, state="Completed")
        with connect() as db:
            original = db.execute(
                "select start,finish from consult where id=1"
            ).fetchone()
        rejected = send(
            client("doctor"),
            "journey",
            id=1,
            state="In Consultation",
            reason="Wrong record",
        )
        self.assertIn(b"Only an administrator", rejected.data)
        rejected = send(admin, "journey", id=1, state="In Consultation")
        self.assertIn(b"correction reason", rejected.data)
        send(
            admin, "journey", id=1, state="In Consultation", reason="Premature closure"
        )
        with connect() as db:
            corrected = db.execute(
                "select start,finish from consult where id=1"
            ).fetchone()
            self.assertEqual(tuple(corrected), (original["start"], None))
            audit = db.execute(
                "select staff,detail from audit where action='Correct status'"
            ).fetchone()
            self.assertEqual(audit["staff"], "admin")
            self.assertIn(str(original["finish"]), audit["detail"])
            self.assertIn("Premature closure", audit["detail"])

    def test_nurse_persistence_and_retry(self):
        admin = client("admin")
        nurse = client("nurse")
        send(
            admin,
            "add",
            name="Assessment",
            mobile="9000000001",
            age=24,
            sex="Other",
            address="Demo",
        )
        send(admin, "journey", id=1, state="Waiting for Vitals")
        self.assertIn(b"Assessment", nurse.get("/nurse").data)
        with connect() as db:
            db.execute("insert into vitals(id) values(1)")
        fields = {"id": 1, "bp": "120/80", "height": 170, "weight": 65, "temp": 37, "oxygen": 98}
        before = now()
        response = send(nurse, "nurse", **fields)
        after = now()
        with connect() as db:
            row = db.execute(
                "select v.pid,v.id,b.*,q.state from visits v join queue q using(id) join vitals b using(id) join patients using(pid) where name='Assessment'"
            ).fetchone()
            self.assertEqual(row["state"], "Vitals Completed")
            self.assertTrue(before <= row["taken"] <= after)
            self.assertEqual(
                tuple(
                    row[k] for k in ("bp", "height", "weight", "temp", "oxygen", "bmi")
                ),
                ("120/80", 170, 65, 37, 98, 22.5),
            )
            self.assertEqual(
                db.execute(
                    "select at from events where id=1 and action='Vitals Completed'"
                ).fetchone()[0],
                row["taken"],
            )
        with app.test_request_context():
            g.db = connect()
            stamp = local(row["taken"]).strftime("%H:%M:%S").encode()
        self.assertIn(stamp, response.data)
        self.assertIn(b'class="vitals-time">\n' + stamp, admin.get("/journey").data)
        self.assertIn(b"Vitals Completed", admin.get("/").data)
        self.assertIn(b"120/80", admin.get("/doctor").data)
        self.assertIn(b"already saved", send(nurse, "nurse", **fields).data)
        with connect() as db:
            self.assertEqual(
                [r[0] for r in db.execute("select taken from vitals")], [row["taken"]]
            )
            self.assertEqual(
                db.execute(
                    "select count(*) from events where action='Vitals Completed'"
                ).fetchone()[0],
                1,
            )

    def test_follow_up_assessment_isolation(self):
        seed()
        admin = client("admin")
        with connect() as db:
            previous = db.execute(
                "select v.id,v.pid,b.taken,c.finish from visits v join patients using(pid) join consult c using(id) join vitals b using(id) where name='Ramesh Kumar'"
            ).fetchone()
        send(admin, "add", pid=previous["pid"])
        with connect() as db:
            current = db.execute(
                "select id,kind from visits where pid=? order by id desc",
                (previous["pid"],),
            ).fetchone()
        self.assertEqual(current["kind"], "Follow-up")
        send(
            admin,
            "nurse",
            id=current["id"],
            bp="118/80",
            height=172,
            weight=71,
            temp=37,
            oxygen=97,
        )
        with connect() as db:
            self.assertEqual(
                tuple(
                    db.execute(
                        "select taken,finish from vitals join consult using(id) where id=?",
                        (previous["id"],),
                    ).fetchone()
                ),
                (previous["taken"], previous["finish"]),
            )
            self.assertEqual(
                db.execute(
                    "select bp from vitals where id=? and taken is not null",
                    (current["id"],),
                ).fetchone()[0],
                "118/80",
            )

    def test_return_and_failed_assessment(self):
        seed()
        nurse = client("nurse")
        for name, state in [
            ("Pooja Sharma", "Temporarily Away"),
            ("Suresh Jain", "Missed"),
        ]:
            with connect() as db:
                i = db.execute(
                    "select id from visits join patients using(pid) where name=?",
                    (name,),
                ).fetchone()[0]
            fields = {"id": i, "bp": "120/80", "height": 170, "weight": 65, "temp": 37, "oxygen": 98}
            self.assertIn(b"Confirm the patient", send(nurse, "nurse", **fields).data)
            self.assertIn(
                b"Check measurements",
                send(nurse, "nurse", **{**fields, "temp": 99, "returned": "yes"}).data,
            )
            with connect() as db:
                self.assertEqual(
                    db.execute("select state from queue where id=?", (i,)).fetchone()[
                        0
                    ],
                    state,
                )
                self.assertIsNone(
                    db.execute("select * from vitals where id=?", (i,)).fetchone()
                )
            send(nurse, "nurse", returned="yes", **fields)
            with connect() as db:
                self.assertEqual(
                    db.execute(
                        "select state from queue join vitals using(id) where id=? and taken is not null",
                        (i,),
                    ).fetchone()[0],
                    "Vitals Completed",
                )

    def test_verified_recovery(self):
        admin = client("admin")
        send(
            admin,
            "add",
            name="Review",
            mobile="9000000001",
            age=24,
            sex="Other",
            address="Demo",
        )
        with connect() as db:
            db.execute("insert into vitals(id,bp) values(1,'120/80')")
        self.assertIn(b"Time missing", admin.get("/journey").data)
        fields = {"id": 1, "repair_vitals": "", "reason": "Verified nurse log"}
        self.assertIn(b"verified hospital time", send(admin, "journey", **fields).data)
        at = now()
        with connect() as db:
            db.execute(
                "insert into events values(1,?,'Vitals Completed','nurse')", (at,)
            )
        self.assertIn(
            b"Only administrators", send(client("nurse"), "journey", **fields).data
        )
        send(admin, "journey", **fields)
        with connect() as db:
            self.assertEqual(
                tuple(
                    db.execute(
                        "select taken,bp,state from vitals join queue using(id)"
                    ).fetchone()
                ),
                (at, "120/80", "Vitals Completed"),
            )
