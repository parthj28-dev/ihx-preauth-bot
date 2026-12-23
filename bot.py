"""IHX Pre-Auth Bot - fills a Yeshasvini new-admission pre-auth on the IHX portal
for each patient, uploads their documents, and stops before Submit so a person
can check it and click Submit themselves.

Run:  python bot.py            (all pending patients)
      python bot.py --step     (pause after every section, good for first runs)
      python bot.py --only <URN>   (one patient)
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml
from playwright.sync_api import Locator, Page, TimeoutError as PWTimeout, sync_playwright

from data_source import Patient, date_warnings, get_all_cases, get_patients, validate
import aadhaar_check
import case_checks

HERE = Path(__file__).parent
VERSION = "23 Dec, v14"


class SkipPatient(Exception):
    pass


class QuitRun(Exception):
    pass


GUI = os.environ.get("IHX_GUI") == "1"


def ask(prompt: str, kind: str = "manual") -> str:
    """Ask the operator. In the launcher, the question shows up as buttons."""
    if GUI:
        print(f"##ASK##|{kind}|{' '.join(prompt.split())}", flush=True)
        return (sys.stdin.readline() or "q").strip().lower()
    print()
    return input(prompt).strip().lower()


def load_doctors(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = yaml.safe_load(open(path, encoding="utf-8")) or {}
    return data.get("doctors") or []


def doctor_key(name: str) -> str:
    return " ".join(re.sub(r"^\s*dr\.?\s*", "", str(name or ""), flags=re.I).upper().split())


class IHX:
    def __init__(self, page: Page, cfg: dict):
        self.page = page
        self.cfg = cfg
        self.t = int(cfg.get("timeout_s", 20)) * 1000
        page.set_default_timeout(self.t)
        self.step_mode = cfg.get("step_mode", False)
        self.docs_popup_open = False
        self.quit_after = False

    # ---------- generic helpers ----------
    def by_placeholder(self, text: str) -> Locator:
        return self.page.get_by_placeholder(text, exact=False).first

    def by_label(self, label: str, tag: str = "input") -> Locator:
        # the input that follows a field label such as "*District" or "Aadhar Number"
        xp = (f"xpath=(//*[normalize-space(translate(string(.),'*',''))='{label}']"
              f"/following::{tag}[1])[1]")
        return self.page.locator(xp)

    def field(self, placeholder: str | None = None, label: str | None = None) -> Locator:
        if placeholder:
            loc = self.by_placeholder(placeholder)
            try:
                loc.wait_for(state="visible", timeout=3000)
                return loc
            except PWTimeout:
                # dropdowns often show the placeholder as plain text instead
                txt = self.page.get_by_text(placeholder, exact=True).first
                if txt.count() and txt.is_visible():
                    return txt
        if label:
            loc = self.by_label(label)
            loc.wait_for(state="visible", timeout=self.t)
            return loc
        raise PWTimeout(f"Couldn't find field {placeholder or label!r}")

    def type_into(self, loc: Locator, value: str):
        loc.click()
        loc.press("Control+a")
        loc.press("Backspace")
        loc.press_sequentially(str(value), delay=40)

    def option(self, match) -> Locator:
        """Visible dropdown option. `match` is a regex or plain text (exact, any case)."""
        if isinstance(match, str):
            match = re.compile(r"^\s*" + re.escape(match.strip()) + r"\s*$", re.I)
        opts = self.page.locator(
            ".ant-select-item-option:visible, [role=option]:visible, "
            ".ant-select-dropdown li:visible, ul[role=listbox] li:visible")
        return opts.filter(has_text=match).first

    def choose(self, loc: Locator, value: str, match=None):
        """Click a searchable dropdown, type, and click the option that matches exactly."""
        loc.click()
        self.page.keyboard.press("Control+a")
        self.page.keyboard.type(value, delay=40)
        opt = self.option(match or value)
        opt.wait_for(state="visible", timeout=self.t)
        opt.click()

    def pick_typed(self, loc: Locator, value: str, match=None):
        """Type into an autocomplete box and click the matching suggestion."""
        loc.click()
        loc.press_sequentially(value, delay=40)
        opt = self.option(match or value)
        opt.wait_for(state="visible", timeout=self.t)
        opt.click()

    def safe_click(self, loc: Locator):
        """Click, and if something covers the target (open dropdown, popup), clear it and retry."""
        loc.wait_for(state="visible", timeout=self.t)
        try:
            loc.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        for attempt in range(2):
            try:
                loc.click(timeout=5000)
                return
            except PWTimeout:
                self.page.keyboard.press("Escape")
                time.sleep(0.5)
        loc.click(force=True, timeout=5000)  # click where it is, whatever lies on top
        try:
            loc.focus()
        except Exception:
            pass

    def form_errors(self) -> str:
        msgs = self.page.locator(".ant-form-item-explain-error").locator("visible=true").all_inner_texts()
        return "; ".join(m.strip() for m in msgs if m.strip())

    # IHX buttons the bot must never press: the final submit and Save to draft
    NEVER = ":not([data-testid='submit-new-admission']):not([data-testid='save-to-draft'])"

    # Second lock, inside the page itself: while the bot is working, any click on a Submit
    # or Save to draft button is thrown away, whichever part of the bot made it. It is off
    # whenever it's the person's turn, and expires by itself if the bot is closed.
    LOCK_JS = """(on) => {
        window.__ihxBotLock = on ? Date.now() + 300000 : 0;
        if (window.__ihxBotGuard) return;
        window.__ihxBotGuard = true;
        const forbidden = b => ['submit-new-admission', 'save-to-draft'].includes(b.dataset.testid)
            || /^\\s*(submit|save to draft)\\s*$/i.test(b.textContent);
        for (const type of ['pointerdown', 'mousedown', 'click']) window.addEventListener(type, e => {
            const b = e.target.closest && e.target.closest('button, [role=button]');
            if (b && Date.now() < window.__ihxBotLock && forbidden(b)) {
                e.preventDefault(); e.stopImmediatePropagation(); window.__ihxBotBlocked = (window.__ihxBotBlocked || 0) + 1;
            }
        }, true);
    }"""

    def lock_submit(self, on: bool):
        try:
            self.page.evaluate(self.LOCK_JS, on)
        except Exception:
            pass  # page is loading; step() sets the lock again

    def click_button(self, name: str):
        """Click a button by its visible text, never IHX's submit or save-to-draft."""
        if re.fullmatch(r"\s*(submit|save to draft)\s*", name, re.I):
            raise RuntimeError("refusing to press a Submit or Save to draft button")
        if name.lower() == "next":
            # the form's own Next at the bottom; the header "Next" is IHX's final submit
            btn = self.page.locator("[data-testid='stepper-next']").locator("visible=true")
            if not btn.count():
                btn = self.page.locator("button" + self.NEVER).filter(
                    has_text=re.compile(r"^\s*Next\s*$", re.I)).locator("visible=true")
            btn = btn.last
        else:
            pat = re.compile(r"^\s*" + re.escape(name) + r"\s*$", re.I)
            btn = self.page.locator("button" + self.NEVER).filter(has_text=pat).locator("visible=true").first
        btn.wait_for(state="visible", timeout=self.t)
        if btn.get_attribute("data-testid") in ("submit-new-admission", "save-to-draft"):
            raise RuntimeError("refusing to press IHX's submit/save button")
        btn.scroll_into_view_if_needed()
        if btn.is_disabled() or "disabled" in (btn.get_attribute("class") or ""):
            raise RuntimeError(f"'{name}' is greyed out. IHX says: {self.form_errors() or 'no message shown'}")
        try:
            self.safe_click(btn)
        except PWTimeout:
            btn.dispatch_event("click")  # last resort: click the button directly

    def step(self, name: str, fn, p: Patient):
        print(f"   - {name} ...", end=" ", flush=True)
        self.lock_submit(True)
        try:
            try:
                fn(p)
            finally:
                self.lock_submit(False)  # from here on it's the person's turn
            print("ok")
        except (SkipPatient, QuitRun):
            raise
        except Exception as e:
            print("NEEDS YOU")
            print(f"     Couldn't do '{name}' automatically: {str(e).splitlines()[0][:160]}")
            if fn == self.upload_documents:
                print("     WARNING: the Submit button in the documents pop-up files the claim. Upload the files and\n"
                      "     type the remark, but don't click Submit yet.")
            a = ask("     Do this step by hand in the browser, then press Enter "
                    "(s = skip this patient, q = quit): ")
            if a == "s":
                raise SkipPatient(name)
            if a == "q":
                raise QuitRun()
        if self.step_mode:
            a = ask(f"     [step mode] '{name}' done. Enter = continue, s = skip patient, q = quit: ", "step")
            if a == "s":
                raise SkipPatient(name)
            if a == "q":
                raise QuitRun()

    # ---------- Ant Design helpers (IHX is built with Ant Design) ----------
    def ctl(self, label: str, exact: bool = True) -> Locator:
        """The real input behind a form label. Ant Design links <label for=ID> to <input id=ID>."""
        end = r"\s*$" if exact else ""
        pat = re.compile(r"^\s*\*?\s*" + re.escape(label) + end, re.I)
        lab = self.page.locator("label").filter(has_text=pat).locator("visible=true").first
        lab.wait_for(timeout=self.t)
        fid = lab.get_attribute("for")
        if fid:
            loc = self.page.locator(f"[id='{fid}']")
            if loc.count():
                return loc.first
        item = lab.locator("xpath=ancestor::div[contains(@class,'ant-form-item')][1]")
        return item.locator("input, textarea").first

    def box(self, inp: Locator) -> Locator:
        """For a dropdown, the clickable select box around its hidden search input."""
        sel = inp.locator("xpath=ancestor::div[contains(concat(' ', normalize-space(@class), ' '), ' ant-select ')][1]")
        return sel.locator(".ant-select-selector").first if sel.count() else inp

    def text_field(self, label: str, value: str, exact: bool = True):
        inp = self.ctl(label, exact)
        self.safe_click(inp)
        inp.press("Control+a")
        inp.press("Backspace")
        inp.press_sequentially(str(value), delay=40)

    def dropdown(self, label: str, value: str, match=None, exact: bool = True):
        inp = self.ctl(label, exact)
        self.safe_click(self.box(inp))
        self.page.keyboard.press("Control+a")
        self.page.keyboard.type(value, delay=60)
        opt = self.option(match or value)
        opt.wait_for(state="visible", timeout=self.t)
        opt.click()
        time.sleep(0.3)

    # ---------- the flow from the recording ----------
    def wait_for_login(self):
        btn = self.page.get_by_role("button", name="New Admission")
        # Someone may be typing the password or OTP right now: don't reload an IHX
        # login page under them. Only go to the portal if we're somewhere else.
        on_login_page = "ihx.in" in self.page.url and "/claims" not in self.page.url
        if not on_login_page:
            self.page.goto(self.cfg["portal_url"])
        try:
            btn.wait_for(state="visible", timeout=8000)
        except PWTimeout:
            print("\nPlease log in to IHX in the bot's Chrome window. "
                  "The bot carries on by itself once you're in (it waits 10 minutes).", flush=True)
            deadline = time.time() + 600
            while time.time() < deadline and not btn.is_visible():
                time.sleep(1)
            if not btn.is_visible():
                sys.exit("Not logged in yet. Log in in the Chrome window, then start the bot again.")
        print("Logged in.")

    def open_new_admission(self, p: Patient):
        self.page.goto(self.cfg["portal_url"])
        self.lock_submit(True)  # the reload cleared it
        self.page.get_by_role("button", name="New Admission").click()
        # IHX (Ant Design): the payer box is input#payer; its "placeholder" is a span
        self.page.locator("#payer").wait_for(state="visible", timeout=self.t)

    def select_payer(self, p: Patient):
        self.choose(self.page.locator("#payer"), p.payer)

    def search_member(self, p: Patient):
        urn = self.field("Enter URN No.", "URN")
        self.type_into(urn, p.urn)
        self.click_button("Search")
        # result cards: click the card whose name matches EXACTLY (any case, any spacing).
        # Never guess: family members share a URN and names overlap
        # (e.g. RAMAIAH vs RAMAIAH K).
        self.page.get_by_text("Patient Name").first.wait_for(timeout=self.t)
        time.sleep(1)
        words = [re.escape(w) for w in p.patient_name.split()]
        pat = re.compile(r"^\s*" + r"\s*".join(words) + r"\s*$", re.I)
        hits = self.page.get_by_text(pat).locator("visible=true")
        n = hits.count()
        if n != 1:
            raise RuntimeError(f"{n} cards exactly named {p.patient_name} - pick the right one by hand")
        hits.first.click()
        # IHX asks "Are you sure you have selected the right member?" -> Proceed
        proceed = self.page.get_by_role("button", name="Proceed").locator("visible=true")
        try:
            proceed.first.wait_for(timeout=5000)
            proceed.first.click()
        except PWTimeout:
            pass
        self.by_label("Mobile No.").wait_for(timeout=self.t)
        # the report's 10-digit URN should appear on the member IHX opened
        if p.member_urn and p.member_urn not in self.page.locator("body").inner_text():
            print(f"\n     note: URN {p.member_urn} from the report isn't shown on this member - check it's the right person", end=" ")

    def member_details(self, p: Patient):
        self.text_field("Mobile No.", p.mobile)
        self.dropdown("District", p.district)
        self.text_field("Aadhar Number", p.aadhaar)
        self.page.keyboard.press("Tab")  # close any suggestion list under the Aadhaar box
        time.sleep(0.5)
        self.click_button("Next")
        try:
            self.page.get_by_placeholder("Date of Admission").first.wait_for(timeout=self.t)
        except PWTimeout:
            raise RuntimeError("clicked Next but Treatment Details didn't open. IHX says: "
                               + (self.form_errors() or "no message shown"))

    # ---------- IHX's own date-range calendar ----------
    def _cal(self):
        return self.page.locator(".datePickerComponent").locator("visible=true").first

    def _panel_month(self, panel) -> datetime:
        return datetime.strptime(" ".join(panel.locator(".col-center").inner_text().split()), "%B %Y")

    def _show_month(self, target: datetime):
        """Move the calendar until one of its two panels shows target's month; return that panel."""
        cal = self._cal()
        want = (target.year, target.month)
        for _ in range(36):
            panels = cal.locator(".datePickerCalender")
            months = [self._panel_month(panels.nth(i)) for i in range(panels.count())]
            for i, m in enumerate(months):
                if (m.year, m.month) == want:
                    return panels.nth(i)
            left = months[0]
            back = (left.year, left.month) > want
            head = panels.first.locator(".datePickerHeader")
            # header arrows: col-start = [« year, ‹ month], col-end = [› month, » year]
            arrow = head.locator(".col-start .icon").last if back else head.locator(".col-end .icon").first
            arrow.click()
            time.sleep(0.25)
        raise RuntimeError(f"couldn't move the calendar to {target:%B %Y}")

    def _click_day(self, target: datetime):
        panel = self._show_month(target)
        cells = panel.locator(".days .cell:not(.daysHeader):not(.disabled)").filter(
            has_text=re.compile(rf"^\s*{target.day}\s*$"))
        if cells.count() != 1:
            raise RuntimeError(f"couldn't find {target:%d %b %Y} in the calendar")
        cells.first.click()
        time.sleep(0.3)

    def _time_text(self, panel) -> str:
        raw = panel.locator(".timeSelectedContent").inner_text().upper()
        m = re.search(r"(\d{1,2})\s*:\s*(\d{2})\s*(AM|PM)", raw)
        return f"{int(m.group(1)):02d}:{m.group(2)} {m.group(3)}" if m else raw.strip()

    def _set_time(self, panel, dt: datetime):
        want = dt.strftime("%I:%M %p")
        hh, mm, ap = dt.strftime("%I"), dt.strftime("%M"), dt.strftime("%p")
        # always open the time box and confirm with OK, even when the time already looks
        # right: IHX only counts a time once OK is clicked, and keeps Apply greyed out until then
        already = self._time_text(panel).replace(" ", "") == want.replace(" ", "")
        panel.locator(".timeSelectedContent").click()
        time.sleep(0.4)
        # kind 1: plain <select> boxes for hour / minute / AM-PM
        sels = self.page.locator("select").locator("visible=true")
        if already:
            pass
        elif sels.count() >= 3:
            for i, v in enumerate((hh, mm, ap)):
                sels.nth(i).select_option(label=v)
        else:
            # kind 2: a pop-up with three columns of values. Pick hour, minute, AM/PM by
            # column (left to right), one at a time: the calendar redraws after each click
            for col, v in enumerate((hh, mm, ap)):
                done = self.page.evaluate("""([col, val]) => {
                  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 &&
                        getComputedStyle(e).visibility !== 'hidden'; };
                  const skip = e => e.closest('.cell, .timeSelectedContent, .datePickerHeader, .days, .datePickerFooter');
                  const leaves = [...document.querySelectorAll('li, div, span, button, option, td')]
                    .filter(e => !skip(e) && e.children.length === 0 && /^\\s*(\\d{2}|AM|PM)\\s*$/i.test(e.textContent)
                                 && (vis(e) || vis(e.parentElement)));
                  const cols = [];
                  for (const e of leaves) {
                    const p = e.closest('ul, [class*=column], [class*=Column], [class*=list]') || e.parentElement;
                    if (!cols.includes(p)) cols.push(p);
                  }
                  cols.sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left);
                  if (cols.length < 3) return 'found ' + cols.length + ' time columns';
                  const hit = leaves.find(e => cols[col].contains(e) && e.textContent.trim().toUpperCase() === val);
                  if (!hit) return 'no ' + val + ' in column ' + (col + 1);
                  hit.scrollIntoView({block: 'center'}); hit.click();
                  return 'ok';
                }""", [col, v])
                if done != "ok":
                    raise RuntimeError(f"time chooser not recognised ({done})")
                time.sleep(0.3)
        # confirm with the chooser's OK button; if there is none, just close it
        ok = self.page.locator("button").filter(has_text=re.compile(r"^\s*(OK|Ok|Okay)\s*$")).locator("visible=true")
        if ok.count():
            ok.last.click()
        else:
            panel.locator(".col-center").click()
        time.sleep(0.4)
        got = self._time_text(panel)
        if got.replace(" ", "") != want.replace(" ", ""):
            raise RuntimeError(f"time shows {got}, wanted {want}")

    def length_of_stay(self, p: Patient):
        fmt = self.cfg.get("date_format", "%d/%b/%Y %I:%M %p")
        start_box = self.page.locator("#startDate")
        end_box = self.page.locator("#endDate")
        self.safe_click(start_box)
        self._cal().wait_for(state="visible", timeout=self.t)
        self._click_day(p.admission_dt)
        self._click_day(p.discharge_dt)
        panels = self._cal().locator(".datePickerCalender")
        try:
            self._set_time(panels.nth(0), p.admission_dt)
            self._set_time(panels.nth(1), p.discharge_dt)
        except Exception as e:
            raise RuntimeError(
                f"dates picked, but the times need you ({e}). In the open calendar set "
                f"{p.admission_dt:%I:%M %p} (left) and {p.discharge_dt:%I:%M %p} (right), then click Apply. "
                "Before that, run diagnose.py once with the time chooser open")
        apply_btn = self.page.locator(".datepicker-apply").locator("visible=true").first
        for _ in range(10):  # give IHX a moment to switch Apply on
            if not apply_btn.is_disabled():
                break
            time.sleep(0.3)
        else:
            raise RuntimeError("Apply stayed greyed out after picking both days and times - finish by hand")
        apply_btn.click()
        time.sleep(0.5)
        want_a, want_d = p.admission_dt.strftime(fmt), p.discharge_dt.strftime(fmt)
        got_a, got_d = start_box.input_value(), end_box.input_value()
        norm = lambda s: " ".join(s.upper().split())
        if norm(got_a) != norm(want_a) or norm(got_d) != norm(want_d):
            raise RuntimeError(f"dates show '{got_a}' -> '{got_d}', wanted '{want_a}' -> '{want_d}'")

    def treatment_details(self, p: Patient):
        self.page.get_by_text(p.line_of_treatment, exact=True).first.click()
        self.dropdown("Treatment", p.treatment)  # exact label, so not "Treatment Details"
        self.dropdown("Diagnosis", p.diagnosis, exact=False)
        self.dropdown("Treatment Details", p.treatment_details, exact=False)

    def doctor_details(self, p: Patient):
        name = re.sub(r"^\s*dr\.?\s*", "", p.doctor_name, flags=re.I).strip()
        self.text_field("Doctor Name", name)
        if p.doctor_reg_no:
            self.text_field("Doctor Reg No", p.doctor_reg_no, exact=False)
        if p.doctor_mobile:
            self.text_field("Doctor Mobile No", p.doctor_mobile, exact=False)
        if p.room_type and p.room_type.lower() != "others":
            self.dropdown("Room Type", p.room_type)

    def bill_details(self, p: Patient):
        heading = self.page.get_by_text("Other Bill Details").locator("visible=true").first
        try:
            self.click_button("Next")
            heading.wait_for(timeout=5000)
        except PWTimeout:
            self.page.get_by_text("Bill Details", exact=True).locator("visible=true").first.click()
            heading.wait_for(timeout=self.t)
        # option text starts with the code, e.g. "2A.S3.00029Cataract with ... ₹7500"
        self.dropdown("Packages", p.package_code, re.compile(r"^\s*" + re.escape(p.package_code), re.I))
        self.page.keyboard.press("Escape")

    def upload_documents(self, p: Patient):
        """Upload the files and type the remark, then STOP.

        The pop-up's own Submit button files the claim ("Claim successfully submitted"),
        it does not just attach the documents. So the bot never presses it.
        """
        self.docs_popup_open = True
        files = find_documents(p, self.cfg)
        print(f"\n     files: {', '.join(f.name for f in files)}", end=" ")
        self.safe_click(self.page.get_by_text("Add Documents", exact=False).locator("visible=true").first)
        modal = self.page.locator(".ant-modal:visible, [role=dialog]:visible").last
        modal.wait_for(timeout=self.t)
        chooser = modal.locator("input[type=file]")
        if not chooser.count():
            chooser = self.page.locator("input[type=file]")
        chooser.first.set_input_files([str(f) for f in files])
        # wait until every file shows "Uploaded"
        deadline = time.time() + 120
        while modal.get_by_text("Uploaded", exact=True).count() < len(files):
            if time.time() > deadline:
                raise RuntimeError("upload didn't finish within 2 minutes")
            time.sleep(1)
        self.type_into(modal.get_by_placeholder("Remarks for document upload"), p.remarks)

    def hand_over_for_submit(self, p: Patient) -> str:
        """The person's turn: the bot only outlines the Submit buttons, it never clicks them."""
        try:
            self.page.evaluate("""() => document.querySelectorAll('button').forEach(b => {
                if (b.dataset.testid === 'submit-new-admission' || /^\\s*submit\\s*$/i.test(b.textContent)) {
                    b.style.outline = '4px solid #ff4d4f'; b.style.outlineOffset = '3px'; } })""")
        except Exception:
            pass
        print(f"\n   >> {p.patient_name} is filled in. NOTHING HAS BEEN SUBMITTED YET.")
        if self.docs_popup_open:
            print("   Check the uploaded files in the pop-up. To see the rest of the form, close the pop-up with its X.\n"
                  "   WARNING: every Submit button files the claim, including the one in the documents pop-up.")
        print("   When everything is right, click Submit yourself.")
        while True:
            a = ask("   Then type d = submitted, s = skipped/not submitted, q = quit: ", "submit")
            if a in ("d", "s"):
                return {"d": "SUBMITTED", "s": "SKIPPED"}[a]
            if a == "q":  # never stop without knowing whether this claim was filed
                self.quit_after = True
                b = ask(f"   Before stopping: did you submit {p.patient_name}? d = yes, s = no: ", "submit")
                return {"d": "SUBMITTED", "s": "SKIPPED"}.get(b, "QUIT")

    def run_patient(self, p: Patient) -> str:
        self.docs_popup_open = False
        for name, fn in [
            ("Open New Admission", self.open_new_admission),
            ("Payer / TPA", self.select_payer),
            ("URN search + pick patient", self.search_member),
            ("Member details (mobile, district, Aadhaar)", self.member_details),
            ("Length of stay", self.length_of_stay),
            ("Treatment, diagnosis", self.treatment_details),
            ("Doctor details", self.doctor_details),
            ("Bill details / package", self.bill_details),
            ("Upload documents", self.upload_documents),
        ]:
            if name == "Upload documents" and self.cfg.get("no_upload"):
                print("   - Upload documents ... skipped (--no-upload)")
                continue
            self.step(name, fn, p)
        if not self.cfg.get("no_upload"):
            # noted before the person's turn, so closing the window can't lose it
            case_checks.record(p, "UNKNOWN")
        return self.hand_over_for_submit(p)


