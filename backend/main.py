"""Case workflow and SQLite persistence for the local Delivery Failure demo."""
import argparse
import csv
import json
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "database"
REASONS = (
    "Customer Unavailable", "Phone Not Reachable", "Incorrect Address",
    "Incomplete Address", "Customer Refused Delivery", "Package Damaged in Transit",
    "Courier Delay", "Return to Warehouse Required",
)
STATUSES = (
    "New", "Pending Customer", "Pending Courier", "Reattempt Scheduled",
    "Reattempt Completed", "Returned to Warehouse", "Resolved", "Closed",
)
CHECKLIST = (
    "Customer Contact Available", "Address Completeness Checked",
    "Courier Remarks Captured", "Reattempt Eligibility Confirmed", "Next Action Selected",
)
EXCEPTIONS = {
    "contact": "Missing Customer Contact",
    "address": "Incomplete Address",
    "remarks": "Unclear Courier Remarks",
    "limit": "Reattempt Limit Reached",
    "photo": "Damaged Package Photo Not Available",
    "confirmation": "Customer Confirmation Pending",
}
REATTEMPT_LIMIT = 2
ROLES = {
    "Analyst": "Back-Office Operations Analyst",
    "Support": "Customer Support Executive",
    "Coordinator": "Delivery Coordination Associate",
}
FIELD_LABELS = {
    "order_number": "Order Number", "customer_name": "Customer Name",
    "customer_contact": "Customer Contact", "email": "Email",
    "delivery_address": "Delivery Address", "pincode": "Pincode",
    "product_category": "Product Category", "courier_partner": "Courier Partner",
    "attempt_date": "Delivery Attempt Date", "failure_reason": "Failure Reason",
    "courier_remarks": "Courier Remarks", "owner": "Assigned Owner",
    "response": "Customer or Courier Response",
    "address_verified": "Address Verified", "photo_available": "Damage Photo Available",
    "customer_confirmed": "Customer Confirmed",
}
BOOL_FIELDS = ("address_verified", "photo_available", "customer_confirmed")
REQUIRED = (
    "order_number", "customer_name", "delivery_address", "courier_partner",
    "attempt_date", "failure_reason", "owner",
)
ACTIONS = (
    "Contact Customer", "Contact Courier", "Verify Address", "Schedule Reattempt",
    "Escalate to Manager", "Return to Warehouse", "Other",
)
DRAFT_EVENTS = {
    "summary": "AI Summary", "customer": "Customer Message", "internal": "Internal Note",
    "next_action": "Next Action", "response": "Response Comment",
}


def validated_details(values):
    details = {}
    for key, label in FIELD_LABELS.items():
        value = values.get(key)
        if key in BOOL_FIELDS:
            if value is not None and not isinstance(value, bool):
                raise ValueError(f"{label} must be a checkbox value.")
            details[key] = value is True
            continue
        if key == "attempt_date" and isinstance(value, date):
            value = value.isoformat()
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{label} must be text.")
        details[key] = (value or "").strip()
        maximum = 1500 if key in ("delivery_address", "courier_remarks", "response") else 250
        if len(details[key]) > maximum:
            raise ValueError(f"{label} must be at most {maximum} characters.")
    for key in REQUIRED:
        if not details[key]:
            raise ValueError(f"{FIELD_LABELS[key]} is required.")
    if not (details["customer_contact"] or details["email"]):
        raise ValueError("Customer Contact or email is required.")
    if details["failure_reason"] not in REASONS or details["owner"] not in ROLES:
        raise ValueError("Select a valid failure reason and assigned owner.")
    try:
        details["attempt_date"] = date.fromisoformat(details["attempt_date"]).isoformat()
    except ValueError as exc:
        raise ValueError("Use a valid delivery attempt date.") from exc
    return details


def blockers(case):
    data = case["details"]
    conditions = {
        "contact": not (data["customer_contact"] or data["email"]) or CHECKLIST[0] not in case["checklist"],
        "address": not (data["pincode"] and data["address_verified"]) or CHECKLIST[1] not in case["checklist"],
        "remarks": not data["courier_remarks"] or CHECKLIST[2] not in case["checklist"],
        "limit": case["attempts"] >= REATTEMPT_LIMIT,
        "photo": data["failure_reason"] == REASONS[5] and not data["photo_available"],
        "confirmation": not data["customer_confirmed"],
    }
    return [key for key, active in conditions.items() if active]


def eligible(case):
    return (
        case["details"]["failure_reason"] != REASONS[7]
        and set(case["checklist"]) == set(CHECKLIST)
        and not blockers(case)
    )


