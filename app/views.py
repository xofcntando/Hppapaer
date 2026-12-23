import json
import secrets
from datetime import date, datetime
from functools import wraps

from flask import (Blueprint, abort, current_app, flash, g, redirect,
                   render_template, request, session, url_for)
from sqlalchemy import or_

from .models import AuditLog, FormTemplate, Patient, Submission, User, db, now

bp = Blueprint("main", __name__)

ROLES = ["admin", "clinician", "clerk"]
SIGN_ROLES = {"admin", "clinician"}


# ---------- helpers ----------
def audit(action, target="", detail=""):
    db.session.add(AuditLog(user_id=getattr(g.get("user"), "id", None), action=action,
                            target=target, detail=detail[:400],
                            ip=request.headers.get("X-Forwarded-For", request.remote_addr)))
    db.session.commit()


@bp.before_app_request
def load_user():
    g.user = db.session.get(User, session["uid"]) if "uid" in session else None
    if g.user and not g.user.active:
        session.clear()
        g.user = None
    if request.method == "POST":
        tok = session.get("csrf")
        if not tok or tok != request.form.get("csrf"):
            abort(400, "Bad CSRF token")


@bp.app_context_processor
def inject():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return {"user": g.get("user"), "csrf": session["csrf"],
            "org": current_app.config["ORG_NAME"], "today": date.today()}


def login_required(roles=None):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **kw):
            if not g.user:
                return redirect(url_for("main.login", next=request.path))
            if roles and g.user.role not in roles:
                abort(403)
            return f(*a, **kw)
        return wrapper
    return deco


def parse_form(template, form):
    """Return (data, errors) from a posted form according to the template schema."""
    data, errors = {}, []
    for sec in template.schema:
        for f in sec["fields"]:
            n, t = f["name"], f["type"]
            if t == "checkboxes":
                val = form.getlist(n)
            elif t == "checkbox":
                val = form.get(n) == "on"
            else:
                val = (form.get(n) or "").strip()
            data[n] = val
            if f.get("required") and not val:
                errors.append(f"{f['label']} is required")
    return data, errors


def next_mrn():
    year = date.today().year
    n = Patient.query.count() + 1
    while Patient.query.filter_by(mrn=f"MRN-{year}-{n:05d}").first():
        n += 1
    return f"MRN-{year}-{n:05d}"


# ---------- misc ----------
@bp.route("/healthz")
def healthz():
    db.session.execute(db.text("select 1"))
    return "ok"


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = User.query.filter_by(email=request.form["email"].strip().lower()).first()
        if u and u.active and u.check_password(request.form["password"]):
            session.clear()
            session.permanent = True
            session["uid"] = u.id
            g.user = u
            audit("login", f"user:{u.id}")
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("main.dashboard"))
        flash("Wrong email or password.", "error")
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    if g.user:
        audit("logout", f"user:{g.user.id}")
    session.clear()
    return redirect(url_for("main.login"))


@bp.route("/")
@login_required()
def dashboard():
    drafts = Submission.query.filter_by(status="draft").order_by(Submission.updated_at.desc()).limit(10).all()
    recent = Submission.query.filter_by(status="final").order_by(Submission.signed_at.desc()).limit(10).all()
    stats = {
        "patients": Patient.query.count(),
        "drafts": Submission.query.filter_by(status="draft").count(),
        "final": Submission.query.filter_by(status="final").count(),
        "templates": FormTemplate.query.filter_by(active=True).count(),
    }
    return render_template("dashboard.html", drafts=drafts, recent=recent, stats=stats)


# ---------- patients ----------
@bp.route("/patients")
@login_required()
def patients():
    q = request.args.get("q", "").strip()
    query = Patient.query
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Patient.first_name.ilike(like), Patient.last_name.ilike(like),
                                 Patient.mrn.ilike(like), Patient.phone.ilike(like)))
    return render_template("patients.html", patients=query.order_by(Patient.created_at.desc()).limit(100).all(), q=q)


@bp.route("/patients/new", methods=["GET", "POST"])
@login_required()
def patient_new():
    if request.method == "POST":
        f = request.form
        try:
            dob = datetime.strptime(f["dob"], "%Y-%m-%d").date()
        except ValueError:
            flash("Enter a valid date of birth.", "error")
            return render_template("patient_form.html", f=f)
        p = Patient(mrn=next_mrn(), first_name=f["first_name"].strip(), last_name=f["last_name"].strip(),
                    dob=dob, sex=f.get("sex"), phone=f.get("phone", "").strip(),
                    address=f.get("address", "").strip(), next_of_kin=f.get("next_of_kin", "").strip())
        db.session.add(p)
        db.session.commit()
        audit("patient_create", f"patient:{p.id}", p.mrn)
        return redirect(url_for("main.patient", pid=p.id))
    return render_template("patient_form.html", f={})


