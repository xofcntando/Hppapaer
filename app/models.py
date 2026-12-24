from datetime import datetime, timedelta, timezone
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Hospital(db.Model):
    """A space: one hospital's isolated workspace (patients, wards, staff, audit trail)."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), unique=True, nullable=False)
    created_at = db.Column(db.DateTime, default=now)


def _hid():
    return db.Column(db.Integer, db.ForeignKey("hospital.id"), index=True)


class Department(db.Model):
    """A clinical, diagnostic or support unit inside one hospital (Cardiology, Radiology, Pharmacy...)."""
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    name = db.Column(db.String(120), nullable=False)
    code = db.Column(db.String(12))
    category = db.Column(db.String(20), default="Clinical")  # Clinical | Diagnostic | Support
    head_name = db.Column(db.String(120))
    location = db.Column(db.String(120))
    phone = db.Column(db.String(50))
    active = db.Column(db.Boolean, default=True)
    wards = db.relationship("Ward", backref="department", foreign_keys="Ward.department_id")
    staff = db.relationship("User", backref="department", foreign_keys="User.department_id")


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(200), unique=True, nullable=False)
    name = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="clerk")  # admin | clinician | clerk
    password_hash = db.Column(db.String(300), nullable=False)
    active = db.Column(db.Boolean, default=True)
    must_change_password = db.Column(db.Boolean, default=False)
    failed_logins = db.Column(db.Integer, default=0)
    locked_until = db.Column(db.DateTime)
    department_id = db.Column(db.Integer, db.ForeignKey("department.id"))
    hospital_id = _hid()  # NULL on an admin = platform admin (manages all spaces)

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)


class Patient(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    mrn = db.Column(db.String(30), unique=True, nullable=False)
    first_name = db.Column(db.String(100), nullable=False)
    last_name = db.Column(db.String(100), nullable=False)
    dob = db.Column(db.Date, nullable=False)
    sex = db.Column(db.String(20))
    phone = db.Column(db.String(50))
    address = db.Column(db.String(300))
    next_of_kin = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=now)

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"


class FormTemplate(db.Model):
    """A digital copy of one paper form. `schema` = list of sections, each with fields."""
    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(60), unique=True, nullable=False)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.String(400))
    schema = db.Column(db.JSON, nullable=False)
    version = db.Column(db.Integer, default=1)
    active = db.Column(db.Boolean, default=True)


class Submission(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    template_id = db.Column(db.Integer, db.ForeignKey("form_template.id"), nullable=False)
    template_version = db.Column(db.Integer, default=1)
    data = db.Column(db.JSON, nullable=False, default=dict)
    status = db.Column(db.String(20), default="draft")  # draft | final | superseded
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    created_at = db.Column(db.DateTime, default=now)
    updated_at = db.Column(db.DateTime, default=now, onupdate=now)
    signed_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    signed_at = db.Column(db.DateTime)
    amends_id = db.Column(db.Integer, db.ForeignKey("submission.id"))
    amend_reason = db.Column(db.String(400))

    patient = db.relationship("Patient", backref="submissions")
    template = db.relationship("FormTemplate")
    author = db.relationship("User", foreign_keys=[created_by])
    signer = db.relationship("User", foreign_keys=[signed_by])
    amends = db.relationship("Submission", remote_side=[id], foreign_keys=[amends_id], backref="amendments")


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    at = db.Column(db.DateTime, default=now)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    action = db.Column(db.String(60))
    target = db.Column(db.String(100))
    detail = db.Column(db.String(400))
    ip = db.Column(db.String(60))

    user = db.relationship("User")


class Attachment(db.Model):
    """Scanned documents / photos. Stored in the database so it survives Render's ephemeral disk."""
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    submission_id = db.Column(db.Integer, db.ForeignKey("submission.id"))
    filename = db.Column(db.String(255), nullable=False)
    content_type = db.Column(db.String(100), nullable=False)
    size = db.Column(db.Integer, nullable=False)
    data = db.Column(db.LargeBinary, nullable=False)
    description = db.Column(db.String(200))
    uploaded_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    uploaded_at = db.Column(db.DateTime, default=now)

    patient = db.relationship("Patient", backref="attachments")
    submission = db.relationship("Submission", backref="attachments")
    uploader = db.relationship("User")


