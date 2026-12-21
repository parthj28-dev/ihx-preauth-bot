"""CGHS preflight: read the hospital system's raw CGHS export and decide, bill by
bill, what a filing bot may file.

    python cghs_preflight.py <export.csv | export.xlsx> [report.xlsx]

The export has one row per service line (see the "CGHS raw export" format:
BranchCode, BillNo, PolicyNo, AuthorizationNo, ServiceDisplayCode, ...). Rows are
grouped into bills, every bill is checked, and a report is written with each bill
marked READY, BLOCKED (with the reasons) or SKIP (nothing to claim).

In the spirit of the ECHS preflight: each check refuses something that would put
a wrong claim on the portal, and nothing is guessed. A bill is only READY when
every blocking check passes; warnings are listed for a person to read.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import pandas as pd

# CGHS codes already confirmed on real eye-hospital bills (from the ECHS bot's
# KNOWN_T2_CODES, plus the cataract and consultation codes in this export).
# A code outside the list is a warning, never a block: valid codes outside it exist.
KNOWN_CODES = {
    "CI001", "CN001", "CN003", "CN033", "LB001", "LB012", "LB069", "LB091", "LB122", "LB123",
    "LB124", "LB125", "LB126", "LB127", "LB141", "LB142", "LB154", "LB155", "LB161", "MG002",
    "NI003", "NU003", "NU004", "OI006", "OI009", "OI010", "OI011", "OI012", "OI013", "OI014", "OI015",
    "RI001", "RI037", "RI040", "RI042", "RI065", "RI126", "RI129", "RI134", "RI136", "OP100",
}

AMOUNT_TOLERANCE = 1.0          # the portal rounds to the rupee
BILL_HEADS = {"HO": "OPD", "HI": "IPD", "L": "Lab"}


# ---------------------------------------------------------------- reading
def read_export(path: str | Path) -> pd.DataFrame:
    """CSV (any common Windows/UTF-8 encoding) or Excel; every cell as text."""
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm", ".xls"):
        df = pd.read_excel(path, dtype=str)
    else:
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                df = pd.read_csv(path, dtype=str, encoding=enc)
                break
            except UnicodeDecodeError:
                continue
    df.columns = [c.strip() for c in df.columns]
    df = df.rename(columns={"CardHolderNamme": "CardHolderName"})  # typo in the export's header
    return df.apply(lambda s: s.str.strip() if s.dtype == object else s)


def money(v) -> float:
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def excel_damaged(v: Optional[str]) -> bool:
    """True for a long ID that Excel turned into 2.02612E+15 - the digits are gone."""
    return bool(v) and bool(re.search(r"\d[.,]?\d*E\+\d+", str(v), re.I))


def clean_name(v: Optional[str]) -> str:
    """'MRS. ANITA  KUMARI SHARMA W/O ' -> 'ANITA KUMARI SHARMA'."""
    s = " ".join(str(v or "").upper().replace(".", ". ").split())
    s = re.sub(r"\b[SDWC]\s*/\s*O\b.*$", "", s)             # S/O, D/O, W/O, C/O (and anything after)
    s = re.sub(r"^(MR|MRS|MS|MISS|MASTER|DR|SMT|SHRI|BABY|B/O)\.?\s+", "", s)
    return " ".join(s.replace(".", " ").split())


def blank(v) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() in ("", "nan", "NaN", "None")


# ---------------------------------------------------------------- one bill
@dataclass
class Bill:
    bill_no: str
    branch: str
    bill_date: str
    bill_type: str
    patient_name: str
    card_holder: str
    mrd_no: str
    ipd_no: str
    card_no: str
    auth_no: str
    scheme: str
    net_amount: float
    sanction_amount: Optional[float]
    services: list[dict] = field(default_factory=list)
    status: str = "READY"
    blocks: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def build_bills(df: pd.DataFrame) -> list[Bill]:
    bills = []
    for bill_no, g in df.groupby("BillNo", sort=False):
        f = g.iloc[0]
        sanction = None if blank(f.get("SanctionAmount")) else money(f.get("SanctionAmount"))
        b = Bill(
            bill_no=bill_no, branch=f.get("BranchCode", ""), bill_date=f.get("BillDate", ""),
            bill_type=BILL_HEADS.get(f.get("BillHead", ""), f.get("BillHead", "")),
            patient_name=clean_name(f.get("PatientName")), card_holder=clean_name(f.get("CardHolderName")),
            mrd_no=f.get("MRDNO", "") or "", ipd_no="" if blank(f.get("IPDNO")) else f.get("IPDNO"),
            card_no="" if blank(f.get("PolicyNo")) else f.get("PolicyNo"),
            auth_no="" if blank(f.get("AuthorizationNo")) else f.get("AuthorizationNo"),
            scheme="" if blank(f.get("InsuranceCoName")) else f.get("InsuranceCoName"),
            net_amount=money(f.get("NetBillAmt")), sanction_amount=sanction,
        )
        for _, r in g.iterrows():
            b.services.append(dict(
                code="" if blank(r.get("ServiceDisplayCode")) else r.get("ServiceDisplayCode"),
                name=r.get("ServiceDisplayName") if not blank(r.get("ServiceDisplayName")) else r.get("ServiceName"),
                amount=money(r.get("ServiceNetamount")),
            ))
        bills.append(b)
    return bills


def check(b: Bill, seen_visits: dict) -> Bill:
    # nothing to claim: free follow-ups, post-op visits
    if b.net_amount == 0:
        b.status = "SKIP"
        b.warnings.append("bill is Rs 0 (free / post-operative visit) - nothing to claim")
        return b

    # identity
    if not b.patient_name:
        b.blocks.append("patient name missing")
    if not b.card_no:
        b.blocks.append("CGHS card / beneficiary no. (PolicyNo) missing")
    elif excel_damaged(b.card_no):
        b.blocks.append(f"card no. '{b.card_no}' was damaged by Excel (shown as E+) - re-export it as text")

    # authorisation
    auth = b.auth_no
    if excel_damaged(auth):
        b.blocks.append(f"authorisation no. '{auth}' was damaged by Excel (shown as E+) - re-export it as text")
    elif not auth or not re.search(r"\d", auth):
        if b.bill_type == "IPD":
            b.blocks.append("IPD bill without an authorisation no.")
        else:
            b.warnings.append(f"no authorisation no. ({auth or 'blank'}) - fine only if this OPD claim doesn't need one")

    # money: the line items must add up to the bill, like the ECHS reconciliation gate
    lines_total = sum(s["amount"] for s in b.services)
    if abs(lines_total - b.net_amount) >= AMOUNT_TOLERANCE:
        b.blocks.append(f"line items add up to Rs {lines_total:,.0f} but the bill says Rs {b.net_amount:,.0f}")

    paid_uncoded = [s for s in b.services if not s["code"] and s["amount"] > 0]
    if paid_uncoded:
        names = ", ".join(f"{s['name']} (Rs {s['amount']:,.0f})" for s in paid_uncoded)
        b.warnings.append(f"lines without a CGHS code: {names}")
    unknown = sorted({s["code"] for s in b.services if s["code"] and s["code"] not in KNOWN_CODES})
    if unknown:
        b.warnings.append(f"CGHS code(s) not seen before, check the rate: {', '.join(unknown)}")
    if b.sanction_amount is not None and abs(b.sanction_amount - b.net_amount) >= AMOUNT_TOLERANCE:
        b.warnings.append(f"CGHS sanction Rs {b.sanction_amount:,.0f} vs billed Rs {b.net_amount:,.0f} - claim follows the sanctioned amount")
    if b.sanction_amount is None and b.bill_type == "IPD":
        b.warnings.append("IPD bill with no sanctioned amount")

    # the same patient billed twice on one day
    key = (b.mrd_no, b.bill_date)
    if key in seen_visits:
        b.warnings.append(f"same patient (MRD {b.mrd_no}) already has bill {seen_visits[key]} on {b.bill_date}")
    else:
        seen_visits[key] = b.bill_no

    b.status = "BLOCKED" if b.blocks else "READY"
    return b


def run(path: str | Path) -> list[Bill]:
    seen: dict = {}
    return [check(b, seen) for b in build_bills(read_export(path))]


# ---------------------------------------------------------------- report
def write_report(bills: list[Bill], out: str | Path) -> dict:
    rows = [dict(Status=b.status, Branch=b.branch, BillNo=b.bill_no, BillDate=b.bill_date, Type=b.bill_type,
                 Patient=b.patient_name, CardNo=b.card_no, AuthNo=b.auth_no, Scheme=b.scheme,
                 NetAmount=b.net_amount, Sanction=b.sanction_amount,
                 Codes=", ".join(s["code"] for s in b.services if s["code"]),
                 Blocked_because="; ".join(b.blocks), Warnings="; ".join(b.warnings)) for b in bills]
    df = pd.DataFrame(rows)
    reasons = (df.loc[df.Status == "BLOCKED", "Blocked_because"].str.split("; ").explode()
               .str.replace(r"'.*?'", "'...'", regex=True).str.replace(r"Rs [\d,]+", "Rs ...", regex=True)
               .value_counts().rename_axis("Why blocked").reset_index(name="Bills"))
    summary = pd.DataFrame([
        ("Bills", len(df)), ("READY to file", int((df.Status == "READY").sum())),
        ("BLOCKED", int((df.Status == "BLOCKED").sum())), ("SKIP (Rs 0)", int((df.Status == "SKIP").sum())),
        ("Amount READY (Rs)", float(df.loc[df.Status == "READY", "NetAmount"].sum())),
        ("Amount BLOCKED (Rs)", float(df.loc[df.Status == "BLOCKED", "NetAmount"].sum())),
    ], columns=["", "Value"])
    by_branch = (df.pivot_table(index="Branch", columns="Status", values="BillNo", aggfunc="count", fill_value=0)
                 .reset_index())
    with pd.ExcelWriter(out, engine="openpyxl") as xw:
        summary.to_excel(xw, "Summary", index=False)
        reasons.to_excel(xw, "Summary", index=False, startrow=len(summary) + 2)
        df.to_excel(xw, "Bills", index=False)
        by_branch.to_excel(xw, "By branch", index=False)
        from openpyxl.styles import Font, PatternFill
        fills = {"READY": "E6F4EA", "BLOCKED": "FCE8E6", "SKIP": "F1F3F4"}
        ws = xw.sheets["Bills"]
        for c in ws[1]:
            c.font = Font(bold=True)
        widths = dict(Status=10, Branch=9, BillNo=20, BillDate=11, Type=6, Patient=28, CardNo=16, AuthNo=18,
                      Scheme=26, NetAmount=11, Sanction=10, Codes=24, Blocked_because=60, Warnings=80)
        for i, col in enumerate(df.columns, start=1):
            ws.column_dimensions[ws.cell(1, i).column_letter].width = widths.get(col, 12)
        for r in range(2, ws.max_row + 1):
            ws.cell(r, 1).fill = PatternFill("solid", fgColor=fills.get(ws.cell(r, 1).value, "FFFFFF"))
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for sheet in ("Summary", "By branch"):
            for col in xw.sheets[sheet].columns:
                xw.sheets[sheet].column_dimensions[col[0].column_letter].width = 34 if sheet == "Summary" else 12
    return dict(zip(summary[""], summary["Value"]))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else src.with_name(src.stem + "_preflight.xlsx")
    result = run(src)
    s = write_report(result, out)
    print(f"{int(s['Bills'])} bills: {int(s['READY to file'])} ready (Rs {s['Amount READY (Rs)']:,.0f}), "
          f"{int(s['BLOCKED'])} blocked (Rs {s['Amount BLOCKED (Rs)']:,.0f}), {int(s['SKIP (Rs 0)'])} skipped (Rs 0)")
    print(f"Report: {out}")
