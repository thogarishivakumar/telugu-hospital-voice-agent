# Telugu voice agent for hospital appointments

A phone agent that answers in Telugu, books and reschedules hospital appointments, and keeps the appointment book in a Google Sheet.

Calls arrive over SIP through a Vobiz trunk, the conversation runs on Google's Gemini Live model, and the bookings land in a spreadsheet the front desk can open.

## What it does

A caller dials the hospital number. The agent picks up, greets them in Telangana-style Telugu and asks how it can help. From there it runs a normal front desk booking:

1. Patient name and age.
2. Phone number. If the call came in over SIP the number is already known, so the agent reads it back for confirmation instead of asking for it.
3. Department: General Medicine, Pediatrics, Cardiology, Orthopedics or Gynecology.
4. Preferred date and time, in whatever words the caller uses (today, tomorrow, day after tomorrow, a specific date).
5. Availability check against the sheet: the same patient already booked in that department that day, or another appointment within 30 minutes in the same department.
6. Read the details back, then write the row and read out the real booking reference.

It also reschedules. The caller gives a phone number and department, the agent finds their latest booking in that department, checks the new slot the same way, and moves it.

When the call is over the agent hangs up by deleting the LiveKit room.

Everything the agent says about the hospital (name, address, working hours, fee, department list) sits in the system prompt at the top of `agent.py`. That prompt is the file to edit to point the same agent at a different front desk.

## How it is built

- **LiveKit Agents 1.5** for the agent session, the tool calling loop and the SIP room handling.
- **Gemini Live** (`gemini-2.5-flash-native-audio-preview-12-2025`, voice Aoede) through `livekit-plugins-google`. It is a native audio model, so speech goes in and comes out of one model. There is no separate speech to text and text to speech pair, which keeps the turn around short.
- **Vobiz SIP trunk** registered with LiveKit for the phone leg. `sip_helper.py` creates the trunk and starts outbound calls.
- **Google Sheets** as the booking store, through the Sheets API with a user OAuth token. `google_sheets_helper.py` owns the sheet.

| File | Role |
| --- | --- |
| `agent.py` | System prompt, the agent class, five tools (`get_current_date_time`, `check_availability`, `book_appointment`, `reschedule_appointment`, `end_call`), the LiveKit entrypoint and phone number detection |
| `google_sheets_helper.py` | Slot checks, appending a booking, rescheduling a row, one time OAuth setup and sheet creation |
| `sip_helper.py` | `setup-trunk` and `call` subcommands for the Vobiz trunk |
| `requirements.txt` | Dependencies |

### Details worth a look

**The caller's number.** The entrypoint reads `sip.phoneNumber` from the SIP participant attributes, strips the `sip_` prefix, and appends it to the instructions so the agent can read it back for confirmation. If the SIP participant joins after the session has started, a `participant_connected` handler updates the instructions mid call.

**Dates come from a tool, not from the model.** The prompt requires a `get_current_date_time` call before any availability or booking step. The tool returns the date, weekday and time in IST, so a relative word like "repu" (tomorrow) resolves against a real clock. The prompt also tells the agent that Sundays are closed and to offer Monday instead.

**Booking references come from the code.** The prompt forbids the model from making up a reference. It has to call `book_appointment`, the row is written first, and the reference held in the sheet is the one the agent reads back to the caller.

**Slot rules.** Same phone, same department, same date counts as a duplicate. Anything within 30 minutes in the same department counts as a collision. Both are checked before a write, and the reschedule path re-checks while ignoring the caller's own row.

## Status

The booking and rescheduling flows work end to end: a real call, a Telugu conversation, and rows written to a live sheet. It has been used for test calls, not in production.

What I would fix before putting it in front of real patients, roughly in the order it would bite:

- **No real schedule model.** Slots are a 30 minute spacing rule against a flat sheet. There are no per doctor calendars and no capacity per hour. Working hours live only in the prompt, so the code will book 9pm if the model asks for it.
- **Rescheduling picks one row.** It matches on phone number plus department and takes the most recent match, so a patient with two bookings in the same department reschedules the later one.
- **References are not unique.** They are random four digit numbers with no collision check.
- **Hardcoded sheet shape.** Sheet name `Sheet1`, columns A to I, header in row 1.
- **OAuth is interactive and local.** `flow.run_local_server` needs a browser on the machine that runs setup, and `token.json` has to stay on that machine.
- **No tests, no CI, no container.** The sheet helpers are plain functions against the Sheets service, so a mocked service is the obvious first test.
- **Telugu quality is by ear.** The dialect instructions were tuned by listening to calls, not measured on a set of transcripts. The model handles English words like "appointment" inside Telugu speech, but that has not been evaluated.
- **Preview model.** The Gemini native audio model string is a preview name and will need updating.
- **No recording in this repo.** There is no call audio and no patient data here.

## Requirements

- Python 3.10 or newer (required by `livekit-agents`).
- A LiveKit project: `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`.
- A Google API key for Gemini: `GOOGLE_API_KEY`.
- A Vobiz SIP account: domain, username, password and a phone number.
- A Google Cloud project with the Sheets API enabled, an OAuth client of type Desktop app, and a Google account to own the sheet.

## Setup

1. Install the dependencies:

   ```bash
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. Create the environment file and fill in the LiveKit, Google and Vobiz values:

   ```bash
   cp .env.example .env
   ```

3. Set up Google Sheets. Download the OAuth client JSON from Google Cloud Console and put it in this folder (any file named `client_secret_*.json` is picked up, or set `GOOGLE_CLIENT_SECRET_FILE`). Then:

   ```bash
   python google_sheets_helper.py setup-auth
   ```

   This runs the consent flow in your browser, writes `token.json`, creates a spreadsheet with the header row, and appends `GOOGLE_SPREADSHEET_ID` to `.env`. If you already have a sheet with the same columns, set that variable yourself.

4. Register the SIP trunk:

   ```bash
   python sip_helper.py setup-trunk
   ```

   It prints the trunk ID. Put it in `.env` as `VOBIZ_SIP_TRUNK_ID`.

5. Run the agent:

   ```bash
   python agent.py dev
   ```

   On newer LiveKit CLI releases the same thing is `lk agent dev`.

6. Place a call through the trunk:

   ```bash
   python sip_helper.py call --to +91XXXXXXXXXX
   ```

   That dispatches the agent into a room and dials the number.

### Hearing it without a phone number

LiveKit's CLI can run the agent in console mode, which talks to you in the terminal over your own microphone instead of through a room:

```bash
python agent.py console
```

The conversation works, but the booking tools still hit the real sheet, so finish step 3 first. On newer LiveKit CLI releases this is `lk agent console`.

## Sheet layout

`Sheet1`, header in row 1, one row per booking:

| Booking Ref | Name | Age | Phone Number | Department | Appointment Date | Appointment Time | Purpose of Visit | Booking Timestamp |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |

The timestamp column doubles as a "rescheduled on" note when a row is moved.

## Notes

- `.env`, `token.json`, `client_secret*.json` and `__pycache__` are gitignored. They hold live credentials and a refresh token for the sheet, and none of that belongs in a repository.
- The agent name `telugu-hospital-agent` appears in both `agent.py` and the dispatch call in `sip_helper.py`. Rename both together.
