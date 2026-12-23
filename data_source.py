"""Where patient records come from.

The bot only calls get_patients(config) and gets back a list of Patient objects.
Today that reads an Excel sheet. Once the HIS screens are known, HISSource gets
filled in and the bot itself does not change.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, fields
from datetime import datetime
from pathlib import Path

import pandas as pd

from case_checks import Case, ledger_match, load_ledger


@dataclass
class Patient:
    urn: str
    patient_name: str
    mobile: str
    district: str
    aadhaar: str
    admission_dt: datetime
    discharge_dt: datetime
    line_of_treatment: str = ""
    treatment: str = ""
    diagnosis: str = ""
    treatment_details: str = ""
    doctor_name: str = ""
    doctor_reg_no: str = ""
    doctor_mobile: str = ""
    room_type: str = ""
    package_code: str = ""
    docs_folder: str = ""          # blank = <docs_root>\<patient_name>
    remarks: str = ""
    payer: str = ""
    member_urn: str = ""          # the 10-digit URN IHX shows on the member card, to check the pick
    age: str = ""
    gender: str = ""
    source_notes: list = field(default_factory=list, repr=False)
    row_ref: str = field(default="", repr=False)  # e.g. "Excel row 4", for logs
    again: bool = field(default=False, repr=False)  # status AGAIN: file it again on purpose
    excel_row: int = field(default=0, repr=False)  # sheet row number, for writing status back

    def apply_defaults(self, defaults: dict) -> "Patient":
        for f in fields(self):
            if f.name in defaults and not str(getattr(self, f.name) or "").strip():
                setattr(self, f.name, str(defaults[f.name]))
        return self


REQUIRED = ["urn", "patient_name", "mobile", "district", "aadhaar", "admission_dt", "discharge_dt"]


def _clean(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)  # Excel turns long numbers into floats
    return str(v).strip()


def _digits(v) -> str:
    return "".join(ch for ch in re.sub(r"\.0$", "", _clean(v)) if ch.isdigit())


def phone10(v) -> str:
    """10 digits, also accepting +91 or a leading 0. Anything else is returned as typed,
    so validate() stops it: cutting an 11-digit typo to 10 digits would file a wrong number."""
    d = _digits(v)
    if len(d) == 12 and d.startswith("91") or len(d) == 11 and d.startswith("0"):
        return d[-10:]
    return d


def eye_side(text: str) -> str:
    """RIGHT, LEFT, BOTH, or "" when the text doesn't say."""
    t = " " + re.sub(r"[^A-Z]", " ", str(text or "").upper()) + " "
    right = re.search(r" (RIGHT|RT|RE|OD) ", t)
    left = re.search(r" (LEFT|LT|LE|OS) ", t)
    if right and left or re.search(r" (BOTH|BE|OU) ", t):
        return "BOTH"
    return "RIGHT" if right else "LEFT" if left else ""


def _date(v, idx) -> datetime:
    v = _clean(v)
    try:
        # ISO text (what Excel date cells become) must not be read day-first
        iso = len(v) >= 10 and v[4] == "-"
        return pd.to_datetime(v, dayfirst=not iso).to_pydatetime()
    except Exception:
        raise ValueError(f"Excel row {idx + 2}: can't read date '{v}' (use DD/MM/YYYY HH:MM)")


