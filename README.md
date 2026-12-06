# Student Agenda

StudentAgenda reads an image or PDF timetable, checks its events against your calendar and asks which ones to add. In the browser you can also enter a timed event manually or reschedule a booking from the week view. The command line supports plain-language changes. Both interfaces name conflicting events and let you choose a free time.

## Open the browser planner

**Upgrading an existing GUI.** Press Ctrl+C in its terminal. From the extracted `StudentAgenda` folder, copy the updated `agenda` folder (including `static`), `tests` and `README.md` into the folder containing your existing `main.py`. Allow the matching code files to be replaced. Keep `.env`, `credentials.json`, `.state`, `.venv` and any screenshots or edits in `docs`. The dependencies and credential settings are unchanged. The updated reports are in the downloaded `docs` folder. Merge any personal edits before replacing your local reports.

Start the planner from that folder in PowerShell. Press Ctrl+F5 in the browser to refresh an old tab.

```powershell
.\.venv\Scripts\python.exe main.py gui
```

Your browser opens at `http://127.0.0.1:8765`. Keep the terminal open while using the planner. On macOS or Linux, use `python main.py gui` from the activated environment. For a first installation, follow sections 1–3 below. If upgrading a CLI-only copy, also update `main.py`, `package_submission.py` and `requirements.txt` and install the requirements.

| In the planner | What to do |
|---|---|
| Upload a timetable | Set the reference week for undated classes. Drop a PDF, PNG, JPEG or WebP into **Upload timetable** and click **Review timetable**. The reader accepts up to 24 MiB and 12 PDF pages. Dated rows focus the planner on the week containing the most events. Each row keeps its own date. |
| Check a grid | **Check timetable** opens for estimated times or unresolved rows. For an image, use **View image** and **Zoom in** to compare the cards. Click **Edit** to correct a row, tick it if it was unresolved, or use **Add missing event**. Untick modules you do not attend. **Check selected events** runs availability checks. No booking is made at this step. |
| Save an import | Clear, printed rows go straight to **Review events**. You can still use **Edit extracted events**. Expand **Timetable source** to see the source fragment. Choose the available rows and any alternative times, then click **Add … to calendar**. |
| Enter an event | Select **Manual event**. Enter a title, date, start, end and optional location. Select **Check availability** and confirm the reviewed time. For an overnight event, tick **Ends on another date**. Typed events use the calendar directly and require no model call. |
| Resolve an overlap | The review names each blocking event and shows its interval in the displayed time zone. **Skip this event** is selected initially. Choose a dated free interval to shift the proposed event. Then press the add or move button to confirm. Confirming a new event leaves the event that caused the clash in place. |
| Reschedule a booking | Under **This week**, click **Reschedule** on the exact timed occurrence. Set its new date and times, check availability, then select **Confirm move**. This updates that occurrence and preserves its calendar ID. Use the command-line `change` command below for a natural-language request. |
| Check the result | The receipt reports what happened per event. Successful Google writes include a link when supplied by Google. The week refreshes after saving. **Review again** reopens the timetable editor with your edits preserved. |
| Remove app bookings | Under **This week**, choose **Fresh start**. Review events starting in the displayed week or select **All dates on this calendar**. Check the names, times, calendar and count. **Cancel** has no effect. **Delete … events** removes the listed bookings and reports any entries it could not remove. |

### Working with KU Loket

A KU Loket week can start on Sunday. For the grid dated **6–12 December 2026**, set **Week of** to **7 December 2026**. The planner displays Monday through Sunday. Its dates follow the printed day headers, including the previous Sunday if classes occur then. Keep the date range, column labels, left hour scale and full height of each event visible when taking a screenshot.

If two cards share a day and start time, choose the correct module in the editor. To see why both cannot be booked unchanged, check both and inspect the named conflict. The other module will stay skipped unless you choose a different time. **Edit extracted events** lets you change which card you keep. For a cropped start or end, look up the time on the course page before ticking that row. A clipped room or lecturer name can remain an optional note.

