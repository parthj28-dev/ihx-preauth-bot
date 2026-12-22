"""Checks for aadhaar_check.py. Run:  python test_aadhaar.py
No internet or Gemini key needed: Gemini is replaced by a stand-in that returns
a chosen answer, so each situation can be tested on real PDF and photo files."""
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import aadhaar_check as A  # noqa: E402
from data_source import Patient, validate  # noqa: E402

A.time.sleep = lambda s: None
failures = 0


def check(title, got, want):
    global failures
    ok = got == want
    failures += not ok
    print(("ok    " if ok else "FAIL  ") + title + ("" if ok else f"   (got {got!r}, want {want!r})"))


def with_check(base11):
    return next(base11 + d for d in "0123456789" if A.verhoeff_valid(base11 + d))


NUM, OTHER = with_check("23456789012"), with_check("34567890123")

# --- numbers ---------------------------------------------------------------
check("valid number accepted", A.clean_aadhaar(NUM)[0], NUM)
check("spaces ignored", A.clean_aadhaar(f"{NUM[:4]} {NUM[4:8]} {NUM[8:]}")[0], NUM)
check("one wrong digit rejected", A.clean_aadhaar(NUM[:-1] + str((int(NUM[-1]) + 1) % 10))[0], None)
check("two swapped digits rejected", A.clean_aadhaar(NUM[:3] + NUM[4] + NUM[3] + NUM[5:])[0], None)
check("11 digits rejected", A.clean_aadhaar(NUM[:-1])[0], None)
check("starting with 1 rejected", A.clean_aadhaar("1" + NUM[1:])[0], None)
check("16-digit VID rejected", "VID" in (A.clean_aadhaar("9123456789012345")[1] or ""), True)

# --- names -----------------------------------------------------------------
for a, b, want in [("RAMADEVI", "Rama Devi", True), ("DEVI", "Rama Devi", False),
                   ("LAKSHMI D R", "Lakshmi Devi R", True), ("RAMAIAH", "Ramaiah K", True),
                   ("SHIVAMMA", "Siddamma", False), ("NAGARATHNA", "Nagarathnamma", False),
                   ("SURESH KUMAR", "Suresh", False)]:
    check(f"names {a!r} / {b!r}", A.names_match(a, b), want)

# --- whole card check on real files ------------------------------------------
import pymupdf  # noqa: E402

tmp = Path(tempfile.mkdtemp())
for d in ("PDFCARD", "JPGCARD", "NOCARD"):
    (tmp / d).mkdir()
pdf = pymupdf.open()
page = pdf.new_page()
page.insert_text((50, 80), "AADHAAR SAMPLE")
pdf.save(tmp / "PDFCARD" / "PATIENT ADHAR CARD.pdf")
page.get_pixmap().save(tmp / "JPGCARD" / "aadhaar_front.jpg")
(tmp / "NOCARD" / "preauth.pdf").write_bytes((tmp / "PDFCARD" / "PATIENT ADHAR CARD.pdf").read_bytes())

os.environ["GEMINI_API_KEY"] = "test-key"
CFG = {"aadhaar_check": {"read_card_with_ai": True, "gemini_model": "x", "card_required": True,
                         "block_on_name_mismatch": True, "block_on_edit_signs": False}}
READ = {"aadhaar_number": f"{NUM[:4]} {NUM[4:8]} {NUM[8:]}", "vid_number": None, "name": "Rama Devi",
        "year_or_date_of_birth": "1958", "gender": "FEMALE", "looks_edited": False}


def patient(name, aadhaar):
    return Patient(urn="1234567890123456", patient_name=name, mobile="9000000000", district="Mysore",
                   aadhaar=aadhaar, admission_dt=datetime(2026, 12, 2, 16, 17),
                   discharge_dt=datetime(2026, 12, 2, 23, 0), diagnosis="CATARACT IN LEFT EYE",
                   treatment_details="CATARACT IN LEFT EYE", package_code="2A.S3.00029",
                   doctor_name="SAMPLE DOCTOR")


def stand_in(reply):
    def ask(img, mime, page_no, key, model):
        if isinstance(reply, Exception):
            raise reply
        return reply
    return ask


def run(folder, p, reply):
    problems, _ = A.check_patient(p, CFG, tmp / folder if folder else None, ask=stand_in(reply))
    return bool(problems + [x for x in validate(p) if "Aadhaar" in x])


check("card matches sheet (PDF) -> runs", run("PDFCARD", patient("RAMADEVI", NUM), READ), False)
check("card matches sheet (photo) -> runs", run("JPGCARD", patient("RAMADEVI", NUM), READ), False)
p = patient("RAMADEVI", "")
check("blank sheet Aadhaar -> runs", run("PDFCARD", p, READ), False)
check("blank sheet Aadhaar -> filled from card", p.aadhaar, NUM)
check("card number differs -> stops", run("PDFCARD", patient("RAMADEVI", OTHER), READ), True)
check("Gemini returns the VID -> stops", run("PDFCARD", patient("RAMADEVI", NUM),
                                             dict(READ, aadhaar_number="9123 4567 8901 2345")), True)
check("Gemini misreads a digit -> stops", run("PDFCARD", patient("RAMADEVI", NUM),
                                              dict(READ, aadhaar_number=NUM[:-1] + "0" if NUM[-1] != "0" else NUM[:-1] + "1")), True)
check("family member's card (name) -> stops", run("PDFCARD", patient("DEVI", NUM), READ), True)
check("card looks edited -> warns, runs", run("PDFCARD", patient("RAMADEVI", NUM),
                                              dict(READ, looks_edited=True, edit_signs="pasted digits")), False)
check("no card in folder -> stops", run("NOCARD", patient("RAMADEVI", NUM), READ), True)
check("Gemini unreachable -> stops", run("PDFCARD", patient("RAMADEVI", NUM), RuntimeError("down")), True)
del os.environ["GEMINI_API_KEY"]
check("no Gemini key -> stops", run("PDFCARD", patient("RAMADEVI", NUM), READ), True)

print(f"\n{'All checks passed' if not failures else f'{failures} check(s) FAILED'}")
sys.exit(1 if failures else 0)
