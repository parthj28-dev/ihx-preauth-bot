"""Two things that must never happen: one patient's documents going onto another
patient's claim, and a claim being filed twice.

- Which documents folder belongs to which patient, when names are shared.
- submitted_claims.json: what was submitted, checked before every run. It is JSON and
  not a CSV because Excel cuts long URNs when it saves a CSV.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

LEDGER = Path(__file__).parent / "submitted_claims.json"


@dataclass
class Case:
    """The few details needed to compare one row with the others."""
    urn: str
    name: str
    aadhaar: str = ""
    day: str = ""            # admission date, YYYY-MM-DD ("" if unreadable)
    docs_folder: str = ""
    submitted: bool = False
    row_ref: str = ""


def norm(name) -> str:
    return " ".join(str(name or "").upper().split())


def same_person(a, b) -> bool:
    """Same URN and name. Family members can share both, so different Aadhaar numbers
    mean different people."""
    if a.urn != b.urn or norm(a.name) != norm(b.name):
        return False
    return not (a.aadhaar and b.aadhaar and a.aadhaar != b.aadhaar)


def case_of(p) -> Case:
    return Case(p.urn, p.patient_name, p.aadhaar, p.admission_dt.strftime("%Y-%m-%d"),
                p.docs_folder, False, p.row_ref)


# ---------- documents folder ----------
def find_folder(root: Path, name: str, urn: str, docs_folder: str = "") -> tuple[Path, bool]:
    """(folder, is it this patient's own?). Own = named in docs_folder, or the folder name has
    the URN after the patient's name: 'LAKSHMAMMA 1111222233334444' or its last 4 digits."""
    if docs_folder:
        folder = root / docs_folder      # a full path wins over root
        if not folder.exists() and root.exists():
            folder = next((d for d in root.iterdir() if d.is_dir() and norm(d.name) == norm(folder.name)), folder)
        return folder, True
    dirs = [d for d in root.iterdir() if d.is_dir()] if root.exists() else []
    mine = [d for tail in (urn, urn[-4:]) for d in dirs
            if tail and re.fullmatch(re.escape(norm(name)) + r"[ _-]+" + re.escape(tail), norm(d.name))]
    if mine:  # an empty one the bot created must not hide the one the person filled
        return next((d for d in mine if any(d.iterdir())), mine[0]), True
    return next((d for d in dirs if norm(d.name) == norm(name)), root / name), False


def _key(folder) -> str:
    return os.path.normcase(str(Path(folder).resolve())).casefold()


# ---------- what was submitted ----------
def load_ledger() -> list[dict]:
    if not LEDGER.exists():
        return []
    try:
        data = json.loads(LEDGER.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("not a list")
        return data
    except Exception as e:
        raise RuntimeError(f"{LEDGER.name} can't be read ({e}), so the bot can't tell what was already "
                           "submitted. Restore it from a backup, or delete it only after checking IHX")


def record(p, state: str | None) -> None:
    """state: SUBMITTED, UNKNOWN (handed to the person, no answer yet) or None (not submitted)."""
    c = case_of(p)
    rows = [r for r in load_ledger()
            if not (r["urn"] == c.urn and norm(r["name"]) == norm(c.name) and r["admission"] == c.day
                    and (r["state"] == "UNKNOWN" or state == "SUBMITTED"))]
    if state:
        rows.append({"urn": c.urn, "name": c.name, "admission": c.day, "state": state,
                     "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
                     "diagnosis": p.diagnosis, "package": p.package_code})
    tmp = LEDGER.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    os.replace(tmp, LEDGER)


def ledger_match(p, ledger: list[dict]) -> dict | None:
    c = case_of(p)
    return next((r for r in ledger if r["urn"] == c.urn and norm(r["name"]) == norm(c.name)
                 and r["admission"] == c.day), None)


# ---------- the check ----------
def check_case(p, cases: list[Case], ledger: list[dict], root: Path) -> tuple[list[str], list[str]]:
    """(problems, notes) for one patient against every other row and everything submitted before."""
    me = case_of(p)
    problems, notes = [], []
    others = [c for c in cases if c.row_ref != me.row_ref]

    # --- the wrong patient's documents ---
    folder, own = find_folder(root, p.patient_name, p.urn, p.docs_folder)
    strangers = [c for c in others if not same_person(me, c)]
    namesakes = [c.row_ref for c in strangers if norm(c.name) == norm(me.name)]
    namesakes += [f"submitted {r['time'][:10]}" for r in ledger
                  if norm(r["name"]) == norm(me.name) and r["urn"] != me.urn
                  and not any(c.urn == r["urn"] and norm(c.name) == norm(me.name) for c in strangers)]
    if namesakes and not own:
        want = f"{norm(p.patient_name)} {p.urn}"
        problems.append(f"another patient is also named {p.patient_name} ({', '.join(namesakes[:3])}), so the folder "
                        f"'{folder.name}' could be the wrong person's. Put this patient's documents in a folder "
                        f"named '{want}'")
        if not root.is_absolute() and p.urn:      # the bot's own documents folder: safe to create
            (root / want).mkdir(parents=True, exist_ok=True)
            problems[-1] += " (the folder has been created)"
    else:
        shared = [c.row_ref for c in strangers
                  if _key(find_folder(root, c.name, c.urn, c.docs_folder)[0]) == _key(folder)]
        if shared:
            problems.append(f"the documents folder '{folder.name}' is also used by a different patient "
                            f"({', '.join(shared[:3])}). Give each patient their own folder")
        elif any(same_person(me, c) for c in others):
            notes.append(f"CHECK: this patient is in the list more than once. Folder '{folder.name}' must hold "
                         "only the documents for this admission")

    # --- filed twice ---
    if not getattr(p, "again", False):
        cell = "its status cell in patients.xlsx" if p.excel_row else "the status cell of a new row for it in patients.xlsx"
        fix = f"To file it again on purpose, type AGAIN in {cell}"
        hit = ledger_match(p, ledger)
        if hit and hit["state"] == "UNKNOWN":
            problems.append(f"this claim was filled in on {hit['time']} but the bot was never told whether it was "
                            "submitted. Check on IHX first. " + ("If it was, type SUBMITTED in its status cell in "
                            "patients.xlsx. If not, type AGAIN" if p.excel_row else f"If it wasn't, type AGAIN in {cell}"))
        elif hit:
            problems.append(f"a claim for this admission was already submitted on {hit['time']}. {fix}")
        else:
            mine = [c for c in others if same_person(me, c) and c.day == me.day]
            done = next((c for c in mine if c.submitted), None)
            refs = [c.row_ref for c in cases]
            earlier = next((c for c in mine if me.row_ref in refs
                            and refs.index(c.row_ref) < refs.index(me.row_ref)), None)
            if done:
                problems.append(f"{done.row_ref} is the same patient and admission, and is marked submitted. {fix}")
            elif earlier:
                problems.append(f"same patient and admission date as {earlier.row_ref}. Delete one of the two rows")
    for r in ledger:
        if r["urn"] == me.urn and norm(r["name"]) == norm(me.name) and r["admission"] != me.day \
                and r["state"] == "SUBMITTED":
            notes.append(f"CHECK: this patient already has a claim submitted on {r['time'][:10]} "
                         f"({r.get('diagnosis') or r.get('package')}, admission {r['admission']})")
    return problems, notes
