# Smart Patient Management System

KHIMS Hospital outpatient operations and journey analytics. Single-site academic MVP. All fixtures and study metrics are synthetic. Use invented data only.

## Run locally

Use Python 3.12 on Linux with timezone data. From the repository root run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python db.py
.venv/bin/python seed.py
.venv/bin/python -m flask --app app run
```

Open the Flask address printed in the terminal (port 5000). For a WSGI demonstration use `.venv/bin/waitress-serve --listen=127.0.0.1:8080 app:app`. Keep the demonstration private.

| Username | Scope |
| --- | --- |
| admin | All modules, staff and doctor creation, activation, scheduling, exit corrections, audit |
| receptionist | Registration, family search, queue and follow-ups |
| nurse | Queue, follow-ups and vitals |
| doctor | Queue, consultations, clinical summaries and follow-ups |

Default synthetic password for all four accounts is `KhimsDemo!42`. Set DEMO_PASSWORD **before first migration** to replace the initial password. Existing hashes are preserved. DATABASE defaults to demo.db. SECRET_KEY defaults to a random per-process signing key, so restart signs users out. Supply a long random persistent value from a secure environment for multiple processes. HTTPS=1 enables secure cookies behind TLS. No dotenv loading or hospital credentials required.

## Demonstration

1. Sign in as admin for the full walkthrough or alternate the roles above. OP Dashboard shows today's counts, doctor workload and live queue. OP Addition accepts a new patient or finds the synthetic family at **9876543210**. Expand Ramesh Kumar for prior Dr. Srinivas instructions. Select a record to issue today's token. The same patient can register once per local date.
2. In Patient Journey use the row buttons for routine actions. Use Update for hall changes, doctor assignment and status corrections. Mark vitals completed timestamps an assessment already performed. Nurses can add the measurements before consultation starts. Reinsert restores the original token position. A different follow-up allocation needs a reason. Log issue records only observed incidents. Leave unknown minutes blank. Scroll wide tables sideways on phones.
3. Open the patient in Nurse Dashboard. Enter BP as 120/80, height in cm, weight in kg, Celsius and oxygen percentage. Save to timestamp vitals and compute BMI. Review earlier tests in Follow-up Management.
4. Choose a doctor on Doctor Dashboard and start consultation. Starting the next patient with the same doctor infers the prior exit. Complete consultation records a known exit from either Patient Journey or Doctor Dashboard. Admin can correct exits for today's records with a reason. For a premature closure, select In Consultation under Update and give a reason. A later or active consultation with that doctor blocks reopening. Save instructions appends required assessments and comma-separated investigations. Summary and report fields replace earlier text for this consultation.
5. Analytics filters by local registration date and groups incidents by incident date. Seven-day windows end on the selected date and preceding weekly boundaries. Waiting includes away and missed patients without a check-in. Wait spans registration to actual start. Complete pairs alone contribute to each average. Recorded and inferred durations are separate. Direct handling uses only reported minutes, including zero, and is never added to patient wait. Settings controls doctors, hours, staff and the latest 100 audit entries.

## Architecture and verification

Flask routes in app.py render Jinja templates with local CSS and JavaScript. This keeps deployment to one Python service without a frontend build chain. SQLite provides relational constraints and serialized writes for small demos. db.py applies schema.sql once using PRAGMA user_version 1 and initializes accounts and doctors. seed.py populates an empty local day and skips days already containing visits. Run it again on a fresh day for demo records. Use a different DATABASE path for a fresh dataset. Times are Unix seconds with Asia/Kolkata display by default. Set timezone before use since changing it does not rewrite existing visit dates.

operations.py schedules by token across available doctors. Unassigned visits use the earliest projected slot without binding a doctor. Each lane uses the last 15 positive recorded durations once at least three exist, otherwise the configured five minutes. Starts during lunch or outside hours shift to reopening. An overdue active visit can project an immediate call. Estimates ignore assessment duration. Saves notify other tabs in the same browser. Visible dashboards also refresh every 30 seconds while idle. Active dialogs and focused forms defer refreshes. metrics.py computes stage samples and trends. admin.py handles configuration.

```sh
.venv/bin/python -m unittest -v
.venv/bin/python build.py
```

The tests use temporary databases. The build checks template compilation and packages source and assets in dist/khims.zip without data or secrets. Extract into a separate directory and repeat installation, database initialization and Waitress startup above.

## Integration and limits

hrms.py implements PatientService, AppointmentService and DoctorService against local tables. Replace the adapter with authenticated calls and a synchronized local visit/doctor projection for queue operations. Obtain KHIMS API documentation, sandbox access, authentication and scopes, patient and doctor identifier mappings, specialty and availability semantics, appointment write/idempotency rules, reports, investigation completion states, timeouts and reconciliation procedures. Configure future HRMS_BASE_URL and HRMS_API_TOKEN through server environment bindings only when implemented. There is no live connection.

This is a synthetic teaching application. The staff doctor role covers all lanes. Matching uses exact specialty and availability with previous-doctor preference. Clinical suitability requires human review. The last completed visit supplies pending instructions without laboratory result reconciliation. The operational board resets by local date, so close open consultations before day end to avoid overnight inference. Report references are text only. Before a pilot, add individual provider restrictions, login throttling, session revocation, TLS, encrypted storage, backups, audit retention, concurrent-load validation, reviewed migrations to a production database, hospital privacy and clinical review. No compliance certification is implied.

## Run on Windows with VS Code

Install Git, Python 3.12, and the Python extension for VS Code. Clone the private repository using your GitHub account, then open the folder in VS Code. Run these commands in a PowerShell terminal.

```powershell
git clone https://github.com/sravanvenkata/major-project.git
cd major-project
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt tzdata
.\.venv\Scripts\python.exe db.py
.\.venv\Scripts\python.exe seed.py
.\.venv\Scripts\python.exe -m flask --app app run
```

Open http://127.0.0.1:5000 and use the demonstration credentials above. The `tzdata` package supplies the Asia/Kolkata time zone on Windows. In VS Code, use **Python: Select Interpreter** and choose `.venv\Scripts\python.exe`. To run the tests, stop the server with Ctrl+C and run `.\.venv\Scripts\python.exe -m unittest -v`.
