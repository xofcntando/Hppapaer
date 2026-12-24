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

## Hospital spaces (multi-hospital)
The bootstrap admin (`ADMIN_EMAIL`) is the **platform admin**: Spaces > Create a hospital space (name + its administrator). Each hospital's staff and administrator only ever see that hospital's patients, beds, medication, tasks, scans, staff and audit log (enforced in the database layer, not just the menus). Hospital administrators add their own staff. Only the platform admin manages form templates and creates spaces. Existing data is moved into a first space named after `ORG_NAME` on upgrade.

## Before real patient data
Use a paid Render Postgres plan (free one expires at 30 days), enable backups, and get a compliance review (HIPAA/POPIA/GDPR as applicable). This is a base layer, not a certified medical record system.
