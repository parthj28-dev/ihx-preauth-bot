"""Tests for shared patient names and claims filed twice. Made-up data, no internet.
Run:  python test_case_checks.py"""
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import openpyxl

import case_checks as cc
import data_source as ds

A, B = "1111222233334444", "5555666677778888"
AA, AB = "200000000111", "200000000225"
DAY = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=1)
bad = 0


def check(what, ok):
    global bad
    bad += not ok
    print(("ok    " if ok else "FAIL  ") + what)


def excel(path, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    cols = ["urn", "patient_name", "mobile", "district", "aadhaar", "admission_dt", "discharge_dt",
            "diagnosis", "package_code", "doctor_name", "docs_folder", "status"]
    ws.append(cols)
    for r in rows:
        d = dict(mobile="9000000001", district="Mysore", diagnosis="CATARACT IN LEFT EYE", package_code="2A.S3.00029",
                 doctor_name="TEST DOC", admission_dt=DAY.strftime("%d/%m/%Y %H:%M"),
                 discharge_dt=(DAY + timedelta(hours=8)).strftime("%d/%m/%Y %H:%M"))
        d.update(r)
        ws.append([d.get(c) for c in cols])
    wb.save(path)


HEAD = ["Card Number", "URN", "Patient Name", "Patient Contact No", "Memeber District", "Package Code",
        "Date Of Admission", "Date Of Discharge", "Approval Remarks", "Paid Status", "Status", "Status",
        "Current Status", "Preauth Initiated", "Claim Rejected Datetime"]


def report(path, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(HEAD)
    for card, name, *st in rows:
        ws.append([card, "9999999999", name, "9000000001", "Mysore", "2A.S3.00029", DAY, DAY + timedelta(hours=8),
                   "FOR RIGHT EYE"] + st + [None] * (6 - len(st)))
    wb.save(path)


def main():
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        root, x = t / "docs", t / "p.xlsx"
        cc.LEDGER = t / "ledger.json"
        cfg = {"data_source": "excel", "excel_path": str(x), "defaults": {},
               "yeshasvini_report": {"path": str(t / "r.xlsx")}}
        root.mkdir()

        def run():
            cases = ds.get_all_cases(cfg)
            return [cc.check_case(p, cases, cc.load_ledger(), root) for p in ds.get_patients(cfg)]

        def stops(rows):
            excel(x, rows)
            return ["; ".join(p) for p, _ in run()]

        L = "LAKSHMAMMA"
        a, b = dict(urn=A, patient_name=L, aadhaar=AA), dict(urn=B, patient_name=L, aadhaar=AB)

        print("Shared names and folders")
        (root / L).mkdir()
        r = stops([a, b])
        check("two patients with one name and one folder: both stop", all("also named" in s for s in r) and len(r) == 2)
        r = stops([a, dict(b, patient_name=" lakshmamma ")])
        check("same with different capitals and spaces", all("also named" in s for s in r))
        r = stops([dict(a, status="SUBMITTED"), b])
        check("the first one already submitted: the second still stops", len(r) == 1 and "also named" in r[0])
        (root / f"{L} {A}").mkdir()
        r = stops([a, b])
        check("only one has their own folder: the other still stops", r[0] == "" and "also named" in r[1])
        (root / f"{L} {B[-4:]}").mkdir()
        check("each has their own folder (URN, or its last 4 digits): both run", stops([a, b]) == ["", ""])
        ps = ds.get_patients(cfg)
        got = [cc.find_folder(root, p.patient_name, p.urn, p.docs_folder)[0].name for p in ps]
        check("and each gets the right folder", got == [f"{L} {A}", f"{L} {B[-4:]}"])
        (root / f"{L} {B}").mkdir()
        (root / f"{L} {B[-4:]}" / "aadhaar.pdf").write_bytes(b"x")
        check("an empty folder doesn't hide the filled one", cc.find_folder(root, L, B)[0].name == f"{L} {B[-4:]}")
        r = stops([dict(a, docs_folder=L), dict(b, docs_folder=L)])
        check("same docs_folder typed for both: both stop", all("different patient" in s for s in r))
        r = stops([dict(a, urn="1111222233339999"), dict(b, urn="5555666677779999")])
        check("same name and same last 4 digits, no own folders: both stop", all("also named" in s for s in r))
        (root / f"{L} 9999").mkdir()
        r = stops([dict(a, urn="1111222233339999"), dict(b, urn="5555666677779999")])
        check("... and one '9999' folder between them: both stop", all("different patient" in s for s in r))
        r = stops([dict(a, patient_name="SAVITHA"), dict(b, patient_name="RAMA", docs_folder="SAVITHA")])
        check("different names pointed at one folder: both stop", all("different patient" in s for s in r))
        r = stops([a, dict(a, aadhaar=AB, admission_dt=(DAY + timedelta(days=2)).strftime("%d/%m/%Y %H:%M"),
                           discharge_dt=(DAY + timedelta(days=3)).strftime("%d/%m/%Y %H:%M"))])
        check("same name AND same URN but different Aadhaar (family): both stop", all("different patient" in s for s in r))
        check("ordinary patients with different names: both run",
              stops([dict(a, patient_name="RAMAIAH"), dict(b, patient_name="RAMAIAH K")]) == ["", ""])

        print("\nFiled twice")
        one = dict(a, patient_name="SAVITHA")
        r = stops([one, one])
        check("same case typed twice: only the first runs", r[0] == "" and "same patient and admission" in r[1])
        r = stops([dict(one, status="SUBMITTED"), one])
        check("same case typed again after submitting: stops", "marked submitted" in r[0])
        excel(x, [one])
        p = ds.get_patients(cfg)[0]
        cc.record(p, "UNKNOWN")
        check("window closed before answering: stops next time", "never told" in stops([one])[0])
        cc.record(p, None)
        check("answered 'not submitted': can run again", stops([one]) == [""])
        cc.record(p, "SUBMITTED")
        check("submitted, but the status cell was never filled: stops", "already submitted" in stops([one])[0])
        check("status AGAIN: runs on purpose", stops([dict(one, status="AGAIN")]) == [""])
        later = dict(one, admission_dt=(DAY + timedelta(days=20)).strftime("%d/%m/%Y %H:%M"),
                     discharge_dt=(DAY + timedelta(days=21)).strftime("%d/%m/%Y %H:%M"))
        excel(x, [later])
        pr, notes = run()[0]
        check("same patient, later admission: runs, with a CHECK note", not pr and any("already has a claim" in n for n in notes))
        r = stops([dict(b, patient_name="SAVITHA")])
        check("namesake of someone submitted earlier, whose row is gone: stops", "also named" in r[0])
        cc.LEDGER.write_text("{broken")
        try:
            run()
            check("damaged record of submitted claims: stops", False)
        except RuntimeError:
            check("damaged record of submitted claims: stops", True)
        cc.LEDGER.unlink()

        print("\nYeshasvini's claim report")
        cfg["data_source"] = "yeshasvini_report"
        N = [f"10000000000000{i:02d}" for i in range(12)]
        report(t / "r.xlsx", [
            (N[0], "NEW ONE"),
            (N[1], "PAID", "Paid in First Attempt", "Paid", "Approved"),
            (N[2], "APPROVED", None, None, "Approved", "Auditor Approved"),
            (N[3], "PENDING", None, "Pending"),
            (N[4], "STARTED", None, None, None, None, DAY),
            (N[5], "REJECTED", None, None, None, None, None, DAY),
            (N[6], "DENIED", None, "Pre auth denied"),
            (N[7], "UNPAID", "Unpaid"),
            (N[8], "NOTAPP", None, "Not Approved"),
            (N[9], "ODD WORD", None, "Zxcv"),
            (N[10], "DASHES", "-", "NA", " "),
        ])
        sk = []
        left = [p.patient_name for p in ds.get_patients(cfg, sk)]
        why = {n: w for n, _, w in sk}
        check("only rows with no claim are left", left == ["NEW ONE", "DASHES"])
        check("paid / approved named as such", why["PAID"] == "already paid" and why["APPROVED"] == "already approved")
        check("unpaid and not approved aren't called paid or approved",
              "already on" in why["UNPAID"] and "already on" in why["NOTAPP"])
        check("rejected and denied are listed for a person", why["REJECTED"].startswith("rejected") and why["DENIED"].startswith("rejected"))
        check("a status the bot doesn't know: left out", "Zxcv" in why["ODD WORD"])
        cc.record(ds.get_patients(cfg)[0], "SUBMITTED")
        sk = []
        left = [p.patient_name for p in ds.get_patients(cfg, sk)]
        check("submitted with the bot: remembered and left out next time",
              left == ["DASHES"] and ("NEW ONE", N[0], "already submitted with this bot") in sk)
        wb = openpyxl.load_workbook(t / "r.xlsx")
        for c in wb.active[1]:
            if c.value in ("Paid Status", "Status", "Current Status", "Preauth Initiated", "Claim Rejected Datetime"):
                c.value = "x"
        wb.save(t / "r.xlsx")
        try:
            ds.get_patients(cfg)
            check("report without status columns: stops", False)
        except ValueError:
            check("report without status columns: stops", True)
    print("\nAll checks passed" if not bad else f"\n{bad} FAILED")
    return bad


if __name__ == "__main__":
    raise SystemExit(1 if main() else 0)