class ExcelSource:
    def __init__(self, path: str):
        self.path = Path(path)

    def _read(self):
        # dtype=str keeps URNs / Aadhaar from losing digits
        df = pd.read_excel(self.path, dtype=str)
        df.columns = [str(c).strip().lower() for c in df.columns]
        return df

    def all_cases(self) -> list[Case]:
        """Every row, finished ones too, to compare each patient with."""
        out = []
        for idx, r in self._read().iterrows():
            if not _digits(r.get("urn")):
                continue
            try:
                day = _date(r.get("admission_dt"), idx).strftime("%Y-%m-%d")
            except ValueError:
                day = ""
            out.append(Case(_digits(r.get("urn")), " ".join(_clean(r.get("patient_name")).upper().split()),
                            _digits(r.get("aadhaar")), day, _clean(r.get("docs_folder")),
                            _clean(r.get("status")).upper() in ("SUBMITTED", "DONE"), f"Excel row {idx + 2}"))
        return out

    def get_patients(self, defaults: dict) -> list[Patient]:
        df = self._read()
        missing = [c for c in REQUIRED if c not in df.columns]
        if missing:
            raise ValueError(f"{self.path} is missing columns: {', '.join(missing)}")

        if "status" in df.columns:  # skip rows already done
            df = df[~df["status"].fillna("").str.strip().str.upper().isin(["DONE", "SUBMITTED", "SKIP"])]

        out = []
        for idx, r in df.iterrows():
            if not _clean(r.get("urn")):
                continue
            p = Patient(
                urn=_digits(r["urn"]),
                patient_name=" ".join(_clean(r["patient_name"]).upper().split()),
                mobile=phone10(r["mobile"]),
                district=_clean(r["district"]),
                aadhaar=_digits(r["aadhaar"]),
                admission_dt=_date(r["admission_dt"], idx),
                discharge_dt=_date(r["discharge_dt"], idx),
                **{k: _clean(r.get(k)) for k in [
                    "line_of_treatment", "treatment", "diagnosis", "treatment_details",
                    "doctor_name", "doctor_reg_no", "room_type", "package_code",
                    "docs_folder", "remarks", "payer"]},
                doctor_mobile=phone10(r.get("doctor_mobile")),
                again=_clean(r.get("status")).upper() == "AGAIN",
                row_ref=f"Excel row {idx + 2}",
                excel_row=idx + 2,
            )
            # same wording in both boxes unless the sheet says otherwise
            p.treatment_details = p.treatment_details or p.diagnosis
            out.append(p.apply_defaults(defaults))
        return out