# ---------- the bot's own Chrome window ----------
def open_bot_chrome(cfg: dict, port: int) -> bool:
    """Start the bot's Chrome window (same as start_chrome.bat). Windows only."""
    if sys.platform != "win32":
        return False
    profile = HERE / cfg.get("profile_dir", "browser_profile")
    subprocess.Popen(f'start "" chrome --remote-debugging-port={port} --user-data-dir="{profile}" '
                     f'--no-first-run "{cfg["portal_url"]}"', shell=True)
    return True


def chrome_is_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def ensure_bot_chrome(cfg: dict, port: int, wait_s: int = 40) -> None:
    """Make sure the bot's Chrome window is open; leaves it alone if it already is."""
    if chrome_is_open(port):
        return
    print("Opening IHX in the bot's Chrome window. Log in there if it asks, and leave it open.", flush=True)
    if open_bot_chrome(cfg, port):
        for _ in range(wait_s):
            time.sleep(1)
            if chrome_is_open(port):
                return
    sys.exit("The bot's Chrome window didn't open. Check that Google Chrome is installed, "
             "close any Chrome window the bot opened earlier, and try again.")


def connect_bot_chrome(pw, cfg: dict, port: int, slow: int):
    ensure_bot_chrome(cfg, port)
    return pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", slow_mo=slow)