@bp.route("/patients/<int:pid>")
@login_required()
def patient(pid):
    p = db.get_or_404(Patient, pid)
    audit("patient_view", f"patient:{p.id}")
    subs = Submission.query.filter_by(patient_id=pid).order_by(Submission.created_at.desc()).all()
    templates = FormTemplate.query.filter_by(active=True).order_by(FormTemplate.name).all()
    return render_template("patient.html", p=p, subs=subs, templates=templates)


# ---------- forms ----------
@bp.route("/patients/<int:pid>/forms/<slug>/new", methods=["GET", "POST"])
@login_required()
def form_new(pid, slug):
    p = db.get_or_404(Patient, pid)
    t = FormTemplate.query.filter_by(slug=slug, active=True).first_or_404()
    if request.method == "POST":
        data, errors = parse_form(t, request.form)
        finalize = request.form.get("action") == "finalize"
        if finalize and g.user.role not in SIGN_ROLES:
            abort(403)
        if finalize and errors:
            for e in errors:
                flash(e, "error")
            return render_template("form_fill.html", p=p, t=t, data=data, sub=None)
        s = Submission(patient_id=p.id, template_id=t.id, template_version=t.version, data=data, created_by=g.user.id)
        if finalize:
            s.status, s.signed_by, s.signed_at = "final", g.user.id, now()
        db.session.add(s)
        db.session.commit()
        audit("form_finalize" if finalize else "form_create", f"submission:{s.id}", t.slug)
        return redirect(url_for("main.submission", sid=s.id))
    return render_template("form_fill.html", p=p, t=t, data={}, sub=None)


@bp.route("/submissions/<int:sid>")
@login_required()
def submission(sid):
    s = db.get_or_404(Submission, sid)
    audit("form_view", f"submission:{s.id}")
    return render_template("submission.html", s=s, print_mode=False)


@bp.route("/submissions/<int:sid>/print")
@login_required()
def submission_print(sid):
    s = db.get_or_404(Submission, sid)
    audit("form_print", f"submission:{s.id}")
    return render_template("submission.html", s=s, print_mode=True)


@bp.route("/submissions/<int:sid>/edit", methods=["GET", "POST"])
@login_required()
def submission_edit(sid):
    s = db.get_or_404(Submission, sid)
    if s.status == "final":
        flash("Finalized records are locked.", "error")
        return redirect(url_for("main.submission", sid=sid))
    if request.method == "POST":
        data, errors = parse_form(s.template, request.form)
        finalize = request.form.get("action") == "finalize"
        if finalize and g.user.role not in SIGN_ROLES:
            abort(403)
        if finalize and errors:
            for e in errors:
                flash(e, "error")
            return render_template("form_fill.html", p=s.patient, t=s.template, data=data, sub=s)
        s.data = data
        if finalize:
            s.status, s.signed_by, s.signed_at = "final", g.user.id, now()
        db.session.commit()
        audit("form_finalize" if finalize else "form_update", f"submission:{s.id}")
        return redirect(url_for("main.submission", sid=s.id))
    return render_template("form_fill.html", p=s.patient, t=s.template, data=s.data, sub=s)


# ---------- admin ----------
@bp.route("/admin/templates", methods=["GET", "POST"])
@login_required({"admin"})
def admin_templates():
    if request.method == "POST":
        try:
            schema = json.loads(request.form["schema"])
            assert isinstance(schema, list) and all("fields" in s for s in schema)
            slug = request.form["slug"].strip().lower().replace(" ", "-")
            assert slug
        except Exception:
            flash("Invalid schema JSON. Expected a list of sections with fields.", "error")
        else:
            t = FormTemplate.query.filter_by(slug=slug).first()
            if t:
                t.name, t.description, t.schema, t.version = request.form["name"], request.form.get("description", ""), schema, t.version + 1
            else:
                db.session.add(FormTemplate(slug=slug, name=request.form["name"], description=request.form.get("description", ""), schema=schema))
            db.session.commit()
            audit("template_save", slug)
            flash("Template saved.", "ok")
        return redirect(url_for("main.admin_templates"))
    return render_template("admin_templates.html", templates=FormTemplate.query.order_by(FormTemplate.name).all())


@bp.route("/admin/users", methods=["GET", "POST"])
@login_required({"admin"})
def admin_users():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        if User.query.filter_by(email=email).first():
            flash("That email already exists.", "error")
        elif request.form["role"] not in ROLES or len(request.form["password"]) < 10:
            flash("Pick a valid role and a password of at least 10 characters.", "error")
        else:
            u = User(email=email, name=request.form["name"].strip(), role=request.form["role"])
            u.set_password(request.form["password"])
            db.session.add(u)
            db.session.commit()
            audit("user_create", f"user:{u.id}", u.role)
            flash("User created.", "ok")
        return redirect(url_for("main.admin_users"))
    return render_template("admin_users.html", users=User.query.order_by(User.name).all(), roles=ROLES)


@bp.route("/admin/audit")
@login_required({"admin"})
def admin_audit():
    return render_template("admin_audit.html", logs=AuditLog.query.order_by(AuditLog.id.desc()).limit(300).all())
