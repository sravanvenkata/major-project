from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from db import cfg, local, rows
from hrms import appointments

issue_labels = {
    "Missed token": "Missed Queue / Token",
    "Hall 2 coordination": "Waiting Hall Coordination",
    "Repeated assessment": "Repeated Vitals / Investigation",
    "Different doctor": "Wrong Doctor Allocation",
}
categories = list(issue_labels.values())


def average(values):
    return round(sum(values) / len(values), 1) if values else "—"


def stats(visits):
    def minutes(a, b, source=None):
        return [
            (v[b] - v[a]) / 60
            for v in visits
            if v[b] is not None
            and v[a] is not None
            and v[b] >= v[a]
            and (not source or v["source"] == source)
        ]

    wait = minutes("registered", "start")
    new = sum(v["kind"] == "New" for v in visits)
    counts = {
        "Registrations": len(visits),
        "New patients": new,
        "Follow-ups": len(visits) - new,
        "Waiting": sum(not v["start"] for v in visits),
        "In Consultation": sum(bool(v["start"] and not v["finish"]) for v in visits),
        "Completed": sum(bool(v["finish"]) for v in visits),
        "Avg wait · min": average(wait),
        "Max wait · min": round(max(wait), 1) if wait else "—",
    }
    stages = {
        "Registration → vitals": minutes("registered", "taken"),
        "Vitals → doctor": minutes("taken", "start"),
        "Consultation · recorded": minutes("start", "finish", "Recorded"),
        "Consultation · inferred": minutes("start", "finish", "Inferred"),
    }
    return counts, {k: (average(x), len(x)) for k, x in stages.items()}


def report(day):
    date = datetime.strptime(day, "%Y-%m-%d").date()
    start = datetime.combine(date, datetime.min.time(), tzinfo=ZoneInfo(cfg()["zone"]))
    issues = rows(
        "select issues.*,pid,ref from issues join visits using(id) join patients using(pid) where at>=? and at<? order by at desc",
        int((start - timedelta(days=27)).timestamp()),
        int((start + timedelta(days=1)).timestamp()),
    )
    ages = [(date - local(i["at"]).date()).days for i in issues]
    recent = [i for i, a in zip(issues, ages) if not a]
    for issue in recent:
        issue["category"] = issue_labels.get(issue["category"], issue["category"])
    times = [x["minutes"] for x in recent if x["minutes"] is not None]
    counts, stages = stats(appointments.getAppointments(day))
    return {
        "selected": day,
        "counts": counts,
        "stages": stages,
        "issues": recent,
        "affected": len({x["pid"] for x in recent}),
        "totalMinutes": round(sum(times), 2),
        "avg": average(times),
        "samples": len(times),
        "distribution": {
            k: sum(i["category"] == k for i in recent) for k in categories
        },
        "daily": {
            str(date - timedelta(days=x)): ages.count(x) for x in reversed(range(7))
        },
        "weekly": {
            "Through "
            + str(date - timedelta(days=x * 7)): sum(a // 7 == x for a in ages)
            for x in reversed(range(4))
        },
    }