# ---------- choosing patients ----------
def pick_patients(load) -> list[Patient]:
    """Numbered list of pending patients, so nobody has to type a URN."""
    while True:
        try:
            patients = load()
        except Exception as e:
            patients = None
            print(f"\nCouldn't read the patient list: {e}")
        if patients:
            print("\nPending patients:\n")
            for i, p in enumerate(patients, 1):
                print(f"  {i:>2}. {p.patient_name}   URN {p.urn}")
                print(f"      {p.diagnosis or 'NO DIAGNOSIS'}   {p.package_code}   Dr. {p.doctor_name or 'NOT SET'}"
                      f"   admission {p.admission_dt:%d %b %Y %I:%M %p}")
            print("\nType a number and press Enter (several: 1,3).  A = all   R = reload the sheet   Q = quit")
        else:
            if patients is not None:
                print("\nNo pending patients. Add them to patients.xlsx, save it, then type R.")
            print("\nR = reload the sheet   Q = quit")
        try:
            a = input("> ").strip().lower()
        except EOFError:
            sys.exit(0)
        if a == "q":
            sys.exit(0)
        if a == "r" or not patients:
            continue
        if a in ("a", "all"):
            return patients
        nums = re.findall(r"\d+", a)
        if nums and re.fullmatch(r"[\d\s,]+", a) and all(1 <= int(n) <= len(patients) for n in nums):
            return [patients[n - 1] for n in dict.fromkeys(int(n) for n in nums)]
        print(f"Please type a number from 1 to {len(patients)}, or A, R or Q.")


