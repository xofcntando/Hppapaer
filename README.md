# CareLedger - paperless hospital records

Digital replacement for hospital paper forms.

## Deploy on Render
1. Push this folder to a GitHub repo.
2. Render dashboard > New > Blueprint > select the repo (reads `render.yaml`).
3. Set `ADMIN_EMAIL` and `ORG_NAME`; read the generated `ADMIN_PASSWORD` under the web service's Environment tab.
4. Sign in, create users under Admin > Users, then change/remove the bootstrap admin password env var.

## Run locally
    uv run --with-requirements requirements.txt flask --app wsgi run

## Add your own paper form
Admin > Form templates > paste a JSON schema (see the example in the page).

## Included
Patients (create/edit/search) · digital forms with draft > sign > lock · amendments (original kept as "superseded", linked to the correction with a reason) · scans/photos attached to patients or records (PDF/PNG/JPG, stored in Postgres, 8 MB) · user management (create, reset to temp password with forced change, deactivate) · self-service password change · 5-strike login lockout · audit log · print view.

## Hospital workflow
Bed board (wards, admit by MRN, move, discharge, stable/watch/critical status; admins add wards) · medication chart (clinicians prescribe, give/hold/refused log, overdue flags, too-soon-dose guard, allergy warning with override) · shared task list with overdue badge. All actions are audit-logged.

## Departments
Each hospital space gets 20 standard departments (Emergency, OPD, Medicine, Surgery, Maternity, Paediatrics, ICU, Cardiology, Orthopaedics, Oncology, Psychiatry, Eye, ENT, Dental, Radiology, Laboratory, Pharmacy, Physiotherapy, Nutrition, Billing & Records); admins add more. Department pages show head, location, linked wards, inpatients, staff, visits and referrals. Staff and wards are assigned to departments. **Visits** book outpatient appointments per department/doctor with status tracking. **Referrals** hand a patient between departments (routine/urgent/emergency, accept/decline/complete); urgent ones also raise an urgent task.

## Clinical & operations extras
**Vitals** (per patient): temp, HR, RR, SpO2, BP, consciousness, oxygen; auto early-warning score (simplified NEWS2). Score 5+ raises an urgent task and moves a stable bed to watch; 7+ marks it critical. **Lab & imaging**: order tests (routine/urgent/STAT), mark collected, enter results with normal/abnormal/critical flag; critical results and STAT orders raise urgent tasks; worklist at Lab. **Billing** (per patient): charges, payments, balance, void (admin), printable statement. **Stock**: pharmacy/supply inventory with reorder and expiry flags, audit-logged adjustments. **Roster**: weekly duty roster (day/night/on-call) by department, shows who is on duty now. The early-warning score is a decision aid, not a substitute for clinical judgement; have clinicians validate thresholds before use.

## Notes, triage, discharge, overview
**Notes**: progress, nursing, doctor-round and handover notes (append-only) plus **safety flags** (fall risk, isolation, DNR, nil by mouth...) shown on the patient banner. **Triage queue**: 5 categories with target waits, missed-target highlighting, seen/admit/left; category 1-2 raise urgent tasks. **Discharge summary**: diagnosis, treatment, home instructions, follow-up, with current meds, results and latest vitals; printable. **Overview** (admin/clinician): beds, critical patients, admissions/discharges, queues, open orders, overdue meds, outstanding bills, occupancy by department, stock alerts. **CSV export** of patients, billing and stock (admin, audit-logged).

## Theatre, incidents, visitors, equipment, vaccines
**Operating theatre** bookings refuse clashes for the same theatre or surgeon. **Incident reports** (falls, medication errors, near misses...): staff see their own, admins review and close with a resolution. **Visitor log** with sign-in/out. **Equipment register** with status and service-due flags. **Vaccinations** per patient with batch and next-due date. A **More** page in the menu lists these and other tools.

## Public website
Signed-out visitors see a marketing site at `/`: Features, Solutions (8 pages by department), Security & privacy, FAQ (with FAQ structured data), About, Get started and a Request-a-demo form (honeypot + rate limit). Requests land in Spaces > Demo requests for the platform admin. Includes `robots.txt` and `sitemap.xml`. Signed-in users still land on the app dashboard.

## Hospital spaces (multi-hospital)
The bootstrap admin (`ADMIN_EMAIL`) is the **platform admin**: Spaces > Create a hospital space (name + its administrator). Each hospital's staff and administrator only ever see that hospital's patients, beds, medication, tasks, scans, staff and audit log (enforced in the database layer, not just the menus). Hospital administrators add their own staff. Only the platform admin manages form templates and creates spaces. Existing data is moved into a first space named after `ORG_NAME` on upgrade.

## Before real patient data
Use a paid Render Postgres plan (free one expires at 30 days), enable backups, and get a compliance review (HIPAA/POPIA/GDPR as applicable). This is a base layer, not a certified medical record system.