class YeshasviniReportSource:
    """Yeshasvini's own claim report (Excel, one row per case, 98 columns).

    Column meanings, worked out from the Mysore report:
      Card Number (16 digits)  -> what IHX's "URN No." search box takes (the video typed 16 digits)
      URN (10 digits)          -> what IHX prints on the member card; kept to check the right card was picked
      Patient Contact No, Memeber District, Age, Gender, Package Code, Date Of Admission/Discharge

    Never filled from config defaults here: diagnosis, treatment details and package. A wrong
    default (say, LEFT eye for a right-eye case) would go onto a real claim, so a row the
    report can't fully describe stops instead.
    """

    NO_DEFAULTS = {"diagnosis", "treatment_details", "package_code"}
    # what each package is for, so the diagnosis text can be built with the right eye
    PACKAGE_DIAGNOSIS = {"2A.S3.00029": "CATARACT", "2B.S3.00031": "CATARACT", "2B.S3.00037": "RETINOPATHY"}

    def __init__(self, path: str, times: dict):
        self.path = Path(path)
        self.times = times or {}
        self.skipped = []          # (patient name, URN, reason) for rows that already have a claim

    def _sheet(self):
        from openpyxl import load_workbook
        return load_workbook(self.path, data_only=True).active

    # Any of these being filled means Yeshasvini already has a claim for the row.
    TEXT_COLS = {"paid status", "status", "current status", "latest status"}   # "Status" appears 3 times
    MARK_COLS = {"preauth initiated", "claim submitted date", "pre auth approved datetime",
                 "claim approved datetime", "utr number"}
    REFUSED_COLS = {"preauth cancelled datetime", "preauth denied datetime", "claim rejected datetime"}

    @classmethod
    def existing_claim(cls, ws, r: int) -> str:
        """Why this row must not be filed, or "" when nothing has been filed for it yet.
        Wording the bot doesn't know also stops the row: a second claim is worse than a wait."""
        texts, marked, refused, found = [], False, False, False
        for i, c in enumerate(ws[1], start=1):
            h = str(c.value or "").strip().lower()
            if h not in cls.TEXT_COLS | cls.MARK_COLS | cls.REFUSED_COLS:
                continue
            found = True
            v = _clean(ws.cell(r, i).value)
            if v.lower() in ("", "-", "--", "na", "n/a", "nil", "none", "null", "nan"):
                continue
            if h in cls.TEXT_COLS:
                texts.append(v)
            refused |= h in cls.REFUSED_COLS
            marked |= h in cls.MARK_COLS
        if not found:
            raise ValueError("the report has no status columns, so the bot can't tell which claims already exist")
        t = " | ".join(texts).lower()
        if refused or re.search(r"reject|denied|cancel", t):
            return "rejected or cancelled"
        if re.search(r"\bpaid\b", t) and not re.search(r"\b(not|un)[ -]?paid\b", t):
            return "already paid"
        if re.search(r"\bapproved\b", t) and not re.search(r"\bnot approved\b", t):
            return "already approved"
        if texts or marked:
            return "already on Yeshasvini" + (f" ({texts[0]})" if texts else "")
        return ""

    def all_cases(self) -> list[Case]:
        ws = self._sheet()
        col = {}
        for i, c in enumerate(ws[1], start=1):
            col.setdefault(str(c.value or "").strip().lower(), i)
        out = []
        for r in range(2, ws.max_row + 1):
            card = _digits(ws.cell(r, col["card number"]).value)
            if not card:
                continue
            doa = ws.cell(r, col["date of admission"]).value
            out.append(Case(card, " ".join(_clean(ws.cell(r, col["patient name"]).value).upper().split()), "",
                            doa.strftime("%Y-%m-%d") if isinstance(doa, datetime) else "", "",
                            bool(self.existing_claim(ws, r)), f"report row {r}"))
        return out

    def get_patients(self, defaults: dict) -> list[Patient]:
        ws = self._sheet()
        self.skipped = []
        col = {}
        for i, c in enumerate(ws[1], start=1):          # first column wins for repeated headers
            col.setdefault(str(c.value or "").strip().lower(), i)

        def get(row, name):
            i = col.get(name.lower())
            return ws.cell(row, i).value if i else None

        def at(day, hhmm):
            h, m = (int(x) for x in str(hhmm).split(":"))
            return datetime(day.year, day.month, day.day, h, m)

        out = []
        for r in range(2, ws.max_row + 1):
            card = _digits(get(r, "Card Number"))
            if not card:
                continue
            why = self.existing_claim(ws, r)
            if why:
                self.skipped.append((" ".join(_clean(get(r, "Patient Name")).upper().split()), card, why))
                continue
            notes = []
            doa, dod = get(r, "Date Of Admission"), get(r, "Date Of Discharge")
            if not isinstance(doa, datetime) or not isinstance(dod, datetime):
                raise ValueError(f"row {r}: admission/discharge dates missing")
            if isinstance(get(r, "Actual DOA"), datetime) and get(r, "Actual DOA").date() != doa.date():
                notes.append(f"report has two admission dates ({doa:%d-%b} pre-auth, {get(r, 'Actual DOA'):%d-%b} actual); using {doa:%d-%b}")
            t_in, t_out = self.times.get("admission", "09:00"), self.times.get("discharge", "18:00")
            if doa.hour == doa.minute == 0:
                notes.append(f"report has no times; using {t_in} -> {t_out} from config.yaml")
                doa, dod = at(doa, t_in), at(dod, t_out)
            pkg = _clean(get(r, "Package Code")).upper()
            side = eye_side(get(r, "Approval Remarks")) or eye_side(get(r, "Procedure Name"))
            what = self.PACKAGE_DIAGNOSIS.get(pkg, "")
            diagnosis = f"{what} IN {side} EYE" if what and side in ("LEFT", "RIGHT") else ""
            if not side:
                notes.append("eye side (left/right) not in the report")
            elif side == "BOTH":
                notes.append("report mentions both eyes")
            if pkg and not what:
                notes.append(f"package {pkg} has no diagnosis wording set up yet")
            age = _clean(get(r, "Age"))
            if age and (not age.lstrip("-").isdigit() or int(age) <= 0):
                notes.append(f"age in the report is '{age}'")
            p = Patient(
                urn=card,
                member_urn=_digits(get(r, "URN")),
                patient_name=" ".join(_clean(get(r, "Patient Name")).upper().split()),
                mobile=phone10(get(r, "Patient Contact No")),
                district=_clean(get(r, "Memeber District")) or _clean(get(r, "Member District")),
                aadhaar="",
                admission_dt=doa, discharge_dt=dod,
                diagnosis=diagnosis, treatment_details=diagnosis, package_code=pkg,
                age=age, gender=_clean(get(r, "Gender")),
                source_notes=notes,
                row_ref=f"report row {r}",
            )
            p.apply_defaults({k: v for k, v in defaults.items() if k not in self.NO_DEFAULTS})
            out.append(p)
        return out


