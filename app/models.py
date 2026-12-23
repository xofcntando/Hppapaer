from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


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

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)


class Patient(db.Model):
    id = db.Column(db.Integer, primary_key=True)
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