def checklist_result(case):
    checked = len(case["checklist"])
    return "Pass" if checked == len(CHECKLIST) else "Partial" if checked else "Fail"


def read_fixture(directory, filename, key):
    with (directory / filename).open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    result = {row[key]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError(f"Duplicate fixture key in {filename}")
    return result


class Store:
    def __init__(self, path):
        self.path = Path(path)
        with self.transaction() as con:
            con.executescript((DATABASE / "schema.sql").read_text(encoding="utf-8"))

    @contextmanager
    def transaction(self, write=False):
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys = ON")
            con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with con:
                yield con
        finally:
            con.close()

    @staticmethod
    def decode(row):
        case = dict(row)
        for key in ("details", "checklist", "acknowledged"):
            case[key] = json.loads(case[key])
        return case

    @staticmethod
    def permit(actor, allowed=ROLES):
        if actor not in allowed:
            raise PermissionError("This role cannot perform the selected action.")

    @staticmethod
    def log(con, case_id, actor, event, detail):
        con.execute(
            "INSERT INTO audit (case_id, actor, role, event, detail) VALUES (?, ?, ?, ?, ?)",
            (case_id, actor, ROLES.get(actor, "System"), event, json.dumps(detail)),
        )

    def list_cases(self, actor):
        self.permit(actor)
        with self.transaction() as con:
            cases = [self.decode(row) for row in con.execute(
                "SELECT * FROM cases ORDER BY created_at DESC, case_id DESC"
            )]
        return [case for case in cases if actor != "Support" or case["details"]["owner"] == actor]

    def load(self, con, actor, case_id, revision=None):
        self.permit(actor)
        row = con.execute("SELECT * FROM cases WHERE case_id = ?", (case_id,)).fetchone()
        if row is None:
            raise ValueError("Case was not found.")
        case = self.decode(row)
        if actor == "Support" and case["details"]["owner"] != actor:
            raise PermissionError("Support can access assigned cases only.")
        if revision is not None:
            if revision != case["revision"]:
                raise ValueError("The case changed. Reload it before saving.")
            if case["status"] == "Closed":
                raise ValueError("Closed cases are read-only.")
        return case

    @contextmanager
    def change(self, actor, case_id, revision, allowed=ROLES):
        self.permit(actor, allowed)
        if type(revision) is not int or revision < 0:
            raise ValueError("A current case revision is required.")
        with self.transaction(write=True) as con:
            case = self.load(con, actor, case_id, revision)
            before = set(blockers(case))
            yield con, case
            after = set(blockers(case))
            case["acknowledged"] = sorted(after.intersection(case["acknowledged"]))
            for key in sorted(after - before):
                self.log(con, case_id, actor, "Exception Flagged", {"exception": EXCEPTIONS[key]})
            for key in sorted(before - after):
                self.log(con, case_id, actor, "Exception Resolved", {"exception": EXCEPTIONS[key]})
            con.execute(
                """UPDATE cases SET details = ?, status = ?, checklist = ?, acknowledged = ?,
                   attempts = ?, revision = revision + 1 WHERE case_id = ?""",
                (json.dumps(case["details"]), case["status"], json.dumps(case["checklist"]),
                 json.dumps(case["acknowledged"]), case["attempts"], case_id),
            )

    def create(self, actor, values):
        self.permit(actor, ("Analyst", "Support"))
        details = validated_details(values)
        if actor == "Support" and details["owner"] != actor:
            raise PermissionError("Support can create cases assigned to Support.")
        with self.transaction(write=True) as con:
            prefix = f"DFC-{date.today().year}"
            last = con.execute(
                "SELECT max(CAST(substr(case_id, 9) AS INTEGER)) FROM cases WHERE case_id LIKE ?",
                (prefix + "%",),
            ).fetchone()[0]
            # The first ten identifiers of the fixture year are reserved for imported cases.
            reserved = 10 if prefix == "DFC-2026" else 0
            case_id = f"{prefix}{max(last or 0, reserved) + 1:05d}"
            con.execute("INSERT INTO cases (case_id, details) VALUES (?, ?)", (case_id, json.dumps(details)))
            self.log(con, case_id, actor, "Case Created", {"status": "New"})
            for key in blockers(self.load(con, actor, case_id)):
                self.log(con, case_id, actor, "Exception Flagged", {"exception": EXCEPTIONS[key]})
            return case_id

    def edit(self, actor, case_id, revision, values):
        details = validated_details(values)
        if actor == "Support" and details["owner"] != actor:
            raise PermissionError("Support cannot reassign cases.")
        with self.change(actor, case_id, revision) as (con, case):
            for field, value in details.items():
                previous = case["details"][field]
                if previous != value:
                    case["details"][field] = value
                    self.log(con, case_id, actor, "Field Updated", {
                        "field": FIELD_LABELS[field], "old": previous, "new": value,
                    })

    def save_checklist(self, actor, case_id, revision, checked):
        if not set(checked).issubset(CHECKLIST):
            raise ValueError("Unsupported checklist item.")
        with self.change(actor, case_id, revision, ("Analyst", "Coordinator")) as (con, case):
            case["checklist"] = [item for item in CHECKLIST if item in checked]
            self.log(con, case_id, actor, "Checklist Saved", {
                "checked": case["checklist"], "result": checklist_result(case),
            })

    def acknowledge(self, actor, case_id, revision, key):
        with self.change(actor, case_id, revision) as (con, case):
            if key not in blockers(case) or key in case["acknowledged"]:
                raise ValueError("Select an active, unacknowledged exception.")
            case["acknowledged"].append(key)
            self.log(con, case_id, actor, "Exception Acknowledged", {"exception": EXCEPTIONS[key]})

    def schedule(self, actor, case_id, revision, owner, due):
        if owner not in ROLES or due < date.today():
            raise ValueError("Choose an owner and a date today or later.")
        with self.change(actor, case_id, revision, ("Analyst", "Coordinator")) as (con, case):
            if case["status"] not in STATUSES[:3] + ("Reattempt Completed",) or not eligible(case):
                raise ValueError("Scheduling requires an eligible case, a passed checklist and zero active exceptions.")
            con.execute(
                "INSERT INTO reattempts (case_id, owner, due, status) VALUES (?, ?, ?, 'scheduled')",
                (case_id, owner, due.isoformat()),
            )
            self.log(con, case_id, actor, "Reattempt Scheduled", {"owner": owner, "due": due.isoformat()})
            self.set_status(con, case, actor, "Reattempt Scheduled")

    def finish_reattempt(self, actor, case_id, revision, completed):
        with self.change(actor, case_id, revision, ("Analyst", "Coordinator")) as (con, case):
            updated = con.execute(
                "UPDATE reattempts SET status = ? WHERE case_id = ? AND status = 'scheduled'",
                ("completed" if completed else "cancelled", case_id),
            )
            if updated.rowcount != 1 or case["status"] != "Reattempt Scheduled":
                raise ValueError("This case has no active reattempt.")
            case["attempts"] += int(completed)
            self.log(con, case_id, actor, "Reattempt Completed" if completed else "Reattempt Cancelled", {})
            self.set_status(con, case, actor, "Reattempt Completed" if completed else "Pending Courier")

    def set_status(self, con, case, actor, status, comment=""):
        previous = case["status"]
        case["status"] = status
        self.log(con, case["case_id"], actor, "Status Changed", {
            "old": previous, "new": status, "comment": comment.strip(),
        })

    def transition(self, actor, case_id, revision, status, comment=""):
        with self.change(actor, case_id, revision) as (con, case):
            previous = case["status"]
            if status not in STATUSES or status in ("New", previous, "Reattempt Scheduled", "Reattempt Completed"):
                raise ValueError("Select a valid new status. Use the reattempt controls for scheduling and completion.")
            if previous == "Reattempt Scheduled":
                raise ValueError("Complete or cancel the scheduled reattempt first.")
            if status == "Closed" and previous not in ("Resolved", "Returned to Warehouse"):
                raise ValueError("Resolve the case or return it to the warehouse before closing.")
            if status == "Returned to Warehouse":
                self.permit(actor, ("Analyst", "Coordinator"))
                if case["details"]["failure_reason"] != REASONS[7] and "limit" not in blockers(case):
                    raise ValueError("A return requires the matching failure reason or a reached reattempt limit.")
            self.set_status(con, case, actor, status, comment)

    def add_task(self, actor, case_id, revision, description, priority, owner, due, action):
        description = description.strip()
        if not 0 < len(description) <= 500 or priority not in ("High", "Medium", "Low"):
            raise ValueError("Enter a description up to 500 characters and choose a priority.")
        if owner not in ROLES or due < date.today() or action not in ACTIONS:
            raise ValueError("Choose an owner, action and date today or later.")
        with self.change(actor, case_id, revision) as (con, _):
            task_id = con.execute(
                """INSERT INTO tasks (case_id, description, priority, owner, due, action)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (case_id, description, priority, owner, due.isoformat(), action),
            ).lastrowid
            self.log(con, case_id, actor, "Task Created", {"task": task_id, "action": action})

    def complete_task(self, actor, case_id, revision, task_id, resolution):
        resolution = resolution.strip()
        if not resolution:
            raise ValueError("A resolution note is required.")
        with self.change(actor, case_id, revision) as (con, _):
            updated = con.execute(
                "UPDATE tasks SET resolution = ? WHERE case_id = ? AND id = ? AND resolution IS NULL",
                (resolution, case_id, task_id),
            )
            if updated.rowcount != 1:
                raise ValueError("This task is missing or already completed.")
            self.log(con, case_id, actor, "Task Completed", {"task": task_id, "resolution": resolution})

    def save_draft(self, actor, case_id, revision, draft, text):
        text = text.strip()
        if not 0 < len(text) <= 8000 or draft.kind not in DRAFT_EVENTS:
            raise ValueError("Enter a draft up to 8,000 characters.")
        with self.change(actor, case_id, revision) as (con, _):
            tag = DRAFT_EVENTS[draft.kind]
            generated_event = {"customer": "Drafted", "internal": "Drafted"}.get(draft.kind, "Generated")
            self.log(con, case_id, actor, f"{tag} {generated_event}", {
                "source": draft.source, "generated_at": draft.generated_at, "recipient": draft.recipient,
            })
            self.log(con, case_id, actor, f"{tag} Saved", {"text": text, "recipient": draft.recipient})

    def related(self, actor, case_id):
        with self.transaction() as con:
            self.load(con, actor, case_id)
            return tuple([
                dict(row) for row in con.execute(
                    f"SELECT * FROM {table} WHERE case_id = ? ORDER BY id DESC", (case_id,)
                )
            ] for table in ("tasks", "reattempts", "audit"))

    def seed(self, directory=DATABASE / "sample_data"):
        customers = read_fixture(directory, "customers.csv", "customer_id")
        orders = read_fixture(directory, "orders.csv", "order_id")
        samples = read_fixture(directory, "delivery_failure_cases.csv", "case_id")
        reason_aliases = {"Package Damaged": REASONS[5], "Return To Warehouse": REASONS[7]}
        status_names = {status.upper().replace(" ", "_"): status for status in STATUSES}
        with self.transaction(write=True) as con:
            loaded = 0
            for sample_id, sample in samples.items():
                order = orders[sample["order_id"]]
                customer = customers[order["customer_id"]]
                case_id = f"DFC-2026{int(sample_id):05d}"
                status = status_names[sample["status"]]
                number = int(customer["customer_id"])
                details = validated_details({
                    "order_number": order["order_number"], "product_category": order["product_category"],
                    "customer_name": f"Demo Customer {number}",
                    "email": f"customer{number}@example.invalid",
                    "delivery_address": f"{number} Example Street", "pincode": "000000",
                    "courier_partner": sample["courier_partner"], "attempt_date": "2026-06-05",
                    "failure_reason": reason_aliases.get(sample["failure_reason"], sample["failure_reason"]),
                    "owner": tuple(ROLES)[(int(sample_id) - 1) % len(ROLES)],
                })
                reattempt = status in ("Reattempt Scheduled", "Reattempt Completed")
                if reattempt:
                    details.update(address_verified=True, customer_confirmed=True, courier_remarks="Demo remarks verified.")
                inserted = con.execute(
                    """INSERT INTO cases (case_id, details, status, checklist, attempts)
                       VALUES (?, ?, ?, ?, ?) ON CONFLICT(case_id) DO NOTHING""",
                    (case_id, json.dumps(details), status, json.dumps(CHECKLIST if reattempt else []),
                     int(status == "Reattempt Completed")),
                ).rowcount
                if not inserted:
                    continue
                loaded += 1
                self.log(con, case_id, "Fixture loader", "Case Imported", {"status": status, "source_id": sample_id})
                if reattempt:
                    con.execute(
                        "INSERT INTO reattempts (case_id, owner, due, status) VALUES (?, ?, ?, ?)",
                        (case_id, "Coordinator", "2026-06-06",
                         "scheduled" if status == "Reattempt Scheduled" else "completed"),
                    )
        return loaded


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Initialise a local demo database from the supplied CSV fixtures.")
    parser.add_argument("--db", type=Path, default=Path("delivery.sqlite3"))
    args = parser.parse_args()
    print(f"Imported {Store(args.db).seed()} cases.")
