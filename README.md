# IHX Pre-Auth Bot

Fills Yeshasvini pre-authorisation forms on the IHX portal (provider.ihx.in). It types the patient's details, picks the dates, fills the treatment and package, and uploads the documents. **It never submits.** A person checks the form and clicks Submit.

No programming knowledge is needed. Follow the steps in order. The short version is in `START HERE.txt`.

**Contents**
1. [What you need](#1-what-you-need)
2. [Download the bot](#2-download-the-bot)
3. [Install it (first time only)](#3-install-it-first-time-only)
4. [Add your doctors](#4-add-your-doctors)
5. [Turn on Aadhaar card reading (optional)](#5-turn-on-aadhaar-card-reading-optional)
6. [Add a patient](#6-add-a-patient)
7. [Run the bot](#7-run-the-bot)
8. [Logging in to IHX](#8-logging-in-to-ihx)
9. [Results](#9-results)
10. [Messages and how to fix them](#10-messages-and-how-to-fix-them)
11. [Updating or moving the bot](#11-updating-or-moving-the-bot)
12. [Privacy](#12-privacy)
13. [Not tested yet](#13-not-tested-yet)
14. [For developers](#14-for-developers)

---

## 1. What you need

| Item | Notes |
|---|---|
| Windows 10 or 11 computer | With internet. A hospital computer may need the IT team to allow installing Python. |
| IHX login | Username, password, and the phone that receives the OTP |
| Patient details | URN, name as on IHX, mobile, district, Aadhaar number, dates, eye, doctor |
| Patient documents | Aadhaar card, pre-auth form, pre-op report. PDF or photo, up to 15 MB each |
| Excel | To fill the patient sheet |
| Gemini key | Optional. Only for reading Aadhaar cards automatically |

Setup installs Python, the bot's libraries and Google Chrome if they are missing.

## 2. Download the bot

**If you were sent a zip file,** save it and go to "Unzip" below.

**From GitHub:** sign in to GitHub, open this page, check that the right branch is selected at the top left, then click the green **Code** button and **Download ZIP**. If GitHub says the page doesn't exist, your account hasn't been given access to this private repository.

**Unzip:** right-click the zip, choose **Extract All**, and pick a permanent place such as Documents. Don't run the bot from inside the zip, and don't put it in a shared or cloud-synced folder, because it will hold patient details.

## 3. Install it (first time only)

1. Open the extracted folder, the one that contains `START HERE.txt`.
2. Double-click **`1 SETUP - first time only`**.
3. If Windows shows a blue "Windows protected your PC" box, click **More info**, then **Run anyway**.
4. Wait 5 to 10 minutes. If Windows asks for permission to install something, click **Yes**.
5. When you see **SETUP FINISHED**, press any key.

If setup opens the Python website instead, it couldn't install Python by itself:
1. Click the download button and open the downloaded file.
2. On its first screen, **tick "Add python.exe to PATH"**, then click **Install Now**.
3. Double-click `1 SETUP - first time only` again.

## 4. Add your doctors

1. Double-click **`launcher.bat`** and click **Add doctor**.
2. Enter the name without "Dr.", the registration number and the mobile number, then **Save**.
3. Repeat for each doctor. If "Sample Doctor" is in the list, select it, click **Edit**, then **Remove**.
4. Close the window.

The bot then fills the registration number and mobile by itself whenever that doctor's name is in the patient sheet.

## 5. Turn on Aadhaar card reading (optional)

Without this, the bot still checks that the Aadhaar number typed in the sheet is a valid one. With it, Google Gemini also reads the card in the patient's folder, and the bot stops if its number or name differs from the sheet.

1. Go to [aistudio.google.com](https://aistudio.google.com), sign in, click **Get API key**, then **Create API key**, and copy it.
2. Open **`gemini_key.txt`** in the bot's folder. It is blank.
3. Paste only the key: no quotes, no spaces, no other words. Save and close.

It switches on by itself once the key is there. To switch it off, make the file blank again.

- Keys start with `AQ.` or, for older ones, `AIza`. Both are fine.
- Use the organisation's own paid key for real patients. On Google's free tier, what you send may be used to improve Google's products.
- Never share the key, put it in a chat, or upload it to GitHub.

## 6. Add a patient

### Fill the sheet
Open **`patients.xlsx`** and fill one row per patient. **Red** columns must be filled. **Blue** ones can stay blank.

| Column | What to type | Example |
|---|---|---|
| `urn` | The 16-digit number searched on IHX | 1234567890123456 |
| `patient_name` | Exactly as IHX shows it | SAMPLE PATIENT |
| `mobile` | 10 digits | 9000000000 |
| `district` | As in the IHX list | Mysore |
| `aadhaar` | 12 digits. May be blank if card reading is on | |
| `admission_dt`, `discharge_dt` | DD/MM/YYYY HH:MM, 24-hour clock | 02/12/2026 16:17 |
| `diagnosis` | Pick the LEFT or RIGHT eye from the drop-down | CATARACT IN RIGHT EYE |
| `doctor_name` | The treating doctor | |
| `package_code` | Blank means `2A.S3.00029` (cataract with foldable lens) | |
| `treatment_details` | Blank means the same text as `diagnosis` | |
| `docs_folder` | Only if the documents folder isn't named like the patient | |
| `status` | Leave blank. The bot fills it | |

Row 2 is a made-up example marked SKIP. Delete it, or type over it and clear its status.

**Always check the eye against the papers.** The bot can't know if the wrong eye was chosen.

**Save and close Excel** before starting the bot.

### Add the documents
1. Open the **`PATIENT DOCUMENTS`** folder.
2. Make a folder named exactly like `patient_name`.
3. Put the patient's files in it. Put **"aadhaar"** in the Aadhaar card's file name, for example `aadhaar card.pdf`.

Every file in that folder is uploaded to IHX, so keep only the right ones there.

**Two patients with the same name:** add the URN after the name, for example `LAKSHMAMMA 1234567890123456`, or just its last 4 digits, `LAKSHMAMMA 3456`. Until each has their own folder, the bot stops them and creates the folders for you to fill. This also applies if the other patient was submitted earlier.

**One patient with two admissions:** clear the old files out of the folder first, or name a separate folder in `docs_folder`.

## 7. Run the bot

| Double-click | What it does |
|---|---|
| **`2 CHECK PATIENTS - IHX not opened`** | Checks every pending patient's details and documents, and says who is ready |
| **`3 PRACTICE RUN - nothing uploaded`** | Fills the form slowly without uploading documents. For learning. **Don't click Submit after it** |
| **`4 START BOT`** | The real run, with documents |

**Steps for a real run**
1. Double-click **`2 CHECK PATIENTS`**. Fix anything marked `NOT RUN` and run it again until the patient is listed as ready.
2. Double-click **`4 START BOT`**. IHX opens in the bot's Chrome window. Log in if it asks.
3. The black window shows a numbered list of pending patients. **Type the number and press Enter.** For several, type `1,3`; for all, type `A`. `R` reloads the sheet and `Q` quits.
4. The bot fills one section and stops. Check that section in Chrome, then press **Enter** in the black window to go on.
5. If it says **NEEDS YOU**, do that one step yourself in Chrome, then press **Enter**. Or type `s` to skip the patient, `q` to stop.
6. At the end, the documents pop-up is open and the Submit buttons have a red outline. Nothing has been submitted yet. Check the uploaded files, close the pop-up with its X, and check the name, eye, dates, doctor and package on all three tabs.
7. **When everything is right, click Submit in Chrome yourself.**

> **Every Submit button files the claim, including the one inside the documents pop-up.** That one doesn't just attach the documents. Don't click it until you've checked everything.

8. In the black window, type `d` if you submitted it or `s` if you didn't, then press Enter.

Don't click or type in the bot's Chrome window while it is filling a section.

IHX may keep a draft for a practice run or a run you stopped. Delete those drafts in IHX if you don't need them.

## 8. Logging in to IHX

- The bot uses its **own Chrome window**, separate from your normal Chrome. It opens by itself when you start the bot.
- Log in there once, with the OTP. The bot waits up to 10 minutes, then carries on by itself.
- **Leave that window open.** The next run uses the same window, so you don't log in again. You can minimise it.
- You need to log in again if the window is closed, the computer restarts, or IHX logs you out by itself.
- To open the window without running the bot, double-click `start_chrome.bat`.

## 9. Results

- The **`status`** column in `patients.xlsx`:
  - `SUBMITTED`: you told the bot it was submitted. It won't be run again.
  - `SKIPPED`: not submitted. It stays in the list.
  - `CHECK DATA`: something needs fixing. It stays in the list.
- **`results.csv`**: a log of every patient, with the time and the reason.
- **`submitted_claims.json`**: the bot's own record of what was submitted, so the same claim isn't filed twice. Don't edit or delete it.

**To file a submitted patient again on purpose, type `AGAIN` in their status cell.** Clearing the cell isn't enough.

## 10. Messages and how to fix them

**Setup and Chrome**

| Message | What to do |
|---|---|
| The bot is not set up on this computer yet | Double-click `1 SETUP - first time only` |
| SETUP DID NOT FINISH | Check the internet and run setup again. On an office network, ask IT to allow `pypi.org` and `files.pythonhosted.org` |
| The bot's Chrome window didn't open | Close the Chrome window the bot opened earlier and start again. Check that Google Chrome is installed |
| Not logged in yet | Log in in the bot's Chrome window, then start the bot again |

**Patient details**

| Message | What to do |
|---|---|
| No pending patients | Add a row to `patients.xlsx`. Check that its `status` cell is blank, then save |
| Couldn't read the patient list | Close Excel. The message names the row and cell if a date is wrong |
| couldn't write status to the Excel file | Close Excel next time. The result is still in `results.csv` |
| URN / mobile looks wrong, or is not 10 digits | Correct the number in the sheet |
| Aadhaar ... is not a valid Aadhaar number | A digit is wrong. Copy it again from the card. A 16-digit number is the VID, not the Aadhaar |
| diagnosis is blank / doctor name is blank | Fill that cell. The bot never guesses the eye or the doctor |
| discharge is not after admission | Correct the dates |
| admission date is more than a year from today | Usually a typing mistake in the year. Correct it |
| CHECK: ... more than 30 days from today, or the stay is ... days long | Only a warning. Check the dates against the papers |
| diagnosis doesn't say LEFT or RIGHT eye | Pick the diagnosis from the drop-down |
| diagnosis says one eye but treatment details says the other | Correct whichever is wrong |
| the doctor is still the made-up SAMPLE DOCTOR | Type the real doctor's name |
| a claim for this admission was already submitted | It was filed with this bot before. If you really want to file it again, type `AGAIN` in the status cell |
| the bot was never told whether it was submitted | The last run closed at the Submit step. Look on IHX. Type `SUBMITTED` in the status cell if it was filed, or `AGAIN` if it wasn't |
| same patient and admission date as Excel row ... | The case is in the sheet twice. Delete one row |
| submitted_claims.json can't be read | Restore the file from a backup. Delete it only after checking on IHX what was filed |

**Documents and Aadhaar card**

| Message | What to do |
|---|---|
| the documents folder was missing, so it was created | Put the patient's files in that folder and start again |
| another patient is also named ... | Put each patient's documents in their own folder, named with the name and URN. See [section 6](#6-add-a-patient) |
| the documents folder is also used by a different patient | Two rows point to one folder. Correct `docs_folder`, or give each patient a folder |
| no uploadable files | The folder is empty, or has file types IHX doesn't take. Use PDF, JPG or PNG |
| over 15 MB | Scan again at lower quality, or split the file |
| no Aadhaar card file in the patient's folder | Rename the card so its name contains "aadhaar" |
| Aadhaar in the sheet differs from the card | Check both. It may be another person's card |
| name on the Aadhaar card doesn't match | Check that it's the right patient. If only the spelling differs, see below |
| Gemini error 400 or 401 | The key is wrong or incomplete. Create a new one and paste it into `gemini_key.txt` |
| Gemini error 403 | This key isn't allowed. Create a new one |
| Gemini error 404 | Google retired the model. Put a current Flash-Lite model name in `gemini_model` in `config.yaml` |
| Gemini couldn't read the card | Check the internet and use a clearer scan. To carry on without card reading, make `gemini_key.txt` blank |

If the card's spelling is really different for the right patient, open `config.yaml` in Notepad and set `block_on_name_mismatch: false`. The bot then warns instead of stopping.

**While filling the form**

| Message | What to do |
|---|---|
| cards exactly named ... pick the right one by hand | The name in the sheet isn't exactly the name on IHX, or two people share it. Click the right card, then press Enter |
| Next is greyed out. IHX says ... | Fix the field IHX names, then press Enter |
| dates picked, but the times need you | Set the two times in the calendar, click OK and Apply, then press Enter |
| NEEDS YOU at "Upload documents" | Add the files and the remark by hand, but **don't click Submit in the pop-up yet**, because it files the claim. Press Enter |
| Any other NEEDS YOU | Do that step by hand and press Enter |

If the bot gets stuck at the same step every time, IHX has probably changed its page. See [For developers](#14-for-developers). Patients can still be finished by doing that step by hand.

## 11. Updating or moving the bot

**Updating to a new version**
1. Extract the new version into a new folder.
2. Copy these from the old folder into the new one: `patients.xlsx`, `doctors.yaml`, `gemini_key.txt`, `results.csv`, `submitted_claims.json`, `PATIENT DOCUMENTS` and `browser_profile`. Close the bot's Chrome window first.
3. Run `1 SETUP - first time only` in the new folder.
4. When the new version works, delete the old folder.

Don't copy the old `bot.py`, `config.yaml` or the `.venv` folder.

**Moving the folder:** delete the `.venv` folder inside it, then run setup again.

**Another computer:** repeat this guide from step 2. Each computer needs its own setup and login.

**Removing the bot:** delete the folder. That also removes the patient details, documents and saved login in it.

## 12. Privacy

- Patient details, documents and results stay in this folder on your computer. They go only to IHX and, if card reading is on, the Aadhaar card goes to Google Gemini.
- The folder also holds a saved IHX login in `browser_profile`. **Don't zip, email or share a folder that has been used.** Share a fresh download.
- Messages show only the last 4 digits of Aadhaar numbers.
- Delete a patient's documents folder when your hospital's rules say it's no longer needed.
- Never upload patient data or a filled `gemini_key.txt` to GitHub.

## 13. Not tested yet

Tested on 22 December 2026: setup on a Windows 11 computer that already had Python and Chrome, the patient checks, the launcher, and a practice run of one patient on the live IHX site.

Watch these closely the first time and check the result yourself:

- **Version 14 (23 December) on the live IHX site.** Its checks for shared names and repeated claims were tested with made-up patients only.
- **Uploading documents on the live IHX site.** Live runs so far left this step out. It was tested on a copy of the page.
- **Reading an Aadhaar card with a real Gemini key.** Tested only with a stand-in.
- **Setup on a computer without Python or Chrome.**

Do the first real patients with someone who knows how to file a pre-auth by hand.

## 14. For developers

Python 3.10+ and [Playwright](https://playwright.dev/python/), attached over CDP (port 9222) to a separate Chrome profile.

| File | Purpose |
|---|---|
| `bot.py` | Main program: checks, patient menu, form filling |
| `data_source.py` | Reads patients from Excel or Yeshasvini's claim report |
| `case_checks.py` | Stops shared documents folders and claims filed twice |
| `test_case_checks.py` | Tests for `case_checks.py` and the claim report. No internet needed |
| `aadhaar_check.py` | Aadhaar checksum, name matching, Gemini card reading |
| `test_aadhaar.py` | Tests for the Aadhaar checks. No key or internet needed |
| `launcher.py` | Window with one tile per doctor |
| `diagnose.py` | Records the current IHX page so a broken step can be fixed |
| `config.yaml` | Settings |
| `doctors.yaml` | Doctors' names, registration numbers and mobiles |
| `_python.bat` | Finds the Python that setup installed |

**Options:** `run.bat` passes these on.

| Option | Meaning |
|---|---|
| `--pick` | Choose patients from a numbered list |
| `--only <URN>` | Run one patient |
| `--doctor <key>` | Run one doctor's patients, using the key in `doctors.yaml` |
| `--step` | Pause after every section |
| `--slow` | Slow clicks, and pause after every section |
| `--no-upload` | Leave out the documents step |
| `--check-only` | Run the checks without opening IHX |

**When IHX changes its page:** leave the page where the bot stopped and run `.venv\Scripts\python.exe diagnose.py` in a command window. It only reads the page, and saves `diagnose.txt`, `diagnose.png` and `diagnose_calendar.html`. For a pop-up that closes when you switch windows, add `15` for a 15-second countdown. These files can contain patient details, so don't share them outside the team.

**Safety rules to keep** (`bot.py`):
- The header button `submit-new-admission` is IHX's real submit button. Its label is "Next" until documents are uploaded, then "Submit".
- The Submit button in the documents pop-up **also files the claim**. `upload_documents` must stop before it.
- `IHX.NEVER` and `click_button` refuse Submit and Save to draft. `IHX.LOCK_JS` also blocks clicks on them inside the page while the bot is working, and is released when it's the person's turn.

**Never use v12 or older for a real run.** Those versions press the pop-up's Submit, so they file the claim before anyone has checked it.

**Using Yeshasvini's claim report as the patient list:** set `data_source: yeshasvini_report` and its `path` in `config.yaml`. The 16-digit Card Number is used for the search, and the 10-digit URN to check the member. The report has no Aadhaar, doctor or times. Set `doctor_name` under `defaults`, and the times under `yeshasvini_report`. The eye is read from the approval remarks, and the bot stops if it isn't there.

Rows that already have a claim are left out: paid, approved, pending, or with any status or pre-auth date filled in, including wording the bot doesn't know. Rejected and cancelled ones are listed by name; to file one again, add it to `patients.xlsx`. The bot never changes the report. What it submitted is kept in `submitted_claims.json` and left out next time.

**The Gemini key and git:** `gemini_key.txt` is tracked as a blank file so that new users can see where the key goes. After cloning, run `git update-index --skip-worktree gemini_key.txt` so that a filled-in key can't be committed.
