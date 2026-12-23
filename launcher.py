"""IHX Pre-Auth launcher - pick a doctor, see their patients, start the bot,
and answer its questions with buttons instead of typing in a console.

    pythonw launcher.py                       open on the first doctor
    pythonw launcher.py --doctor sample-doctor  open straight on one doctor
"""
from __future__ import annotations

import argparse
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import yaml

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from data_source import get_all_cases, get_patients, phone10, validate  # noqa: E402
import case_checks  # noqa: E402

# quiet clinical palette: neutral greys, one blue accent
BG, SURFACE, LINE = "#f5f5f3", "#ffffff", "#e3e3df"
TEXT, TEXT2, MUTED = "#1c1c1a", "#5c5c57", "#8a8a84"
ACCENT, ACCENT_DARK = "#1f5f8b", "#174a6d"
OK, WARN = "#2f7a4f", "#a3471f"
FONT = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"

MODES = [
    ("Watch slowly", "--slow", "Slow clicks, pauses after every section. Use for the first real cases."),
    ("Check each section", "--step", "Normal speed, pauses after every section."),
    ("Run normally", "", "Fills each form and stops only before Submit."),
]


def doctor_key(name: str) -> str:
    return " ".join(re.sub(r"^\s*dr\.?\s*", "", str(name or ""), flags=re.I).upper().split())


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", doctor_key(name).lower()).strip("-") or "doctor"


