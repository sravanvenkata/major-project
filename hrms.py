import re
import uuid

from flask import g

from db import local, now, one, rows, sql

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


class WarningInput(ValueError):
    pass


class PatientService:
    def searchByMobile(self, mobile):
        return rows("select * from patients where mobile=?", mobile)

    def getPatientById(self, pid):
        return one("select * from patients where pid=?", pid)

    def createPatient(self, name, age, sex, mobile, address):
        if (
            not re.fullmatch("[0-9]{10}", mobile)
            or sex not in ("Male", "Female", "Other")
            or not 0 <= int(age) <= 120
        ):
            raise WarningInput("Check mobile (10 digits), age and sex.")
        if any(
            p["name"].casefold() == name.casefold() and p["age"] == int(age)
            for p in self.searchByMobile(mobile)
        ):
            raise WarningInput("Possible duplicate. Search existing patients first.")
        pid = sql(
            "insert into patients(ref,name,age,sex,mobile,address) values(?,?,?,?,?,?)",
            "KH-" + uuid.uuid4().hex[:12],
            name,
            age,
            sex,
            mobile,
            address,
        ).lastrowid
        return self.getPatientById(pid)

    def getPatientHistory(self, pid):
        return rows(
            """select c.*,doctor,specialty,day,(select group_concat(item,', ') from investigations where id=c.id) tests,
  (select group_concat(assessment,', ') from instructions where id=c.id) assessment,
  (select min(due) from instructions where id=c.id) due
  from visits v join consult c using(id) join doctors d on d.id=c.did where pid=? and finish is not null order by start desc""",
            pid,
        )

    def previous(self, pid):
        return next(iter(self.getPatientHistory(pid)), {})

    def getPreviousDoctor(self, pid):
        return self.previous(pid).get("doctor")

    def getPendingInvestigations(self, pid):
        return self.previous(pid).get("tests")


class AppointmentService:
    def createAppointment(self, pid, t=None):
        t = t or now()
        day = str(local(t).date())
        if not patients.getPatientById(pid):
            raise ValueError
        if one("select id from visits where pid=? and day=?", pid, day):
            raise WarningInput("Already registered today.")
        token = one("select coalesce(max(token),0)+1 n from visits where day=?", day)[
            "n"
        ]
        kind = "Follow-up" if patients.previous(pid) else "New"
        i = sql(
            "insert into visits(pid,day,token,registered,kind) values(?,?,?,?,?)",
            pid,
            day,
            token,
            t,
            kind,
        ).lastrowid
        sql("insert into queue(id) values(?)", i)
        sql("insert into events values(?,?,?,?)", i, t, states[0], g.user["name"])
        return i, token

    def getAppointments(self, day):
        return rows(
            """select v.*,name,age,sex,ref,hall,state,q.did,misses,doctor,taken,start,finish,source,
                (b.bp is not null or b.height is not null or b.weight is not null
                 or b.temp is not null or b.oxygen is not null or b.bmi is not null) as measured
                from visits v join patients using(pid) join queue q using(id) left join doctors d on d.id=q.did left join vitals b on b.id=v.id left join consult c on c.id=v.id where day=? order by token""",
            day,
        )


class DoctorService:
    def getDoctors(self):
        return rows("select * from doctors")

    def getDoctorAvailability(self, did):
        return one("select available from doctors where id=?", did)["available"]


patients = PatientService()
appointments = AppointmentService()
doctors = DoctorService()