class HISSource:
    """Placeholder: pull admitted Yeshasvini patients from the hospital HIS.

    To be written once the HIS screens are known (a screen recording of looking
    up one patient is enough). It must return the same list[Patient].
    """

    def get_patients(self, defaults: dict) -> list[Patient]:
        raise NotImplementedError(
            "The HIS connector isn't built yet. Set data_source: excel in config.yaml for now.")


def validate(p: Patient) -> list[str]:
    """Problems that would put wrong data into the portal. Empty list = OK."""
    bad = []
    if not (8 <= len(p.urn) <= 20):
        bad.append(f"URN '{p.urn}' looks wrong ({len(p.urn)} digits)")
    if not p.patient_name:
        bad.append("patient name missing")
    if len(p.mobile) != 10 or p.mobile[0] not in "6789":
        bad.append(f"mobile '{p.mobile}' is not a 10-digit Indian mobile")
    from aadhaar_check import clean_aadhaar, masked
    if not p.aadhaar:
        bad.append("Aadhaar missing (fill it in, or turn on aadhaar_check to read it from the card)")
    else:
        ok, why = clean_aadhaar(p.aadhaar)
        if not ok:
            bad.append(f"Aadhaar {masked(p.aadhaar)} is not a valid Aadhaar number: {why}")
    if not p.district:
        bad.append("district missing")
    if p.discharge_dt <= p.admission_dt:
        bad.append("discharge is not after admission")
    if p.doctor_mobile and (len(p.doctor_mobile) != 10 or p.doctor_mobile[0] not in "6789"):
        bad.append(f"doctor mobile '{p.doctor_mobile}' is not a 10-digit Indian mobile")
    for f in ("diagnosis", "treatment_details", "package_code", "doctor_name"):
        if not getattr(p, f):
            bad.append(f"{f.replace('_', ' ')} is blank in the sheet")
    for f in ("diagnosis", "treatment_details"):
        if 0 < len(getattr(p, f)) < 3:
            bad.append(f"{f} needs at least 3 letters")
    side = eye_side(p.diagnosis)
    if p.diagnosis and not side:
        bad.append(f"diagnosis '{p.diagnosis}' doesn't say LEFT or RIGHT eye")
    elif side and eye_side(p.treatment_details) not in ("", side):
        bad.append(f"diagnosis says {side} eye but treatment details says {eye_side(p.treatment_details)}")
    if abs((p.admission_dt - datetime.now()).days) > 365:
        bad.append(f"admission date {p.admission_dt:%d %b %Y} is more than a year from today")
    if p.doctor_name.upper().replace("DR.", "").strip() == "SAMPLE DOCTOR":
        bad.append("the doctor is still the made-up SAMPLE DOCTOR")
    return bad


def date_warnings(p: Patient) -> list[str]:
    """Unusual but possible: shown to the person, never a stop."""
    out = []
    if abs((p.admission_dt - datetime.now()).days) > 30:
        out.append(f"CHECK: admission {p.admission_dt:%d %b %Y} is more than 30 days from today")
    if (p.discharge_dt - p.admission_dt).days > 7:
        out.append(f"CHECK: the stay is {(p.discharge_dt - p.admission_dt).days} days long")
    return out


def _source(cfg: dict):
    kind = cfg["data_source"]
    if kind == "yeshasvini_report":
        y = cfg.get("yeshasvini_report", {}) or {}
        return YeshasviniReportSource(y.get("path", "yeshasvini_report.xlsx"), y.get("times", {}))
    return ExcelSource(cfg["excel_path"]) if kind == "excel" else HISSource()


def get_patients(cfg: dict, skipped: list | None = None) -> list[Patient]:
    """Patients still to be filed. `skipped` collects (name, URN, reason) for report rows
    that already have a claim."""
    src = _source(cfg)
    out = src.get_patients(cfg.get("defaults", {}))
    if cfg["data_source"] == "yeshasvini_report":
        # the report is Yeshasvini's own file and has no status cell for the bot to fill,
        # so what the bot submitted comes from submitted_claims.json
        ledger = load_ledger()
        for p in out[:]:
            hit = ledger_match(p, ledger)
            if hit and hit["state"] == "SUBMITTED":
                src.skipped.append((p.patient_name, p.urn, "already submitted with this bot"))
                out.remove(p)
        if skipped is not None:
            skipped += src.skipped
    return out


def get_all_cases(cfg: dict) -> list[Case]:
    """Every row in the source, finished or not."""
    return _source(cfg).all_cases()
