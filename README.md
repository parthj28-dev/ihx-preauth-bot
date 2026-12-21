# IHX Pre-Auth Bot

Fills new-admission pre-authorisations on the **IHX provider portal** (provider.ihx.in) for Yeshasvini cataract cases. It does all the typing and clicking, then **stops before Submit** so a person checks the form and submits it themselves.

Built with Python and [Playwright](https://playwright.dev/python/). It runs on Windows with Google Chrome.

---

## What it does

For each patient in `patients.xlsx`, the bot:

1. Opens **New Admission** and selects the payer (**Yeshasvini_2026**)
2. Searches the patient's **URN**, clicks the card whose name matches exactly, and confirms **Proceed**
3. **Member Details:** mobile, district, Aadhaar
4. **Treatment Details:** admission and discharge date and time (in IHX's calendar), line of treatment, treatment, diagnosis, treatment details, doctor name, reg no. and mobile
5. **Bill Details:** package (default `2A.S3.00029`, cataract with foldable IOL)
6. **Documents:** uploads every file in the patient's folder, with a remark
7. **Stops before Submit.** The Submit button gets a red outline. You check the form, click Submit yourself, and tell the bot whether you submitted it.

## Features

- **Never submits on its own.** The bot is blocked in code from pressing IHX's Submit or Save to draft. A person always makes the final click.
- **Never picks the wrong patient.** Family members share a URN, so the bot only clicks a card whose name matches exactly (capitals and spacing don't matter). If nothing matches, it asks you.
- **Checks the data before starting:** 10-digit mobile, 12-digit Aadhaar, discharge after admission, documents folder present, no file over 15 MB. Rows with problems are marked `CHECK DATA` with the reason, and aren't sent.
- **Asks for help instead of guessing.** If a step can't be done, it names the step and the reason. You do that step in the browser and it carries on.
- **Logs in once a day.** It keeps its own Chrome window logged in between runs, so there's no repeated login or OTP.
- **No commands to type.** Double-click files, or a launcher window with one tile per doctor.
- **Tracking:** each patient's result is written to `patients.xlsx` (status column) and `results.csv`. Submitted patients aren't run again.
- **Test mode:** a dry run that fills every tab but uploads nothing.
- **Built-in diagnosis:** if IHX changes its website, `diagnose.py` records the page so the bot can be fixed quickly.

---

## Setup guide (one time, about 15 minutes)

### 1. Install Python
1. Download **Python 3.12** from [python.org/downloads](https://www.python.org/downloads/).
2. Run the installer. On the first screen, **tick "Add python.exe to PATH"**, then click **Install Now**.

### 2. Get the bot
1. On this page, click the green **Code** button, then **Download ZIP**.
2. Unzip it somewhere permanent, for example `D:\ihx_bot`. Keep using this folder; don't unzip a fresh copy over it later, or you'll lose your saved login and patient sheet.

### 3. Install what the bot needs
Double-click **`setup.bat`** in the folder and wait until it says "Press any key". It installs the Python packages and the Chrome driver.

### 4. Check the settings
Open **`config.yaml`** with Notepad and check:

| Setting | What to put |
|---|---|
| `portal_url` | Already set to `https://provider.ihx.in/claims/in-patient` |
| `docs_root` | The folder holding one sub-folder per patient, e.g. `'D:\PREAUTH'` (keep the single quotes) |
| `defaults` | The usual payer, diagnosis, package, remark and doctor, used when a cell in the sheet is blank |

### 5. Add your doctors
Open **`doctors.yaml`** and replace `SAMPLE DOCTOR` with your doctor's name, reg no. and mobile. You can also do this later with **Add doctor** in the launcher.

### 6. Prepare patients
Open **`patients.xlsx`**:
- Delete the made-up `SAMPLE PATIENT` row.
- Add one row per patient. Red headers are required; blue ones are optional and fall back to `config.yaml`.
- Format the URN and Aadhaar columns as **Text**, or Excel will change long numbers.
- Dates: `DD/MM/YYYY HH:MM` (24-hour), e.g. `02/12/2026 16:17`.
- `doctor_name` must be filled in; rows without a doctor never run.
- Save and close Excel before running the bot.

Put each patient's documents (Aadhaar, pre-auth form, pre-op photo) in `docs_root\<PATIENT NAME>\`. For a different folder name, put it in the `docs_folder` column.

---

## Running it

Double-click one of these in the folder:

| File | What it does |
|---|---|
| `0 Check patients only (no IHX).bat` | Runs every data, document and Aadhaar check and lists which patients are ready. IHX isn't opened. |
| `1 Test run - one patient, no upload.bat` | Asks for a URN, fills that patient's form slowly with a pause after each section, and uploads **nothing**. Use it to check the bot or demo it. |
| `2 Run one patient.bat` | Asks for a URN, fills the form, uploads the documents, and pauses after each section. Use it for the first real cases. |
| `3 Run all patients.bat` | Works through every pending patient, stopping before Submit on each one. |
| `launcher.bat` | A window with one tile per doctor and buttons instead of typing (see below). |

**First run of the day:** the bot opens its own Chrome window on IHX, separate from your normal Chrome. **Log in there, with the OTP, and leave that window open.** Later runs reuse it without logging in. If Chrome doesn't open by itself, double-click `start_chrome.bat`.

**While it runs:**
- After each section (in test and one-patient runs), check the browser, then press **Enter** in the black window.
- **NEEDS YOU** means the bot couldn't do a step. Do that step by hand in the browser and press Enter. Type `s` to skip the patient or `q` to stop.
- At the end, check all three tabs and the documents, **click Submit in the browser yourself**, then type `d`. Type `s` if you didn't submit.

### The launcher
Double-click **`launcher.bat`**:
- Click a **doctor tile** to see their pending patients, with a Check column showing **Ready** or what's wrong.
- Choose a mode (**Watch slowly**, **Check each section**, or **Run normally**) and click **Start**.
- When the bot needs you, a blue bar appears with buttons: **Continue**, **Skip patient**, **I clicked Submit**.
- **Desktop shortcut** creates an icon that opens the launcher straight on that doctor.

### Advanced: command line
`run.bat` takes options, for example: `run.bat --slow --no-upload --only <URN>`

| Option | Meaning |
|---|---|
| `--only <URN>` | Run just this patient |
| `--doctor <key>` | Run only this doctor's patients (key from `doctors.yaml`) |
| `--slow` | Slow, visible clicks and a pause after every section |
| `--step` | Pause after every section at normal speed |
| `--no-upload` | Dry run: skip the documents step |

---

## Using Yeshasvini's claim report as the patient list
Set `data_source: yeshasvini_report` in `config.yaml`, and `yeshasvini_report: path:` to the report (the 98-column Excel from Yeshasvini).

| Report column | Used for |
|---|---|
| Card Number (16 digits) | Typed into IHX's "URN No." search |
| URN (10 digits) | Checked against the member IHX opens |
| Patient Name, Patient Contact No, Memeber District | Patient card, mobile, district |
| Date Of Admission / Date Of Discharge | Dates. The report has no times, so `yeshasvini_report: times` is used |
| Package Code | Package |
| Approval Remarks / Procedure Name | Eye side, giving the diagnosis "CATARACT IN RIGHT EYE" |

Not in the report: **Aadhaar** (read from the card with `aadhaar_check`), **doctor** (from `doctors.yaml` / the launcher) and **documents** (the patient's folder). Diagnosis, eye side and package are never taken from the defaults for this source. A row that doesn't say which eye stops instead of guessing.

## Aadhaar checks
The Aadhaar logic is taken from the ECHS bot (`card_extract.py`). Like there, the AI's answer is never trusted as-is: every number is checked again in code.

**Always on, no AI:** the Aadhaar in `patients.xlsx` must be a real Aadhaar number: 12 digits, not starting with 0 or 1, and passing UIDAI's checksum (Verhoeff). A typo in any one digit, or two swapped digits, is caught before IHX is opened.

**With Gemini (`read_card_with_ai: true` in `config.yaml`):** the bot reads the Aadhaar card in each patient's folder (a PDF or photo with "aadhar"/"aadhaar" in its name) and stops the patient if:
- no valid Aadhaar can be read from the card (a misread digit fails the checksum; a 16-digit VID is rejected)
- the card's number differs from the sheet
- the card's name doesn't match the sheet (spacing and initials are allowed; a missing word, as with family members, is not)
- there's no Aadhaar card in the folder (`card_required`)

If the sheet's Aadhaar is blank, it's taken from the card. If Gemini thinks the card looks edited, the bot warns, or stops if `block_on_edit_signs: true`. Messages only ever show the last 4 digits.

**Gemini key:** set the `GEMINI_API_KEY` environment variable, or paste the key alone into a file `gemini_key.txt` in this folder. It's in `.gitignore`, so it's never committed. Use a company key for real patient documents.

**Test it without touching IHX:** double-click `0 Check patients only (no IHX).bat` (or `run.bat --check-only`). It runs every check and lists which patients are ready.

To check the logic itself: `python test_aadhaar.py`. It needs no key or internet.

## Results
- **`patients.xlsx`** status column: `SUBMITTED` rows aren't run again. `SKIPPED` and `CHECK DATA` rows run again next time, once fixed.
- **`results.csv`**: every patient, with time, status and reason.
- The first line of every run shows the bot's version, e.g. `IHX bot 21 Dec, v10`.

## If the bot gets stuck
Leave the IHX page exactly as it is. In the folder, click the address bar, type `cmd`, press Enter, and run:

```
python diagnose.py
```

It only reads the page and changes nothing. It saves `diagnose.txt`, `diagnose.png` and `diagnose_calendar.html`. Send those along with a screenshot of the bot window.

For a pop-up that closes when you switch windows (like the calendar's time box), run `python diagnose.py 15`, switch to Chrome within 15 seconds, open the pop-up, and wait.

## Files

| File | Purpose |
|---|---|
| `bot.py` | The bot |
| `data_source.py` | Reads and checks `patients.xlsx` |
| `launcher.py` | The doctor-tile window |
| `diagnose.py` | Read-only page check for fixing the bot |
| `aadhaar_check.py` | Aadhaar number checks and Gemini card reading |
| `test_aadhaar.py` | Tests for the Aadhaar checks (no key needed) |
| `config.yaml` | Settings and defaults |
| `doctors.yaml` | Doctors shown in the launcher |
| `patients.xlsx` | Patient list (template) |
| `*.bat` | Double-click shortcuts |

## Privacy
Patient sheets, documents, the saved Chrome login (`browser_profile`) and logs stay on your computer. Don't commit them to this repository; `.gitignore` already excludes them.