class Ward(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    name = db.Column(db.String(100), nullable=False)  # unique per hospital, checked in code
    department_id = db.Column(db.Integer, db.ForeignKey("department.id"))
    beds = db.relationship("Bed", backref="ward", order_by="Bed.label", cascade="all, delete-orphan")


class Bed(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    ward_id = db.Column(db.Integer, db.ForeignKey("ward.id"), nullable=False)
    label = db.Column(db.String(30), nullable=False)
    stays = db.relationship("Stay", backref="bed")

    @property
    def stay(self):
        return next((s for s in self.stays if s.discharged_at is None), None)


class Stay(db.Model):
    """An admission to a bed. discharged_at NULL = currently occupying the bed."""
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    bed_id = db.Column(db.Integer, db.ForeignKey("bed.id"), nullable=False)
    reason = db.Column(db.String(300))
    status = db.Column(db.String(20), default="stable")  # stable | watch | critical
    admitted_at = db.Column(db.DateTime, default=now)
    discharged_at = db.Column(db.DateTime)
    discharge_note = db.Column(db.String(300))
    patient = db.relationship("Patient", backref="stays")


class MedOrder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    drug = db.Column(db.String(150), nullable=False)
    dose = db.Column(db.String(60), nullable=False)
    route = db.Column(db.String(30), default="PO")
    interval_h = db.Column(db.Integer, default=8)  # 0 = once / as needed
    active = db.Column(db.Boolean, default=True)
    ordered_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    ordered_at = db.Column(db.DateTime, default=now)
    patient = db.relationship("Patient", backref="med_orders")
    doses = db.relationship("MedDose", backref="order", order_by="MedDose.at.desc()")

    @property
    def last_given(self):
        return next((d for d in self.doses if d.outcome == "given"), None)

    @property
    def next_due(self):
        if not self.interval_h:
            return None
        lg = self.last_given
        return (lg.at if lg else self.ordered_at) + timedelta(hours=self.interval_h)


class MedDose(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("med_order.id"), nullable=False)
    at = db.Column(db.DateTime, default=now)
    outcome = db.Column(db.String(20), default="given")  # given | held | refused
    note = db.Column(db.String(300))
    by = db.Column(db.Integer, db.ForeignKey("user.id"))
    user = db.relationship("User")


class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"))
    text = db.Column(db.String(300), nullable=False)
    due_at = db.Column(db.DateTime)
    priority = db.Column(db.String(10), default="normal")  # normal | urgent
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    created_at = db.Column(db.DateTime, default=now)
    done_at = db.Column(db.DateTime)
    done_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    patient = db.relationship("Patient", backref="tasks")
    doer = db.relationship("User", foreign_keys=[done_by])


class Appointment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("department.id"), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    at = db.Column(db.DateTime, nullable=False)
    reason = db.Column(db.String(300))
    status = db.Column(db.String(20), default="scheduled")  # scheduled | arrived | completed | cancelled | no-show
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    created_at = db.Column(db.DateTime, default=now)
    patient = db.relationship("Patient", backref="appointments")
    department = db.relationship("Department")
    doctor = db.relationship("User", foreign_keys=[doctor_id])


class Referral(db.Model):
    """Hand-over of a patient from one department to another."""
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    from_dept_id = db.Column(db.Integer, db.ForeignKey("department.id"))
    to_dept_id = db.Column(db.Integer, db.ForeignKey("department.id"), nullable=False)
    urgency = db.Column(db.String(12), default="routine")  # routine | urgent | emergency
    reason = db.Column(db.String(400), nullable=False)
    status = db.Column(db.String(20), default="pending")  # pending | accepted | completed | declined
    response_note = db.Column(db.String(300))
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    created_at = db.Column(db.DateTime, default=now)
    responded_at = db.Column(db.DateTime)
    patient = db.relationship("Patient", backref="referrals")
    from_dept = db.relationship("Department", foreign_keys=[from_dept_id])
    to_dept = db.relationship("Department", foreign_keys=[to_dept_id])
    author = db.relationship("User", foreign_keys=[created_by])


class Vitals(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    at = db.Column(db.DateTime, default=now)
    temp = db.Column(db.Float)
    hr = db.Column(db.Integer)
    rr = db.Column(db.Integer)
    spo2 = db.Column(db.Integer)
    sys = db.Column(db.Integer)
    dia = db.Column(db.Integer)
    alert = db.Column(db.Boolean, default=True)  # False = confused / responds only to voice or pain
    on_o2 = db.Column(db.Boolean, default=False)
    score = db.Column(db.Integer, default=0)  # early-warning score
    note = db.Column(db.String(300))
    by = db.Column(db.Integer, db.ForeignKey("user.id"))
    patient = db.relationship("Patient", backref="vitals")
    user = db.relationship("User")


class LabOrder(db.Model):
    """Laboratory test or imaging request with its result."""
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    test = db.Column(db.String(150), nullable=False)
    kind = db.Column(db.String(10), default="Lab")  # Lab | Imaging
    priority = db.Column(db.String(10), default="routine")  # routine | urgent | stat
    status = db.Column(db.String(12), default="ordered")  # ordered | collected | resulted | cancelled
    result = db.Column(db.Text)
    flag = db.Column(db.String(10))  # normal | abnormal | critical
    ordered_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    ordered_at = db.Column(db.DateTime, default=now)
    resulted_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    resulted_at = db.Column(db.DateTime)
    patient = db.relationship("Patient", backref="lab_orders")
    orderer = db.relationship("User", foreign_keys=[ordered_by])
    resulter = db.relationship("User", foreign_keys=[resulted_by])


class Charge(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    description = db.Column(db.String(200), nullable=False)
    qty = db.Column(db.Integer, default=1)
    unit_cents = db.Column(db.Integer, nullable=False)
    at = db.Column(db.DateTime, default=now)
    by = db.Column(db.Integer, db.ForeignKey("user.id"))
    voided = db.Column(db.Boolean, default=False)
    patient = db.relationship("Patient", backref="charges")

    @property
    def total_cents(self):
        return self.qty * self.unit_cents


class Payment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    amount_cents = db.Column(db.Integer, nullable=False)
    method = db.Column(db.String(30), default="cash")
    note = db.Column(db.String(200))
    at = db.Column(db.DateTime, default=now)
    by = db.Column(db.Integer, db.ForeignKey("user.id"))
    patient = db.relationship("Patient", backref="payments")


class StockItem(db.Model):
    """Pharmacy / supply inventory."""
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    name = db.Column(db.String(150), nullable=False)
    unit = db.Column(db.String(30), default="units")
    qty = db.Column(db.Integer, default=0)
    reorder_level = db.Column(db.Integer, default=10)
    expiry = db.Column(db.Date)
    department_id = db.Column(db.Integer, db.ForeignKey("department.id"))
    department = db.relationship("Department")


class Shift(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("department.id"))
    start = db.Column(db.DateTime, nullable=False)
    end = db.Column(db.DateTime, nullable=False)
    kind = db.Column(db.String(10), default="day")  # day | night | on-call
    user = db.relationship("User")
    department = db.relationship("Department")


class Note(db.Model):
    """Progress / nursing / handover notes and discharge summaries."""
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    kind = db.Column(db.String(20), default="progress")  # progress | nursing | doctor round | handover | discharge
    text = db.Column(db.Text, nullable=False)
    at = db.Column(db.DateTime, default=now)
    by = db.Column(db.Integer, db.ForeignKey("user.id"))
    patient = db.relationship("Patient", backref="notes")
    user = db.relationship("User")


class PatientFlag(db.Model):
    """Safety alerts shown on the patient banner: fall risk, isolation, DNR, ..."""
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    kind = db.Column(db.String(30), nullable=False)
    detail = db.Column(db.String(200))
    active = db.Column(db.Boolean, default=True)
    at = db.Column(db.DateTime, default=now)
    by = db.Column(db.Integer, db.ForeignKey("user.id"))
    patient = db.relationship("Patient", backref="flags")


class Triage(db.Model):
    """Emergency / outpatient arrival queue."""
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    complaint = db.Column(db.String(300), nullable=False)
    category = db.Column(db.Integer, default=3)  # 1 resuscitation ... 5 non-urgent
    status = db.Column(db.String(12), default="waiting")  # waiting | seen | admitted | left
    arrived_at = db.Column(db.DateTime, default=now)
    seen_at = db.Column(db.DateTime)
    by = db.Column(db.Integer, db.ForeignKey("user.id"))
    patient = db.relationship("Patient", backref="triages")


class TheatreBooking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    theatre = db.Column(db.String(60), nullable=False)
    procedure = db.Column(db.String(200), nullable=False)
    surgeon_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    start = db.Column(db.DateTime, nullable=False)
    end = db.Column(db.DateTime, nullable=False)
    status = db.Column(db.String(12), default="booked")  # booked | in progress | done | cancelled
    notes = db.Column(db.String(300))
    patient = db.relationship("Patient", backref="theatre_bookings")
    surgeon = db.relationship("User")


class Incident(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    kind = db.Column(db.String(30), nullable=False)
    severity = db.Column(db.String(10), default="low")  # low | medium | high
    location = db.Column(db.String(120))
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"))
    description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(12), default="open")  # open | reviewing | closed
    resolution = db.Column(db.String(400))
    at = db.Column(db.DateTime, default=now)
    by = db.Column(db.Integer, db.ForeignKey("user.id"))
    patient = db.relationship("Patient")
    reporter = db.relationship("User")


class Visitor(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    name = db.Column(db.String(150), nullable=False)
    relation = db.Column(db.String(60))
    id_ref = db.Column(db.String(60))
    time_in = db.Column(db.DateTime, default=now)
    time_out = db.Column(db.DateTime)
    patient = db.relationship("Patient")


class Equipment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    name = db.Column(db.String(150), nullable=False)
    tag = db.Column(db.String(40))
    department_id = db.Column(db.Integer, db.ForeignKey("department.id"))
    location = db.Column(db.String(120))
    status = db.Column(db.String(14), default="in service")  # in service | maintenance | out of order
    next_service = db.Column(db.Date)
    department = db.relationship("Department")


class Vaccination(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = _hid()
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    vaccine = db.Column(db.String(100), nullable=False)
    dose = db.Column(db.String(30))
    given_on = db.Column(db.Date, nullable=False)
    next_due = db.Column(db.Date)
    batch = db.Column(db.String(40))
    by = db.Column(db.Integer, db.ForeignKey("user.id"))
    patient = db.relationship("Patient", backref="vaccinations")


class DemoRequest(db.Model):
    """Public 'request a demo' form submissions. Not tied to a hospital space."""
    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(db.DateTime, default=now)
    name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(200), nullable=False)
    organisation = db.Column(db.String(200))
    size = db.Column(db.String(30))
    message = db.Column(db.String(1500))
    handled = db.Column(db.Boolean, default=False)