# ---------- documents ----------
def patient_folder(p: Patient, cfg: dict) -> Path:
    """The docs_folder column, else '<patient name> <URN>', else '<patient name>' in docs_root.
    case_checks.check_case stops the patient if the last one could be somebody else's."""
    return case_checks.find_folder(Path(cfg["docs_root"]), p.patient_name, p.urn, p.docs_folder)[0]


def find_documents(p: Patient, cfg: dict) -> list[Path]:
    folder = patient_folder(p, cfg)
    if not folder.exists():
        root = Path(cfg["docs_root"])
        if not root.is_absolute() and not p.docs_folder:  # the bot's own folder: safe to create
            folder.mkdir(parents=True, exist_ok=True)
            raise FileNotFoundError(f"the documents folder was missing, so it was created: {folder.resolve()} "
                                    "- put the patient's documents in it")
        raise FileNotFoundError(f"no documents folder {folder}")
    exts = {e.lower() for e in cfg["allowed_extensions"]}
    max_b = cfg.get("max_file_mb", 15) * 1024 * 1024
    files, too_big = [], []
    for f in sorted(folder.iterdir()):
        if f.is_file() and f.suffix.lower() in exts:
            (too_big if f.stat().st_size > max_b else files).append(f)
    if too_big:
        raise ValueError(f"over {cfg.get('max_file_mb', 15)} MB: {', '.join(f.name for f in too_big)}")
    if not files:
        raise FileNotFoundError(f"no uploadable files in {folder}")
    return files