class Launcher(tk.Tk):
    def __init__(self, start_doctor: str | None):
        super().__init__()
        self.title("IHX Pre-Auth")
        self.geometry("1180x760")
        self.minsize(980, 640)
        self.configure(bg=BG)
        self.cfg = yaml.safe_load(open(HERE / "config.yaml", encoding="utf-8"))
        self.doctors: list[dict] = []
        self.rows = []            # all pending patients, doctor fields left blank if unset
        self.selected: str | None = start_doctor
        self.proc: subprocess.Popen | None = None
        self.q: queue.Queue = queue.Queue()
        self.mode = tk.IntVar(value=0)
        self.last_reason = ""
        self._style()
        self._build()
        self.reload()
        self.after(100, self._pump)
        self.protocol("WM_DELETE_WINDOW", self._close)

    # ---------- look ----------
    def _style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=TEXT, font=(FONT, 10))
        s.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=TEXT,
                    rowheight=30, bordercolor=LINE, borderwidth=1, font=(FONT, 10))
        s.configure("Treeview.Heading", background=BG, foreground=TEXT2, relief="flat",
                    font=(FONT, 9), padding=(8, 6))
        s.map("Treeview", background=[("selected", "#e8eef3")], foreground=[("selected", TEXT)])
        s.configure("TRadiobutton", background=SURFACE, foreground=TEXT, font=(FONT, 10))
        s.map("TRadiobutton", background=[("active", SURFACE)])
        for name, bg, fg, hover in [("Primary", ACCENT, "#ffffff", ACCENT_DARK),
                                    ("Quiet", SURFACE, TEXT, "#efefec")]:
            s.configure(f"{name}.TButton", background=bg, foreground=fg, bordercolor=LINE if name == "Quiet" else bg,
                        focusthickness=1, focuscolor=ACCENT, padding=(14, 7), font=(FONT, 10))
            s.map(f"{name}.TButton", background=[("disabled", "#d9d9d5"), ("active", hover)],
                  foreground=[("disabled", MUTED)])

    def _label(self, parent, text, size=10, color=TEXT, weight="normal", bg=SURFACE, **kw):
        return tk.Label(parent, text=text, bg=bg, fg=color, font=(FONT, size, weight), anchor="w",
                        justify="left", **kw)

    def _build(self):
        # header
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=24, pady=(20, 12))
        self._label(head, "IHX Pre-Auth", 15, bg=BG).pack(side="left")
        self.payer_lbl = self._label(head, "", 10, MUTED, bg=BG)
        self.payer_lbl.pack(side="left", padx=(12, 0), pady=(4, 0))
        ttk.Button(head, text="Open patient sheet", style="Quiet.TButton",
                   command=self.open_sheet).pack(side="right")
        ttk.Button(head, text="Refresh", style="Quiet.TButton",
                   command=self.reload).pack(side="right", padx=(0, 8))

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=24, pady=(0, 20))

        # left: doctors
        left = tk.Frame(body, bg=BG, width=264)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self._label(left, "Doctors", 10, TEXT2, bg=BG).pack(fill="x", pady=(0, 8))
        self.doc_list = tk.Frame(left, bg=BG)
        self.doc_list.pack(fill="x")
        actions = tk.Frame(left, bg=BG)
        actions.pack(fill="x", pady=(12, 0))
        ttk.Button(actions, text="Add doctor", style="Quiet.TButton",
                   command=lambda: self.edit_doctor(None)).pack(side="left")

        # right: selected doctor
        right = tk.Frame(body, bg=SURFACE, highlightthickness=1, highlightbackground=LINE)
        right.pack(side="left", fill="both", expand=True, padx=(20, 0))

        top = tk.Frame(right, bg=SURFACE)
        top.pack(fill="x", padx=24, pady=(20, 4))
        self.doc_title = self._label(top, "", 14)
        self.doc_title.pack(side="left")
        self.shortcut_btn = ttk.Button(top, text="Desktop shortcut", style="Quiet.TButton",
                                       command=self.make_shortcut)
        self.shortcut_btn.pack(side="right")
        self.edit_btn = ttk.Button(top, text="Edit", style="Quiet.TButton",
                                   command=lambda: self.edit_doctor(self.current()))
        self.edit_btn.pack(side="right", padx=(0, 8))
        self.doc_meta = self._label(right, "", 10, TEXT2)
        self.doc_meta.pack(fill="x", padx=24, pady=(0, 16))

        cols = ("patient", "urn", "admission", "check")
        self.tree = ttk.Treeview(right, columns=cols, show="headings", height=6, selectmode="none")
        for c, t, w in [("patient", "Patient", 200), ("urn", "URN", 170),
                        ("admission", "Admission", 150), ("check", "Check", 360)]:
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=w, anchor="w", stretch=c == "check")
        self.tree.tag_configure("bad", foreground=WARN)
        self.tree.tag_configure("ok", foreground=TEXT)
        self.tree.pack(fill="x", padx=24)
        self.summary = self._label(right, "", 9, MUTED, wraplength=720)
        self.summary.pack(fill="x", padx=24, pady=(8, 16))

        run = tk.Frame(right, bg=SURFACE)
        run.pack(fill="x", padx=24)
        modes = tk.Frame(run, bg=SURFACE)
        modes.pack(side="left", fill="x", expand=True)
        for i, (title, _, hint) in enumerate(MODES):
            row = tk.Frame(modes, bg=SURFACE)
            row.pack(fill="x", pady=1)
            ttk.Radiobutton(row, text=title, variable=self.mode, value=i).pack(side="left")
            self._label(row, hint, 9, MUTED).pack(side="left", padx=(8, 0))
        btns = tk.Frame(run, bg=SURFACE)
        btns.pack(side="right", anchor="n")
        self.stop_btn = ttk.Button(btns, text="Stop", style="Quiet.TButton", command=self.stop)
        self.stop_btn.pack(side="right")
        self.start_btn = ttk.Button(btns, text="Start", style="Primary.TButton", command=self.start)
        self.start_btn.pack(side="right", padx=(0, 8))

        # question bar - appears when the bot needs the operator
        self.ask_bar = tk.Frame(right, bg="#eef3f7", highlightthickness=1, highlightbackground="#c9d8e4")
        self.ask_text = self._label(self.ask_bar, "", 10, TEXT, bg="#eef3f7", wraplength=720)
        self.ask_text.pack(fill="x", padx=16, pady=(12, 0))
        self.ask_btns = tk.Frame(self.ask_bar, bg="#eef3f7")
        self.ask_btns.pack(fill="x", padx=16, pady=(8, 12))

        self.activity_lbl = self._label(right, "Activity", 10, TEXT2)
        self.activity_lbl.pack(fill="x", padx=24, pady=(16, 6))
        logf = tk.Frame(right, bg=SURFACE)
        logf.pack(fill="both", expand=True, padx=24, pady=(0, 20))
        self.log = tk.Text(logf, height=10, bg="#fafaf8", fg=TEXT, relief="flat", wrap="word",
                           font=("Consolas" if sys.platform == "win32" else "DejaVu Sans Mono", 9),
                           highlightthickness=1, highlightbackground=LINE, padx=10, pady=8)
        self.log.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(logf, command=self.log.yview)
        sb.pack(side="right", fill="y")
        self.log.configure(yscrollcommand=sb.set, state="disabled")
        self.log.tag_configure("warn", foreground=WARN)
        self.log.tag_configure("ok", foreground=OK)
        self._sync_buttons()

    # ---------- data ----------
    def reload(self):
        data = yaml.safe_load(open(HERE / "doctors.yaml", encoding="utf-8")) if (HERE / "doctors.yaml").exists() else {}
        self.doctors = (data or {}).get("doctors") or []
        self.payer_lbl.config(text=f"{self.cfg['defaults'].get('payer', '')}  ·  {self.cfg['data_source']} list")
        defaults = {k: v for k, v in self.cfg.get("defaults", {}).items()
                    if k not in ("doctor_name", "doctor_reg_no", "doctor_mobile")}
        try:
            cfg = dict(self.cfg, defaults=defaults)
            self.skipped = []
            self.rows = get_patients(cfg, self.skipped)
            self.cases, self.ledger = get_all_cases(cfg), case_checks.load_ledger()
            self.load_error = ""
        except Exception as e:
            self.rows, self.load_error = [], str(e)
        if self.doctors and self.selected not in [d["key"] for d in self.doctors]:
            self.selected = self.doctors[0]["key"]
        self.draw_doctors()
        self.show_doctor()

    def current(self) -> dict | None:
        return next((d for d in self.doctors if d["key"] == self.selected), None)

    def patients_for(self, doc: dict):
        k = doctor_key(doc["name"])
        return [p for p in self.rows if p.doctor_name and doctor_key(p.doctor_name) == k]

    def check(self, p, doc) -> str:
        import copy
        from bot import find_documents
        q = copy.copy(p)
        q.doctor_name = q.doctor_name or doc["name"]
        q.doctor_reg_no = q.doctor_reg_no or str(doc.get("reg_no") or "")
        q.doctor_mobile = q.doctor_mobile or str(doc.get("mobile") or "")
        for f in ("package_code", "diagnosis", "treatment_details"):
            if doc.get(f) and not getattr(p, f, ""):
                setattr(q, f, str(doc[f]))
        problems = validate(q)
        clash, _ = case_checks.check_case(q, self.cases, self.ledger, Path(self.cfg["docs_root"]))
        problems += clash
        if not clash:
            try:
                find_documents(q, self.cfg)
            except Exception as e:
                problems.append(str(e))
        return "; ".join(problems)

    # ---------- doctors column ----------
    def draw_doctors(self):
        for w in self.doc_list.winfo_children():
            w.destroy()
        if not self.doctors:
            self._label(self.doc_list, "No doctors yet. Add one to start.", 10, MUTED, bg=BG).pack(fill="x")
        for d in self.doctors:
            sel = d["key"] == self.selected
            n = len(self.patients_for(d))
            tile = tk.Frame(self.doc_list, bg=SURFACE, cursor="hand2", highlightthickness=1,
                            highlightbackground=ACCENT if sel else LINE)
            tile.pack(fill="x", pady=(0, 8))
            name = self._label(tile, f"Dr. {d['name'].title()}", 11, TEXT)
            name.pack(fill="x", padx=14, pady=(10, 0))
            sub = self._label(tile, f"{n} pending" + (f"  ·  Reg {d['reg_no']}" if d.get("reg_no") else ""),
                              9, ACCENT if sel else MUTED)
            sub.pack(fill="x", padx=14, pady=(2, 10))
            for w in (tile, name, sub):
                w.bind("<Button-1>", lambda e, k=d["key"]: self.select(k))

    def select(self, key):
        if self.proc:
            return
        self.selected = key
        self.draw_doctors()
        self.show_doctor()

    def show_doctor(self):
        self.tree.delete(*self.tree.get_children())
        doc = self.current()
        if not doc:
            self.doc_title.config(text="No doctor selected")
            self.doc_meta.config(text="")
            self.summary.config(text="")
            self._sync_buttons()
            return
        self.doc_title.config(text=f"Dr. {doc['name'].title()}")
        bits = [f"Reg no. {doc['reg_no']}" if doc.get("reg_no") else "No reg no.",
                f"Mobile {doc['mobile']}" if doc.get("mobile") else "No mobile",
                f"Package {doc.get('package_code') or self.cfg['defaults'].get('package_code', '')}"]
        self.doc_meta.config(text="   ·   ".join(bits))
        pts = self.patients_for(doc)
        ready = 0
        for p in pts:
            problem = self.check(p, doc)
            ready += not problem
            self.tree.insert("", "end", values=(p.patient_name, p.urn, p.admission_dt.strftime("%d %b %Y, %I:%M %p"),
                                                problem or "Ready"), tags=("bad" if problem else "ok",))
        unnamed = [p.patient_name for p in self.rows if not p.doctor_name]
        note = (f"  {len(unnamed)} row(s) in the sheet have no doctor name and won't run for anyone: "
                + ", ".join(unnamed[:4]) + ("…" if len(unnamed) > 4 else "")) if unnamed else ""
        if self.skipped:
            note += f"  {len(self.skipped)} report row(s) already have a claim and are left out."
        if self.load_error:
            self.summary.config(text=f"Couldn't read the patient list: {self.load_error}", fg=WARN)
        elif not pts:
            self.summary.config(text="No pending patients for this doctor in the patient sheet." + note,
                                fg=WARN if unnamed else MUTED)
        else:
            skip = len(pts) - ready
            self.summary.config(fg=WARN if (skip or unnamed) else MUTED,
                                text=f"{ready} ready" + (f", {skip} will be skipped until the sheet is fixed" if skip else "")
                                + "." + note)
        self.ready_count = ready
        self._sync_buttons()

    def edit_doctor(self, doc: dict | None):
        win = tk.Toplevel(self, bg=SURFACE)
        win.title("Edit doctor" if doc else "Add doctor")
        win.transient(self)
        win.resizable(False, False)
        fields = [("name", "Name (without Dr.)"), ("reg_no", "Reg no."), ("mobile", "Mobile"),
                  ("package_code", "Package code (only if different from usual)")]
        vals = {}
        for i, (k, label) in enumerate(fields):
            self._label(win, label, 9, TEXT2).grid(row=i * 2, column=0, sticky="w", padx=20, pady=(14 if i == 0 else 8, 2))
            v = tk.StringVar(value=str((doc or {}).get(k) or ""))
            e = ttk.Entry(win, textvariable=v, width=40, font=(FONT, 10))
            e.grid(row=i * 2 + 1, column=0, sticky="we", padx=20)
            vals[k] = v
        bar = tk.Frame(win, bg=SURFACE)
        bar.grid(row=99, column=0, sticky="e", padx=20, pady=16)

        def save():
            name = doctor_key(vals["name"].get())
            mob = phone10(vals["mobile"].get())
            if not name:
                messagebox.showwarning("Doctor", "Enter the doctor's name", parent=win)
                return
            if vals["mobile"].get().strip() and len(mob) != 10:
                messagebox.showwarning("Doctor", "Mobile should be 10 digits", parent=win)
                return
            entry = {"key": (doc or {}).get("key") or slug(name), "name": name,
                     "reg_no": vals["reg_no"].get().strip(), "mobile": mob}
            if vals["package_code"].get().strip():
                entry["package_code"] = vals["package_code"].get().strip().upper()
            others = [d for d in self.doctors if d["key"] != entry["key"]]
            if not doc and any(d["key"] == entry["key"] for d in self.doctors):
                messagebox.showwarning("Doctor", "That doctor is already in the list", parent=win)
                return
            keep = [dict(d) for d in self.doctors]
            if doc:
                keep = [entry if d["key"] == doc["key"] else d for d in keep]
            else:
                keep = others + [entry]
            self.save_doctors(keep)
            self.selected = entry["key"]
            win.destroy()
            self.reload()

        def remove():
            if messagebox.askyesno("Remove doctor", f"Remove Dr. {doc['name'].title()} from the list?", parent=win):
                self.save_doctors([d for d in self.doctors if d["key"] != doc["key"]])
                self.selected = None
                win.destroy()
                self.reload()

        ttk.Button(bar, text="Save", style="Primary.TButton", command=save).pack(side="right")
        ttk.Button(bar, text="Cancel", style="Quiet.TButton", command=win.destroy).pack(side="right", padx=(0, 8))
        if doc:
            ttk.Button(bar, text="Remove", style="Quiet.TButton", command=remove).pack(side="left")

    def save_doctors(self, docs):
        with open(HERE / "doctors.yaml", "w", encoding="utf-8") as fh:
            fh.write("# Doctors shown in the launcher. Edit here or with Add doctor / Edit in the launcher.\n")
            yaml.safe_dump({"doctors": docs}, fh, sort_keys=False, allow_unicode=True)

    def make_shortcut(self):
        doc = self.current()
        if not doc:
            return
        desktop = Path(os.environ.get("USERPROFILE", Path.home())) / "Desktop"
        if not desktop.exists():
            desktop = Path.home()
        exe = Path(sys.executable)
        pyw = exe.with_name("pythonw.exe")
        runner = pyw if pyw.exists() else exe
        path = desktop / f"IHX - Dr {doc['name'].title()}.bat"
        path.write_text(f'@echo off\r\nstart "" "{runner}" "{HERE / "launcher.py"}" --doctor {doc["key"]}\r\n',
                        encoding="utf-8")
        messagebox.showinfo("Shortcut", f"Added to your desktop:\n{path.name}\n\n"
                            "Double-click it to open the launcher on this doctor.")

    def open_sheet(self):
        path = Path(self.cfg["excel_path"])
        path = path if path.is_absolute() else HERE / path
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except AttributeError:
            subprocess.Popen(["xdg-open", str(path)])
        except OSError as e:
            messagebox.showerror("Patient sheet", str(e))

    # ---------- running the bot ----------
    def start(self):
        doc = self.current()
        if not doc or self.proc:
            return
        flag = MODES[self.mode.get()][1]
        cmd = [sys.executable.replace("pythonw.exe", "python.exe"), "-u", str(HERE / "bot.py"),
               "--doctor", doc["key"]] + ([flag] if flag else [])
        env = dict(os.environ, IHX_GUI="1", PYTHONIOENCODING="utf-8")
        self.clear_log()
        self.write(f"Starting for Dr. {doc['name'].title()} ({MODES[self.mode.get()][0].lower()})")
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.proc = subprocess.Popen(cmd, cwd=HERE, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", bufsize=1,
                                     creationflags=flags)
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()
        self._sync_buttons()

    def _read(self, proc):
        for line in proc.stdout:
            self.q.put(("line", line.rstrip("\n")))
        proc.wait()
        self.q.put(("exit", proc.returncode))

    def _pump(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "line":
                    self.on_line(val)
                else:
                    self.on_exit(val)
        except queue.Empty:
            pass
        self.after(100, self._pump)

    def on_line(self, line: str):
        if line.startswith("##ASK##|"):
            _, kind, prompt = line.split("|", 2)
            self.show_question(kind, prompt)
            return
        if "Couldn't do" in line:
            self.last_reason = line.strip()
        tag = "warn" if ("NEEDS YOU" in line or "NOT RUN" in line or "Couldn't" in line) else (
            "ok" if line.strip().endswith(" ok") else None)
        self.write(line, tag)

    def show_question(self, kind: str, prompt: str):
        for w in self.ask_btns.winfo_children():
            w.destroy()
        if kind == "submit":
            text = ("The form is filled in and NOT submitted. Check the documents, close their pop-up with its X, and check all three tabs. "
                    "Then click Submit in the browser yourself. Every Submit button files the claim, including the one in the pop-up.")
            buttons = [("I clicked Submit", "d", "Primary"), ("Not submitted", "s", "Quiet"), ("Stop", "q", "Quiet")]
        elif kind == "step":
            m = re.search(r"'(.+?)' done", prompt)
            text = f"{m.group(1) if m else 'Section'} is done. Check it in the browser."
            buttons = [("Continue", "", "Primary"), ("Skip patient", "s", "Quiet"), ("Stop", "q", "Quiet")]
        else:
            reason = self.last_reason.replace("Couldn't do", "The bot couldn't do") if self.last_reason else "The bot needs help with a step."
            text = f"{reason}\nDo this part by hand in the browser, then continue."
            buttons = [("Done, continue", "", "Primary"), ("Skip patient", "s", "Quiet"), ("Stop", "q", "Quiet")]
        self.ask_text.config(text=text)
        for label, answer, style in buttons:
            ttk.Button(self.ask_btns, text=label, style=f"{style}.TButton",
                       command=lambda a=answer: self.answer(a)).pack(side="left", padx=(0, 8))
        self.ask_bar.pack(fill="x", padx=24, pady=(16, 0), before=self.activity_lbl)
        self.bell()
        self.lift()

    def answer(self, a: str):
        self.ask_bar.pack_forget()
        self.last_reason = ""
        if self.proc and self.proc.stdin:
            try:
                self.proc.stdin.write(a + "\n")
                self.proc.stdin.flush()
            except OSError:
                pass

    def stop(self):
        if not self.proc:
            return
        if self.ask_bar.winfo_ismapped():
            self.answer("q")
        elif messagebox.askyesno("Stop", "Stop the bot now? The form in the browser is left as it is."):
            self.proc.terminate()

    def on_exit(self, code):
        self.ask_bar.pack_forget()
        self.write("Finished." if code == 0 else f"Stopped (code {code}).", "ok" if code == 0 else "warn")
        self.proc = None
        self.reload()

    def write(self, text, tag=None):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag or ())
        self.log.see("end")
        self.log.configure(state="disabled")

    def clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _sync_buttons(self):
        running = self.proc is not None
        has_doc = self.current() is not None
        ready = getattr(self, "ready_count", 0)
        self.start_btn.state(["!disabled"] if (has_doc and not running and ready) else ["disabled"])
        self.stop_btn.state(["!disabled"] if running else ["disabled"])
        for b in (self.edit_btn, self.shortcut_btn):
            b.state(["!disabled"] if (has_doc and not running) else ["disabled"])

    def _close(self):
        if self.proc and not messagebox.askyesno("Close", "The bot is still running. Stop it and close?"):
            return
        if self.proc:
            self.proc.terminate()
        self.destroy()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--doctor", help="open on this doctor (key from doctors.yaml)")
    args = ap.parse_args()
    os.chdir(HERE)  # shortcuts start elsewhere; relative paths in config.yaml are from here
    Launcher(args.doctor).mainloop()


if __name__ == "__main__":
    main()
