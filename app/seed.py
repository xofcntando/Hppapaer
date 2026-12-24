import os
from .models import db, User, FormTemplate

T = lambda name, label, type="text", **kw: {"name": name, "label": label, "type": type, **kw}

TEMPLATES = [
    {
        "slug": "admission", "name": "Patient Admission Form",
        "description": "Replaces the paper admission sheet completed at the front desk.",
        "schema": [
            {"title": "Admission details", "fields": [
                T("admit_date", "Date of admission", "date", required=True),
                T("admit_time", "Time", "time"),
                T("ward", "Ward / Department", "select", options=["Emergency", "Outpatient", "Maternity", "Paediatrics", "Surgical", "Medical", "ICU"], required=True),
                T("referred_by", "Referred by"),
                T("reason", "Reason for admission / presenting complaint", "textarea", required=True),
            ]},
            {"title": "Medical background", "fields": [
                T("allergies", "Known allergies", "textarea"),
                T("medications", "Current medications", "textarea"),
                T("conditions", "Chronic conditions", "checkboxes", options=["Diabetes", "Hypertension", "Asthma", "HIV", "TB", "Heart disease", "Epilepsy", "None"]),
                T("pregnant", "Pregnant?", "radio", options=["Yes", "No", "N/A"]),
            ]},
            {"title": "Insurance & payer", "fields": [
                T("payer", "Payer", "select", options=["Self-pay", "Medical aid / insurance", "Employer", "Government"]),
                T("policy_no", "Policy / member number"),
            ]},
            {"title": "Sign-off", "fields": [
                T("received_by", "Received by (print name)", required=True),
            ]},
        ],
    },
    {
        "slug": "consent", "name": "Consent to Treatment",
        "description": "Patient consent for examination, treatment and procedures.",
        "schema": [
            {"title": "Consent", "fields": [
                T("procedure", "Procedure / treatment", "textarea", required=True),
                T("explained", "The nature, risks and alternatives were explained to me", "checkbox", required=True),
                T("questions", "I had the opportunity to ask questions", "checkbox", required=True),
                T("consenter", "Consent given by", "select", options=["Patient", "Parent / guardian", "Next of kin", "Legal representative"], required=True),
                T("consenter_name", "Name of person giving consent", required=True),
                T("consent_signature", "Signature (type full name)", "signature", required=True),
                T("witness", "Witness name"),
            ]},
        ],
    },
    {
        "slug": "vitals", "name": "Vital Signs / Observation Chart",
        "description": "Nursing observations - one reading per entry.",
        "schema": [
            {"title": "Observation", "fields": [
                T("taken_at", "Date & time taken", "datetime-local", required=True),
                T("temp", "Temperature (°C)", "number", step="0.1", min=30, max=45),
                T("pulse", "Pulse (bpm)", "number", min=0, max=300),
                T("resp", "Respiratory rate (/min)", "number", min=0, max=80),
                T("bp_sys", "BP systolic (mmHg)", "number", min=0, max=300),
                T("bp_dia", "BP diastolic (mmHg)", "number", min=0, max=200),
                T("spo2", "SpO2 (%)", "number", min=0, max=100),
                T("weight", "Weight (kg)", "number", step="0.1"),
                T("consciousness", "Consciousness (AVPU)", "select", options=["Alert", "Voice", "Pain", "Unresponsive"]),
                T("notes", "Nurse notes", "textarea"),
            ]},
        ],
    },
    {
        "slug": "discharge", "name": "Discharge Summary",
        "description": "Summary issued when a patient leaves care.",
        "schema": [
            {"title": "Stay", "fields": [
                T("admit_date", "Admission date", "date", required=True),
                T("discharge_date", "Discharge date", "date", required=True),
                T("diagnosis", "Final diagnosis", "textarea", required=True),
                T("treatment", "Treatment given", "textarea"),
            ]},
            {"title": "Going home", "fields": [
                T("condition", "Condition at discharge", "select", options=["Improved", "Stable", "Unchanged", "Deteriorated", "Referred", "Deceased"], required=True),
                T("discharge_meds", "Medication on discharge", "textarea"),
                T("follow_up", "Follow-up instructions", "textarea"),
                T("follow_up_date", "Follow-up appointment", "date"),
                T("doctor", "Discharging doctor", required=True),
            ]},
        ],
    },
]


def seed_all():
    from sqlalchemy import text
    from .models import Bed, Hospital, Ward
    if not Hospital.query.first():
        # first boot with spaces: everything that already exists becomes the first hospital's data
        h = Hospital(name=os.environ.get("ORG_NAME", "Main Hospital"))
        db.session.add(h); db.session.commit()
        for tbl in ("patient", "ward", "task", "med_order", "attachment", "submission", "audit_log"):
            db.session.execute(text(f'UPDATE "{tbl}" SET hospital_id=:h WHERE hospital_id IS NULL'), {"h": h.id})
        db.session.execute(text('UPDATE "user" SET hospital_id=:h WHERE hospital_id IS NULL AND lower(email)<>:e'),
                           {"h": h.id, "e": os.environ.get("ADMIN_EMAIL", "admin@example.com").lower()})
        if not Ward.query.first():
            w = Ward(name="General Ward", hospital_id=h.id); w.beds = [Bed(label=f"Bed {i}") for i in range(1, 9)]; db.session.add(w)
        db.session.commit()
    for t in TEMPLATES:
        if not FormTemplate.query.filter_by(slug=t["slug"]).first():
            db.session.add(FormTemplate(**t))
    email = os.environ.get("ADMIN_EMAIL", "admin@example.com").lower()
    name = os.environ.get("ADMIN_NAME", "Administrator")
    u = User.query.filter_by(email=email).first()
    if not u:
        pw = os.environ.get("ADMIN_PASSWORD")
        if not pw:
            if os.environ.get("RENDER"):
                raise RuntimeError("ADMIN_PASSWORD must be set in production")
            pw = "change-me-now"  # local development only
        u = User(email=email, name=name, role="admin")
        u.set_password(pw)
        db.session.add(u)
    elif "ADMIN_NAME" in os.environ and u.name != name:
        u.name = name  # keep the display name in sync with the env var
    db.session.commit()
