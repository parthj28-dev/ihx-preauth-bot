"""Where patient records come from.

The bot only calls get_patients(config) and gets back a list of Patient objects.
Today that reads an Excel sheet. Once the HIS screens are known, HISSource gets
filled in and the bot itself does not change.
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import datetime
from pathlib import Path

import pandas as pd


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
    row_ref: str = field(default="", repr=False)  # e.g. "Excel row 4", for logs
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
    return "".join(ch for ch in _clean(v) if ch.isdigit())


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

    def get_patients(self, defaults: dict) -> list[Patient]:
        # dtype=str keeps URNs / Aadhaar from losing digits
        df = pd.read_excel(self.path, dtype=str)
        df.columns = [c.strip().lower() for c in df.columns]
        missing = [c for c in REQUIRED if c not in df.columns]
        if missing:
            raise ValueError(f"{self.path} is missing columns: {', '.join(missing)}")

        if "status" in df.columns:  # skip rows already done
            df = df[~df["status"].fillna("").str.upper().isin(["DONE", "SUBMITTED", "SKIP"])]

        out = []
        for idx, r in df.iterrows():
            if not _clean(r.get("urn")):
                continue
            p = Patient(
                urn=_digits(r["urn"]),
                patient_name=" ".join(_clean(r["patient_name"]).upper().split()),
                mobile=_digits(r["mobile"])[-10:],
                district=_clean(r["district"]),
                aadhaar=_digits(r["aadhaar"]),
                admission_dt=_date(r["admission_dt"], idx),
                discharge_dt=_date(r["discharge_dt"], idx),
                **{k: _clean(r.get(k)) for k in [
                    "line_of_treatment", "treatment", "diagnosis", "treatment_details",
                    "doctor_name", "doctor_reg_no", "room_type", "package_code",
                    "docs_folder", "remarks", "payer"]},
                doctor_mobile=_digits(r.get("doctor_mobile"))[-10:],
                row_ref=f"Excel row {idx + 2}",
                excel_row=idx + 2,
            )
            out.append(p.apply_defaults(defaults))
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
    if len(p.aadhaar) != 12:
        bad.append(f"Aadhaar '{p.aadhaar}' is not 12 digits")
    if not p.district:
        bad.append("district missing")
    if p.discharge_dt <= p.admission_dt:
        bad.append("discharge is not after admission")
    if p.doctor_mobile and (len(p.doctor_mobile) != 10 or p.doctor_mobile[0] not in "6789"):
        bad.append(f"doctor mobile '{p.doctor_mobile}' is not a 10-digit Indian mobile")
    for f in ("diagnosis", "treatment_details", "package_code", "doctor_name"):
        if not getattr(p, f):
            bad.append(f"{f} missing (and no default in config.yaml)")
    for f in ("diagnosis", "treatment_details"):
        if 0 < len(getattr(p, f)) < 3:
            bad.append(f"{f} needs at least 3 letters")
    return bad


def get_patients(cfg: dict) -> list[Patient]:
    src = ExcelSource(cfg["excel_path"]) if cfg["data_source"] == "excel" else HISSource()
    return src.get_patients(cfg.get("defaults", {}))