# ---------- results ----------
def log_result(p: Patient, status: str, note: str = ""):
    path = HERE / "results.csv"
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["time", "urn", "patient_name", "status", "note", "source_row"])
        w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M"), p.urn, p.patient_name,
                    status, note, p.row_ref])


def print_skipped(skipped: list) -> None:
    """Report rows that already have a claim, counted by reason."""
    if not skipped:
        return
    print(f"\nNOT IN THE LIST - {len(skipped)} report row(s) already have a claim:")
    for why in dict.fromkeys(s[2] for s in skipped):
        names = [f"{n} (URN ...{u[-4:]})" for n, u, w in skipped if w == why]
        more = "" if len(names) <= 5 or why.startswith("rejected") else f" and {len(names) - 5} more"
        print(f"  {why}: {len(names)} - " + ", ".join(names if not more else names[:5]) + more)
    if any(s[2].startswith("rejected") for s in skipped):
        print("  To file a rejected or cancelled one again, add it to patients.xlsx.")


def write_status_to_excel(cfg: dict, p: Patient, status: str):
    if cfg["data_source"] != "excel" or not p.excel_row:
        return  # Yeshasvini's report is never changed; submitted_claims.json has it
    if p.again and status != "SUBMITTED":
        return  # keep AGAIN in the cell until it really is submitted
    try:
        from openpyxl import load_workbook
        wb = load_workbook(cfg["excel_path"])
        ws = wb.active
        headers = [str(c.value or "").strip().lower() for c in ws[1]]
        if "status" in headers:
            col = headers.index("status") + 1
        else:
            col = len(headers) + 1
            ws.cell(row=1, column=col, value="status")
        ws.cell(row=p.excel_row, column=col, value=status)
        wb.save(cfg["excel_path"])
    except PermissionError:
        print(f"   (couldn't write {status} to the Excel file - is it open? Close it and type it in the status cell of "
              f"row {p.excel_row}. results.csv has it too)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(HERE / "config.yaml"))
    ap.add_argument("--step", action="store_true", help="pause after every section")
    ap.add_argument("--only", help="run just this URN")
    ap.add_argument("--pick", action="store_true", help="choose patients from a numbered list")
    ap.add_argument("--doctor", help="run only this doctor's patients, with their details (doctors.yaml)")
    ap.add_argument("--check-only", action="store_true",
                    help="run the data, document and Aadhaar checks, then stop without opening IHX")
    ap.add_argument("--no-upload", action="store_true",
                    help="test run: skip the documents step (nothing is sent to IHX)")
    ap.add_argument("--slow", action="store_true",
                    help="first real case: slow clicks + pause after every section")
    args = ap.parse_args()

    print(f"IHX bot {VERSION}", flush=True)
    cfg = yaml.safe_load(open(args.config, encoding="utf-8"))
    if args.no_upload:
        cfg["no_upload"] = True
    if args.step or args.slow:
        cfg["step_mode"] = True
    if "REPLACE" in cfg["portal_url"] and not args.check_only:
        sys.exit("Set portal_url in config.yaml first.")

    if args.doctor:
        docs = load_doctors(HERE / "doctors.yaml")
        doc = next((d for d in docs if d.get("key") == args.doctor), None)
        if not doc:
            sys.exit(f"No doctor '{args.doctor}' in doctors.yaml")
        d = cfg.setdefault("defaults", {})
        # no default doctor name: a row only runs for the doctor named in it
        d.update(doctor_name="", doctor_reg_no=str(doc.get("reg_no") or ""),
                 doctor_mobile=str(doc.get("mobile") or ""))
        for k in ("package_code", "diagnosis", "treatment_details", "remarks"):
            if doc.get(k):
                d[k] = str(doc[k])
        print(f"Doctor: Dr. {doc['name']}", flush=True)

    # open IHX straight away, so logging in can happen while the patient is being chosen
    if cfg.get("attach_to_open_chrome", False) and not args.check_only:
        ensure_bot_chrome(cfg, int(cfg.get("debug_port", 9222)))

    def load():
        skipped = []
        found = get_patients(cfg, skipped)
        print_skipped(skipped)
        return found

    patients = pick_patients(load) if args.pick else load()
    # compared with EVERY row, not only the chosen patients or this doctor's
    cases, ledger = get_all_cases(cfg), case_checks.load_ledger()
    if args.doctor:
        # only rows that name this doctor; rows with no doctor are never guessed
        unnamed = [p for p in patients if not p.doctor_name]
        if unnamed:
            print(f"NOT RUN - {len(unnamed)} row(s) with no doctor name in the sheet: "
                  + ", ".join(p.patient_name for p in unnamed), flush=True)
        patients = [p for p in patients if p.doctor_name
                    and doctor_key(p.doctor_name) == doctor_key(doc["name"])]
        for p in patients:  # same spelling on every form, from doctors.yaml
            p.doctor_name = doc["name"]
    # reg no. and mobile come from doctors.yaml for the doctor named in the row, never someone else's
    known = {doctor_key(d["name"]): d for d in load_doctors(HERE / "doctors.yaml")}
    for p in patients:
        d = known.get(doctor_key(p.doctor_name)) if p.doctor_name else None
        if d:
            p.doctor_reg_no = p.doctor_reg_no or str(d.get("reg_no") or "")
            p.doctor_mobile = p.doctor_mobile or str(d.get("mobile") or "")
    if args.only:
        patients = [p for p in patients if p.urn == args.only]
    ok = []
    total = len(patients)
    if patients and aadhaar_check.ai_enabled(cfg):
        print("Reading Aadhaar cards with Gemini...", flush=True)
    elif patients:
        print("Aadhaar card reading is off (no Gemini key); checking the number in the sheet only.", flush=True)
    for p in patients:
        folder = patient_folder(p, cfg)
        problems, notes = aadhaar_check.check_patient(p, cfg, folder if folder.exists() else None)
        problems += validate(p)
        clash, clash_notes = case_checks.check_case(p, cases, ledger, Path(cfg["docs_root"]))
        problems += clash
        for n in list(p.source_notes) + date_warnings(p) + clash_notes + notes:
            print(f"  {p.patient_name}: {n}", flush=True)
        if not cfg.get("no_upload") and not clash:
            try:
                find_documents(p, cfg)
            except Exception as e:
                problems.append(f"documents: {e}")
        if problems:
            print(f"NOT RUN - {p.patient_name or '?'} ({p.row_ref}): " + "; ".join(problems))
            log_result(p, "INVALID", "; ".join(problems))
            write_status_to_excel(cfg, p, "CHECK DATA")
        else:
            ok.append(p)
    patients = ok
    if args.check_only:
        print(f"\nCheck only: {len(ok)} patient(s) ready" + (", see NOT RUN lines above for the rest." if len(ok) < total else "."))
        for p in ok:
            print(f"  ready: {p.patient_name}  URN {p.urn}  Aadhaar {aadhaar_check.masked(p.aadhaar)}")
        return
    if not patients:
        sys.exit("Nothing was run. Fix the problems above in patients.xlsx or the documents folder, then start again."
                 if total else "No pending patients found.")
    print(f"{len(patients)} patient(s) to do.")

    with sync_playwright() as pw:
        slow = 800 if args.slow else 0
        attached = cfg.get("attach_to_open_chrome", False)
        if attached:
            # use the bot Chrome window opened by start_chrome.bat, already logged in
            port = int(cfg.get("debug_port", 9222))
            browser = connect_bot_chrome(pw, cfg, port, slow)
            ctx = browser.contexts[0]
            ihx_tabs = [pg for pg in ctx.pages if "ihx.in" in pg.url]
            page = ihx_tabs[0] if ihx_tabs else (ctx.pages[0] if ctx.pages else ctx.new_page())
            page.bring_to_front()
        else:
            ctx = pw.chromium.launch_persistent_context(
                str(HERE / cfg["profile_dir"]), channel=cfg.get("browser_channel") or None,
                headless=cfg.get("headless", False),
                slow_mo=slow, no_viewport=True, args=["--start-maximized"])
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
        bot = IHX(page, cfg)
        bot.wait_for_login()

        done = 0
        for i, p in enumerate(patients, 1):
            print(f"\n[{i}/{len(patients)}] {p.patient_name}  URN {p.urn}  ({p.row_ref})")
            try:
                status = bot.run_patient(p)
            except SkipPatient as e:
                status = "SKIPPED"
                log_result(p, status, f"stopped at: {e}")
                write_status_to_excel(cfg, p, status)
                continue
            except QuitRun:
                print("Stopped.")
                break
            if status == "QUIT":
                log_result(p, "UNKNOWN", "stopped without saying whether it was submitted")
                break
            case_checks.record(p, "SUBMITTED" if status == "SUBMITTED" else None)
            log_result(p, status)
            write_status_to_excel(cfg, p, status)
            done += status == "SUBMITTED"
            if bot.quit_after:
                break

        print(f"\nFinished. {done} submitted. Log: {HERE / 'results.csv'}")
        if not attached:
            ctx.close()  # attached: leave the logged-in window open for the next run


if __name__ == "__main__":
    main()