### What Fresh start removes

The button works on the configured Google calendar or SQLite database. It includes timetable imports and manually created StudentAgenda bookings, including new bookings later shifted or rescheduled. It never clears the calendar itself. It excludes invitations, events with guests, recurring events and all-day entries. Selecting **All dates** also finds past and future app bookings outside the displayed week.

New Google bookings carry private fields for the original import key and the saved record ID. Earlier versions had no such fields. An untagged entry is eligible only when its full ID matches the key computed from its normalised title and both UTC times. Earlier moved or renamed entries may be missing. Review those individually in Google Calendar. Moving an unrelated event with StudentAgenda does not mark it as an app creation.

Confirmation applies to the exact preview for ten minutes. Each event is checked again. The Google adapter sends its reviewed ETag on delete. If the event has changed or cannot be verified, inspect the outcome before retrying. Deletion is per event and the app has no undo. The same timetable can be imported again. Fresh start uses no model calls. [Private event properties](https://developers.google.com/workspace/calendar/api/guides/extended-properties) · [Version checks](https://developers.google.com/workspace/calendar/api/guides/version-resources)

**Try the GUI without credentials.** Run `python main.py gui --demo`. It opens an empty temporary calendar for the week of 7 December 2026. Click **Use sample timetable**, then **Add 5 events to calendar**. Enter a manual *Lab session* on Monday 7 December from 10:00 to 11:00. Machine Learning occupies 09:00–11:00. Select 11:00–12:00 and confirm. The lab appears immediately after the lecture. This demo recognises the bundled PNG and PDF and accepts arbitrary manual events. Live mode uses your configured Azure or OpenAI model for your own timetables.

The local server listens on the loopback address. Each installation uses its configured calendar and Desktop OAuth identity. `--port 8766` selects another local port and `--no-browser` prints the address for you to open. The [technical report](docs/Technical_Report.pdf) and [editable Word copy](docs/Technical_Report.docx) include the architecture and a browser conflict walkthrough.

## 1. Install and run the offline demo

Extract the ZIP. In VS Code, open the **StudentAgenda** folder containing `main.py`. Open a terminal in that folder. Use Python 3.12 (the tested version) or 3.11.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py demo
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

**macOS or Linux**

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py demo
[ -f .env ] || cp .env.example .env
```

The final `PASS` in the demo means five events were created, the conflict was detected, the original soccer event was moved and all five events were recognised on re-import. The demo uses prerecorded model replies and an in-memory SQLite calendar. It requires no API keys. The source file is still rendered, the real SDK handles tools and handoffs, and the planner executes its normal code.

The remaining commands use `python` for readability. On Windows, run `.\.venv\Scripts\Activate.ps1` first, or substitute `.\.venv\Scripts\python.exe` for `python` in every command. The full executable path also works when PowerShell blocks activation. In VS Code use **Python: Select Interpreter** and choose this project's `.venv`.

## 2. Connect the vision model

Open the new `.env` beside `main.py`. Choose one provider. The deployment needs image input, structured JSON outputs and Chat Completions function calling. The program sends the timetable pages to the selected provider. It retrieves calendar entries to match a change and may send relevant event titles and times to the model during planning. SDK tracing is disabled.

**Azure OpenAI used in class**

1. Use the key and resource endpoint supplied for the course. If you have portal access, the key and endpoint appear under **Keys and Endpoint**, and the deployment name appears under **Deployments**. Azure selects a model using the deployment name on that resource. [Azure endpoint and model selection](https://learn.microsoft.com/en-us/azure/developer/ai/how-to/switching-endpoints)
2. The shared class template gives `gpt-4o` as an example. The Lecture 1 vision example explicitly passes `gpt-5.6-luna`, and Lecture 2 reads `OPENAI_DEPLOYMENT_NAME` with Luna as its fallback. Use the deployment your lecturer enabled. For the Luna exercise, copy these settings and fill in the real key and resource root.

```dotenv
MODEL_PROVIDER=azure
AZURE_OPENAI_ENDPOINT=https://YOUR-RESOURCE.openai.azure.com/
AZURE_OPENAI_API_KEY=YOUR-COURSE-KEY
OPENAI_DEPLOYMENT_NAME=gpt-5.6-luna
OPENAI_VERSION_NAME=
```

Lecture 2 explicitly constructs its client with `api_version="v1"`, even though the class environment template lists `2024-12-01-preview`. In this project an empty `OPENAI_VERSION_NAME` selects Azure v1. If the course resource requires the dated route, set `OPENAI_VERSION_NAME=2024-12-01-preview`. Both routes use the same `OPENAI_DEPLOYMENT_NAME`. For the endpoint, use the resource root or the base ending in `/openai/v1/`. If the exercise URL ends in `/openai/v1/responses`, remove the final `responses` component. [Azure API version guide](https://learn.microsoft.com/en-us/azure/foundry/openai/api-version-lifecycle)

You may keep `OPENAI_MODEL_NAME` in a shared class environment. This project reads `OPENAI_DEPLOYMENT_NAME` on Azure. The separate variable `OPENAI_MODEL` is read only for `MODEL_PROVIDER=openai`. All five live agents share the chosen deployment. The first check below tests the actual vision connection using your key.

**Standard OpenAI API option**

Set `MODEL_PROVIDER=openai`, fill `OPENAI_API_KEY` with a key from your API project and set `OPENAI_MODEL=gpt-4.1-mini` or another compatible model you can access. The project needs API quota. Azure fields can stay empty on this route. [API keys](https://platform.openai.com/api-keys) · [Model capabilities](https://developers.openai.com/api/docs/models/gpt-4.1-mini)

**Verify the model before connecting Google**

```bash
python main.py evaluate
```

This sends the PNG and both PDF pages to your selected model. For each format, the command compares predicted event intervals and rooms with `examples/expected.json`. It prints precision, recall and mismatched rows. A perfect match for a format is five correct intervals and five correct rooms. These are targets. Your output is the measurement. The evaluation makes no calendar calls. To exercise the full workflow using a real model before setting up Google, set `CALENDAR_BACKEND=sqlite`. The local calendar persists in `.state/agenda.sqlite3`.

## 3. Connect Google Calendar

1. Create or select a Google Cloud project and enable **Google Calendar API**. [Enable Calendar API](https://console.cloud.google.com/apis/library/calendar-json.googleapis.com)
2. In **Google Auth Platform → Branding**, set the application name, support email and developer contact. For a personal account select **External** in **Audience**. Keep the app in testing and add the same Google account you will sign in with under **Test users**. Under **Data Access**, add the event scope `https://www.googleapis.com/auth/calendar.events` if the console requests declared scopes. [Consent and test users](https://developers.google.com/workspace/guides/configure-oauth-consent)
3. Under **Clients → Create client**, choose **Desktop app**. Download its JSON, save it next to `main.py` as `credentials.json`, and set `GOOGLE_OAUTH_FILE=credentials.json`. If you already have the two Desktop credentials from class, leave `GOOGLE_OAUTH_FILE` empty and fill `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` instead. [Google Python quickstart](https://developers.google.com/workspace/calendar/api/quickstart/python)
4. To use a separate calendar for demonstrations, open the Google Calendar web app. Beside **Other calendars**, select **+ → Create new calendar**. Name it **Student Agenda Demo**. Open its **Settings and sharing → Integrate calendar** and copy **Calendar ID**. In `.env` set `CALENDAR_BACKEND=google`, paste that ID into `GOOGLE_CALENDAR_ID`, and keep `TIMEZONE=Europe/Brussels` for the example. The value `primary` targets your main calendar. [Create a calendar](https://support.google.com/calendar/answer/37095)
5. Run this read-only command. The first Google command opens a browser. Sign in with the test user and grant calendar event access. A successful empty result is expected on a new calendar. Later runs reuse `.state/google-token.json`.

```bash
python main.py list --week 2026-12-07
```

## 4. Live walkthrough for the assignment

Use an empty demo calendar and the week beginning **Monday 7 December 2026** so the example is repeatable. All times below are Brussels local time.

| Step | Command or action | What to observe |
|---|---|---|
| 1. Read and import | `python main.py import examples/timetable.pdf --week 2026-12-07` | Compare the dated rows and rooms with the PDF. Enter `all` when the five rows are correct, or type selected READY row numbers. Each successful Google insert prints a link and event ID. |
| 2. Request a change | `python main.py change "Move soccer practice from Wednesday to Tuesday." --week 2026-12-07` | The inferred target is Tue 18:30–19:30. Industrial AI Lab occupies 18:00–20:00. The activity log shows the transfer to the Resolution agent. |
| 3. Choose a slot | At the prompts, enter `1`, then `y`, if option 1 is Tue 20:00–21:00. | On an otherwise empty demo calendar the first option starts at 20:00. The calendar receipt shows the same ID as Wednesday's original. |
| 4. Verify the result | `python main.py list --week 2026-12-07` | Open the event link from step 3 in Google Calendar. Practice is on Tuesday, its room and duration are preserved, and the lab retains its original time. |
| 5. Re-import | `python main.py import examples/timetable.png --week 2026-12-07 --preview` | For matching extracted rows, the program reports five duplicates. The soccer row shows its current Tuesday time. |

Append `--preview` to either mutation command for a read-only rehearsal. For another example try `python main.py change "Move Project clinic on Thursday to 16:00." --week 2026-12-07 --preview`. An incomplete request can trigger a clarification in the terminal. Several matching occurrences produce a numbered choice. Enter at an approval prompt cancels the change.

## 5. Reproduce the checks and package your work

```bash
python -m unittest discover -s tests -v
```

The test suite uses local fixtures and the installed client libraries. Google request tests intercept HTTP at the transport boundary. They cover real request construction, conditional patches and deletes, and pagination. [Recorded offline demonstration](docs/offline_demo.txt)

### Put your college timetable example in the report

Page 5 shows a browser run with the offline sample. Pages 6 and 7 contain four **individual, replaceable pictures** for your own example. Run `python main.py gui` with your configured Google calendar. Check the calendar name at the top. With `GOOGLE_CALENDAR_ID=primary`, confirmed entries go to your main calendar.

| Picture | What to capture |
|---|---|
| 1. College timetable | In KU Leuven’s timetable, choose a week with a lecture you will use for the conflict. Save a readable screenshot containing the date, lecture title, time and room if shown. |
| 2. Lecture review | In StudentAgenda set **Week of** to that week. Drop the saved screenshot, click **Review timetable** and compare the extracted rows with the original. If **Check timetable** opens, verify both time boundaries and click **Check selected events**. Capture the checked lecture and its details before clicking **Add … to calendar**. |
| 3. Lab conflict | Once the lecture is on the calendar, choose **Manual event** and give the lab a different title. For the December example, verify the neural-networks lecture, then request Tuesday 8 December 13:30–14:30 and click **Check availability**. Select a suggested slot. Capture the named lecture, both times and the selected alternative before confirming. |
| 4. Calendar result | Confirm the lab, then open Google Calendar. Capture both bookings with their dates and times visible. Use the day view if the events are on the same date. |

In Word, open `docs/Technical_Report.docx`. Select the grey picture in each slot and paste a cropped screenshot, or right-click it and choose **Change Picture → From a File**. Keep the picture **In Line with Text** and retain its aspect ratio. Each slot fits a picture up to about 16 cm wide and 8.5 cm high. The hints disappear with the placeholder pictures. Crop out unrelated bookings and account details.

Choosing a slot for the proposed lab creates a new event. To demonstrate editing an already saved occurrence, use **Reschedule** on a booking or run the soccer change in section 4. Compare the original and moved event IDs. You can store the actual model name, extraction scores and observations in `docs/live_results.txt`.

Save the Word file, export it to `docs/Technical_Report.pdf` and check the page breaks. Rebuild the submission ZIP from this folder to include both completed reports.

```bash
python package_submission.py My_Student_Agenda.zip
```

The packaging script includes the source, tests, browser assets, examples, labelled rows, documentation and optional live observations. The output name must be new. Credentials, token files, the local calendar database and the virtual environment stay on the computer. Use the resulting single ZIP for submission.

## Scope and troubleshooting

| Situation | What to do |
|---|---|
| `No module named 'agents'` | Use the same interpreter for installation and execution. Run `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` on Windows. The distribution is named `openai-agents` and its Python import is `agents`. |
| Model 401, 404 or 429 | Check the selected provider, key, resource root, exact deployment name and quota. A 400 about tools or structured output calls for a compatible deployment and API version. Run `evaluate` first to isolate the model connection. |
| Google access blocked, disabled API or insufficient permission | Check project selection, Calendar API status, consent test user, Desktop client type, selected Google account and calendar write access. A read-only scope from another project may require fresh consent. |
| Wrong Google user or old consent | Close the app, remove only this project's `.state/google-token.json`, then run `list` to sign in again. |
| Empty search or unclear original | `list --week` shows the selected calendar. Copy distinctive title words, supply the original date, and retry. A change searches the selected week unless it includes a specific source date. |
| Undated grid or odd/even weeks | Supply the intended Monday via `--week`. Each applicable weekday creates one occurrence in that week. Explicit printed dates take precedence. The CLI withholds unresolved rows and grid estimates. Use `main.py gui` to check them. Use a manual event for an overnight booking. |
| An imported class overlaps another event | Earlier ready rows reserve their proposed intervals. Choose one displayed alternative for a conflicting row or skip it. The CLI accepts `2.1` for row 2, option 1, and `all` selects only clear rows. |
| No alternative fits | The search tests 15-minute starts from 08:00 to 22:00 and keeps the full duration. If the requested day is full, the GUI checks each of the next six dates until a day fits. The CLI searches the requested day. You can also choose another date manually. The selected calendar and the ready rows in the same import supply the busy intervals. |
| Network interruption during a batch | Read the per-row receipts and use `list` to inspect the calendar. Each accepted row has its own outcome. A same-source import can be run again. |

## Code walkthrough

**Follow a timetable import.** In `main.py`, `import_file()` calls the vision agent. The reader returns one `VisualPage` per page. Each valid row becomes a `Proposal` with its source and proposed time. The Availability agent calls Python to check the calendar. The Calendar agent presents the result. Typing `all` or a row number approves a selection. The program then checks availability again and writes the chosen rows.

**Follow one move.** For “Move soccer practice from Wednesday to Tuesday,” the Change agent supplies a `MoveRequest` through the SDK handoff named `stage_move`. Python looks up the original event. Tuesday 18:30–19:30 overlaps the lab, which ends at 20:00. The Resolution agent obtains free times. When the student confirms 20:00–21:00, the Google adapter patches the original event ID.

### Files and their functions

| Python file | What its functions do |
|---|---|
| `main.py` | `main` loads the environment and starts the async program. `parser` defines the commands and `run` dispatches them. `calendar_for` opens Google or SQLite. `import_file` invokes the reader, `review_and_apply` runs agent review and human approval, and `list_week` displays stored events. `demo` runs the example and `demo_answers` supplies its scripted choices. |
| `agenda/vision.py` | `images` renders one PDF page at a time or opens a screenshot. `jpeg_url` encodes the pixels for the API. `read_drafts` calls the reader. `uncertainty` separates notes from blockers, `read_day` resolves day headers and `page_drafts` keeps partial cards for editing. `Draft.proposal` validates selected fields. `validated`, `convert` and `extract` supply CLI rows and notes. |
| `agenda/grid.py` | `runs` groups neighbouring pixels. `geometry` looks for a regular dark grid and narrow blue borders. `grid_hint` expresses their positions relative to a visible line in quarter steps. The reader must verify the axes and labels. Other layouts use the image alone. |
| `agenda/workflow.py` | `required` checks configuration. `live_model` connects the selected model and `configure_sdk` disables remote tracing. `Workflow.__init__` builds the four planning agents and their handoffs. `Workflow.run` executes them and records tools and transfers. The fifth agent, the Timetable reader, is created in `vision.read_drafts`. |
| `agenda/workflow.py` tools | `change_instructions` gives the Change agent its date context. `ask_for_details` requests clarification. `receive_move` receives a typed handoff and asks the planner to match the event. `inspect_conflicts` checks overlaps. `find_free_times` requests alternatives. `calendar_action` prepares a review or commits the locally approved selection. |
| `agenda/domain.py` | Shared types represent extracted rows, existing events, proposed changes, review results and receipts. `Session` holds the current run. `Slot.overlaps` compares intervals, `at` shifts a slot keeping its duration, `same_occurrence` compares title and time, and `import_id` derives a repeatable ID from the original occurrence. |
| `agenda/planning.py` | `prepare_move` locates the original event and calculates its proposed time. `classify` checks one proposal for a duplicate, clash, unchanged time or external edit. `inspect` checks the batch, including clashes between proposed rows. `find_slots` ranks up to three free alternatives. `reviewed_selection` checks the chosen row and option numbers against the review and rejects selections that overlap. `commit` rechecks and writes approved rows. `error_text` formats failures. |
| `agenda/calendars.py` | `credentials` handles Google OAuth and token refresh. `GoogleCalendar.connect` opens the client. Both calendar backends implement `get` (one ID), `between` (a time window), `insert` (new occurrence) and `move` (change times on the same ID). `imported` finds an original source after a shift or reimport. `owned_entries` builds the deletion list and `delete_owned` checks ownership and version before removal. |
| `agenda/terminal.py` | `choose_event` asks which occurrence the student meant. `print_trace` shows SDK activity. `show_review` displays the proposed rows, clashes and options. `approve` records the student's selection. `show_receipts` prints actual write outcomes, IDs and available links. |
| `agenda/web.py` | `serve_gui` starts the local server. `create_app` connects browser requests to `BrowserPlanner`. Its `week` method reads the calendar, `focus_week` follows the dates, `timetable` and `check_rows` prepare and validate editable drafts, `manual` validates typed entries and selected bookings, and `apply` rechecks and saves the chosen rows. `_keep` stores a save review for 30 minutes. `fresh_preview` and `fresh_confirm` enforce a separate single-use deletion preview. `slot_data` formats local dates and times. |
| `agenda/static/` | `index.html` supplies the forms and week view. `style.css` adapts them to desktop and phone widths. In `app.js`, `loadWeek` shows bookings, `reviewInput` submits the file or form, `showDrafts` displays editable events, `showReview` displays choices and `showResults` shows receipts. `previewRemoval` refreshes the deletion list when its scope changes. |
| `agenda/evaluation.py` | `evaluate` runs the model on the sample PNG and PDF, compares predictions with the labelled events, and reports interval precision, recall and room matches. It only needs model access. |
| `agenda/replay.py` | `fingerprint` identifies a known sample page. `ReplayTransport` loads labelled fixtures, supplies a fixed move via `move_call`, and returns a scripted model reply in `__call__`. `replay_model` connects the real SDK to this local responder for the offline demo. |
| `agenda/__init__.py` | Marks the directory as a Python package. It contains a package description. |
| `package_submission.py` | Its `main` builds the submission ZIP from an explicit list of deliverables, leaving local credentials and calendar state on the computer. |

### Three lines worth recognising

- `result = await Runner.run(reader, input=message, max_turns=2)` sends a page to the visual reader and waits for the result. The message contains the actual page pixels in an `input_image` entry.
- `return self.start < other.end and other.start < self.end` is the overlap rule. An event starting at 20:00 fits immediately after a lab ending at 20:00.
- `request = self.events.patch(calendarId=self.id, eventId=event_id, body=self._times(slot))` changes the original Google booking. The following line puts its reviewed version into the `If-Match` header to detect an intervening edit.

A function decorated with `@function_tool` lets the current agent call Python. An SDK `handoff(...)` transfers control to another agent. In the sample move the Availability agent calls a tool to check the lab, then hands control to the Resolution agent to look for a free hour.

<details>
<summary>Small helpers and the test files</summary>

| File | Remaining helpers and tests |
|---|---|
| `domain.py` | `words` normalises a title for matching. `iso_day` parses a date. `wall` converts a local clock time to a UTC instant and flags missing or repeated DST times. `week_window` gives the Monday-to-Monday bounds. `when` formats times for display. `Slot.__post_init__` checks the interval. `Proposal.at_slot` retains the source identity when the user chooses an alternative. `Proposal.id` returns that stable ID, and `Session.needs_slots` detects a conflicting proposal. |
| `calendars.py` | The SQLite constructor opens the database and creates the table. `_read` converts a row into an event, `_check_free` checks the slot during a transaction, and `close` releases the database. The Google constructor retains the service and calendar ID. `_event` converts API data into an event, its inner `stamp` converts the endpoints, and `_times` builds Google's request fields. |
| `main.py` | The nested `respond` supplies a single demo answer. `session` starts each part of the demo with fresh planning state on the same calendar. `select_match` handles multiple source events for live changes or previews. |
| `tests/test_agenda.py` | `slot`, `setUp`, `agenda` and `run_rows` build fixtures. The tests cover overlapping and adjacent times, duplicate imports, cancellation, approval, concurrent edits, ambiguous titles, time-only moves, unavailable alternatives, retries, week rules, invalid rows and DST. Small fake write functions reproduce a timeout or an interrupted batch. |
| `tests/test_google.py` | `Transport.request` records requests and returns prepared HTTP replies. Three tests check Google insert/conditional patch, paginated events and all-day/free/declined handling, and the 404, 409 and 412 responses. |
| `tests/test_google_flow.py` | `CalendarWire.request` and `reply` emulate a calendar service over HTTP. The end-to-end test imports the PDF, detects the clash, patches the same ID and recognises the PNG re-import. Its `new` helper starts a fresh planning session. |
| `tests/test_grid_and_reset.py` | Tests dark grids, Sunday-first dates, partial rows, confirmation, event ownership, changed versions, pagination, interrupted deletion, database migration and reimport after deletion. It uses synthetic images and calendar replies. |
| `tests/test_web.py` | Exercises routes using the UI request format, real SDK replay and the Google HTTP fixture. Checks named clashes, individual approval, duplicate prevention, stale or concurrent requests, later-day suggestions, invalid files and original-ID moves. |
| `tests/test_sdk.py` | `setUp` configures the SDK. Three integration tests check the handoff sequence, both image layouts and their scores, and a clarification followed by a successful move. The nested `clarify_or_stage` supplies the model's two responses in that last test. |

</details>

The project follows §§3.1–3.3 of the **Individual Assignment – Agentic AI – element61**. Lecture 1 covers image extraction and Google OAuth. Lecture 2 covers SDK tools, agent collaboration and conflict checking. [SDK handoffs](https://openai.github.io/openai-agents-python/handoffs/) · [Calendar list](https://developers.google.com/workspace/calendar/api/v3/reference/events/list) · [Conditional changes](https://developers.google.com/workspace/calendar/api/guides/version-resources)
