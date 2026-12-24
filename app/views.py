import json
import re
import secrets
from datetime import date, datetime
from functools import wraps

from datetime import timedelta
from flask import jsonify

from flask import (Blueprint, Response, abort, current_app, flash, g, get_flashed_messages, redirect,
                   render_template, request, session, url_for)
from sqlalchemy import or_

from .models import Attachment, AuditLog, Department, FormTemplate, Hospital, Patient, Submission, User, db, now

bp = Blueprint("main", __name__)


def site_ctx():
    from .sitepages import SOLUTIONS
    return {"solutions": SOLUTIONS}


def _dept_id(raw):
    """Return a department id only if it belongs to the current hospital space."""
    try:
        d = db.session.get(Department, int(raw))
    except (TypeError, ValueError):
        return None
    return d.id if d and d.hospital_id == g.space_id else None

FIELD_TYPES = {"text", "textarea", "number", "date", "time", "datetime-local", "select", "radio", "checkbox", "checkboxes", "signature"}
ROLES = ["admin", "clinician", "clerk"]
SIGN_ROLES = {"admin", "clinician"}


# ---------- helpers ----------
SPACE_FREE = {"main.demo_requests", "main.spaces", "main.space_new", "main.space_enter", "main.logout", "main.login",
              "main.account_password", "main.healthz", "static", None}


def is_platform(u):
    return bool(u and u.role == "admin" and u.hospital_id is None)


def audit(action, target="", detail=""):
    db.session.add(AuditLog(hospital_id=g.get("space_id"), user_id=getattr(g.get("user"), "id", None), action=action,
                            target=target, detail=detail[:400],
                            ip=request.headers.get("X-Forwarded-For", request.remote_addr)))
    db.session.commit()


import os as _os
ASSET_V = str(int(max(_os.path.getmtime(_os.path.join(_os.path.dirname(__file__), "static", f)) for f in ("style.css", "app.js", "bg.js"))))


@bp.before_app_request
def load_user():
    g.user = db.session.get(User, session["uid"]) if "uid" in session else None
    if g.user and not g.user.active:
        session.clear()
        g.user = None
    g.space_id, g.space = None, None
    if g.user:
        sid = g.user.hospital_id if g.user.hospital_id else session.get("space")
        g.space = db.session.get(Hospital, sid) if sid else None
        g.space_id = g.space.id if g.space else None
        if not g.space and is_platform(g.user) and request.endpoint not in SPACE_FREE:
            return redirect(url_for("main.spaces"))
        if not g.space and not is_platform(g.user):
            session.clear(); g.user = None
    if (g.user and g.user.must_change_password
            and request.endpoint not in ("main.account_password", "main.logout", "static")):
        return redirect(url_for("main.account_password"))
    if request.method == "POST":
        tok = session.get("csrf")
        if not tok or tok != request.form.get("csrf"):
            abort(400, "Bad CSRF token")


@bp.app_context_processor
def inject():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    ctx = {"asset_v": ASSET_V, "user": g.get("user"), "csrf": session["csrf"],
           "org": (g.space.name if g.get("space") else current_app.config["ORG_NAME"]), "is_platform": is_platform(g.get("user")), "space": g.get("space"), "site": current_app.config["SITE_NAME"], "today": date.today(),
           "ranges": VITAL_RANGES, "draft_count": 0, "flashes": [[c, m] for c, m in get_flashed_messages(with_categories=True)]}
    if g.get("user"):
        ctx["draft_count"] = Submission.query.filter_by(status="draft").count()
    return ctx


# (critical-low, warn-low, warn-high, critical-high) for the vitals chart
VITAL_RANGES = {
    "temp": [35.0, 36.0, 37.8, 39.0], "pulse": [40, 50, 100, 130], "resp": [8, 12, 20, 30],
    "bp_sys": [80, 90, 140, 180], "bp_dia": [40, 60, 90, 110], "spo2": [90, 94, None, None],
}


@bp.app_template_filter("age")
def age_filter(d):
    t = date.today()
    return t.year - d.year - ((t.month, t.day) < (d.month, d.day))


@bp.app_template_filter("initials")
def initials(name):
    return "".join(w[0] for w in name.split()[:2]).upper() or "?"


def login_required(roles=None):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **kw):
            if not g.user:
                return redirect(url_for("main.login", next=request.path))
            if roles and "platform" in roles:
                if not is_platform(g.user):
                    abort(403)
            elif roles and g.user.role not in roles:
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


def finalize_sub(sub):
    sub.status, sub.signed_by, sub.signed_at = "final", g.user.id, now()
    if sub.amends_id:
        orig = db.session.get(Submission, sub.amends_id)
        if orig and orig.status == "final":
            orig.status = "superseded"


def next_mrn():
    year = date.today().year
    from sqlalchemy import func, select
    n = db.session.execute(select(func.count()).select_from(Patient).execution_options(skip_scope=True)).scalar() + 1
    while db.session.execute(select(Patient.id).where(Patient.mrn == f"MRN-{year}-{n:05d}").execution_options(skip_scope=True)).first():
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
        if u and u.locked_until and u.locked_until > now():
            flash("Account temporarily locked after too many failed attempts. Try again in 15 minutes.", "error")
            return render_template("login.html")
        if u and u.active and u.check_password(request.form["password"]):
            u.failed_logins, u.locked_until = 0, None
            db.session.commit()
            session.clear()
            session.permanent = True
            session["uid"] = u.id
            g.user = u
            audit("login", f"user:{u.id}")
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("main.dashboard"))
        if u:
            u.failed_logins = (u.failed_logins or 0) + 1
            if u.failed_logins >= 5:
                u.failed_logins, u.locked_until = 0, now() + timedelta(minutes=15)
            db.session.commit()
        flash("Wrong email or password.", "error")
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    if g.user:
        audit("logout", f"user:{g.user.id}")
    session.clear()
    return redirect(url_for("main.login"))


@bp.route("/")
def dashboard():
    if not g.user:
        return render_template("site/home.html", **site_ctx())
    drafts = Submission.query.filter_by(status="draft").order_by(Submission.updated_at.desc()).limit(12).all()
    recent = Submission.query.filter(Submission.status.in_(["final", "superseded"])).order_by(Submission.signed_at.desc()).limit(8).all()
    stats = {
        "patients": Patient.query.count(),
        "drafts": Submission.query.filter_by(status="draft").count(),
        "final": Submission.query.filter(Submission.status.in_(["final", "superseded"])).count(),
        "attachments": Attachment.query.count(),
    }
    # forms created per day, last 14 days
    start = date.today() - timedelta(days=13)
    created = Submission.query.filter(Submission.created_at >= datetime.combine(start, datetime.min.time())).all()
    per_day = {start + timedelta(days=i): 0 for i in range(14)}
    for sub in created:
        d = sub.created_at.date()
        if d in per_day:
            per_day[d] += 1
    peak = max(per_day.values()) or 1
    days = [{"label": d.strftime("%d"), "n": n, "h": round(n / peak * 100), "full": d.strftime("%a %d %b")} for d, n in per_day.items()]
    mix = []
    total = Submission.query.count() or 1
    for t in FormTemplate.query.order_by(FormTemplate.name).all():
        n = Submission.query.filter_by(template_id=t.id).count()
        mix.append({"name": t.name, "n": n, "pct": round(n / total * 100)})
    mix.sort(key=lambda m: -m["n"])
    return render_template("dashboard.html", drafts=drafts, recent=recent, stats=stats, days=days, mix=mix,
                           week=sum(d["n"] for d in days[-7:]), can_sign=g.user.role in SIGN_ROLES)


@bp.route("/api/search")
@login_required()
def api_search():
    q = request.args.get("q", "").strip()
    out = []
    if q:
        like = f"%{q}%"
        for p in Patient.query.filter(or_(Patient.first_name.ilike(like), Patient.last_name.ilike(like),
                                          Patient.mrn.ilike(like), Patient.phone.ilike(like))).limit(8).all():
            out.append({"title": p.full_name, "sub": f"{p.mrn} · DOB {p.dob.strftime('%d %b %Y')}", "kind": "Patient",
                        "icon": initials(p.full_name), "url": url_for("main.patient", pid=p.id)})
    actions = [("New patient", "Register a patient", url_for("main.patient_new"), "+"),
               ("All patients", "Browse the registry", url_for("main.patients"), "P"),
               ("Dashboard", "Sign-off queue", url_for("main.dashboard"), "D")]
    if g.user.role == "admin":
        actions += [("Form templates", "Build or edit forms", url_for("main.admin_templates"), "F"),
                    ("Users", "Add staff and roles", url_for("main.admin_users"), "U"),
                    ("Audit log", "Who did what", url_for("main.admin_audit"), "A")]
    for t, sub, u, ic in actions:
        if not q or q.lower() in t.lower():
            out.append({"title": t, "sub": sub, "kind": "Go to", "icon": ic, "url": u})
    return jsonify(out[:12])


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
    # allergy alert from the newest admission form that lists one
    allergy = None
    for sub in subs:
        if sub.template.slug == "admission" and sub.status != "draft":
            a = (sub.data.get("allergies") or "").strip()
            if a and a.lower() not in ("none", "no", "nil", "n/a", "nkda", "no known allergies"):
                allergy = a
            break
    vitals = [dict(sub.data, t=sub.data.get("taken_at") or sub.created_at.isoformat(timespec="minutes"))
              for sub in sorted(subs, key=lambda x: x.data.get("taken_at") or x.created_at.isoformat())
              if sub.template.slug == "vitals" and sub.status != "draft"]
    events = []
    for sub in subs:
        events.append({"at": sub.created_at, "kind": "amend" if sub.amends_id else sub.status, "title": sub.template.name,
                       "by": sub.author.name if sub.author else "", "url": url_for("main.submission", sid=sub.id),
                       "note": f"Amendment: {sub.amend_reason}" if sub.amends_id else ""})
    for a in p.attachments:
        events.append({"at": a.uploaded_at, "kind": "scan", "title": f"Scan: {a.filename}",
                       "by": a.uploader.name if a.uploader else "", "url": url_for("main.attachment_get", aid=a.id), "note": a.description or ""})
    events.sort(key=lambda e: e["at"], reverse=True)
    return render_template("patient.html", p=p, subs=subs, templates=templates, allergy=allergy,
                           vitals=vitals, events=events)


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
            finalize_sub(s)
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
    if s.status != "draft":
        flash("Finalised records are locked. Use Amend to correct them.", "error")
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
            finalize_sub(s)
        db.session.commit()
        audit("form_finalize" if finalize else "form_update", f"submission:{s.id}")
        return redirect(url_for("main.submission", sid=s.id))
    return render_template("form_fill.html", p=s.patient, t=s.template, data=s.data, sub=s)


# ---------- admin ----------
@bp.route("/admin/templates", methods=["GET", "POST"])
@login_required({"platform"})
def admin_templates():
    if request.method == "POST":
        try:
            schema = json.loads(request.form["schema"])
            assert isinstance(schema, list) and schema
            names = set()
            for sec in schema:
                assert str(sec.get("title", "")).strip() and sec["fields"]
                for f in sec["fields"]:
                    assert f["type"] in FIELD_TYPES and str(f["label"]).strip()
                    assert re.fullmatch(r"[a-z0-9_]+", f["name"]) and f["name"] not in names
                    names.add(f["name"])
                    if f["type"] in ("select", "radio", "checkboxes"):
                        assert f.get("options")
            slug = request.form["slug"].strip().lower().replace(" ", "-")
            assert re.fullmatch(r"[a-z0-9-]+", slug) and request.form["name"].strip()
        except Exception:
            flash("That form is incomplete: every section needs a title, and every field a label, a type and (for choices) options.", "error")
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
    edit = FormTemplate.query.filter_by(slug=request.args["edit"]).first() if request.args.get("edit") else None
    return render_template("admin_templates.html", templates=FormTemplate.query.order_by(FormTemplate.name).all(), edit=edit)


@bp.route("/admin/templates/<int:tid>/toggle", methods=["POST"])
@login_required({"platform"})
def admin_template_toggle(tid):
    t = db.get_or_404(FormTemplate, tid)
    t.active = not t.active
    db.session.commit()
    audit("template_active" if t.active else "template_archive", t.slug)
    flash(f"{t.name} {'restored' if t.active else 'archived. Existing records are kept.'}", "ok")
    return redirect(url_for("main.admin_templates"))


@bp.route("/admin/users", methods=["GET", "POST"])
@login_required({"admin"})
def admin_users():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        name = request.form["name"].strip()
        pw = request.form.get("password", "")
        generated = not pw
        if generated:
            pw = secrets.token_urlsafe(9)
        if not name or "@" not in email:
            flash("Enter a name and a valid email.", "error")
        elif User.query.filter_by(email=email).first():
            flash("That email already exists.", "error")
        elif request.form["role"] not in ROLES or len(pw) < 10:
            flash("Pick a valid role and a password of at least 10 characters.", "error")
        else:
            u = User(hospital_id=g.space_id, department_id=_dept_id(request.form.get("department_id")), email=email, name=name, role=request.form["role"], must_change_password=True)
            u.set_password(pw)
            db.session.add(u)
            db.session.commit()
            audit("user_create", f"user:{u.id}", u.role)
            flash(f"User created. Sign-in: {email} / temporary password: {pw}  (shown once; they must change it at first sign-in)", "ok")
        return redirect(url_for("main.admin_users"))
    return render_template("admin_users.html", departments=Department.query.filter_by(active=True).order_by(Department.name).all(), users=User.query.filter_by(hospital_id=g.space_id).order_by(User.name).all(), roles=ROLES)


@bp.route("/admin/users/<int:uid>/role", methods=["POST"])
@login_required({"admin"})
def admin_user_role(uid):
    u = db.get_or_404(User, uid)
    if u.hospital_id != g.space_id:
        abort(404)
    role = request.form.get("role")
    if role not in ROLES:
        abort(400)
    if u.id == g.user.id:
        flash("You cannot change your own role.", "error")
    else:
        u.role = role
        db.session.commit()
        audit("user_role", f"user:{u.id}", role)
        flash(f"{u.name} is now {role}.", "ok")
    return redirect(url_for("main.admin_users"))


@bp.route("/admin/audit")
@login_required({"admin"})
def admin_audit():
    return render_template("admin_audit.html", logs=AuditLog.query.order_by(AuditLog.id.desc()).limit(300).all())


# ---------- patient edit ----------
@bp.route("/patients/<int:pid>/edit", methods=["GET", "POST"])
@login_required()
def patient_edit(pid):
    p = db.get_or_404(Patient, pid)
    if request.method == "POST":
        f = request.form
        try:
            p.dob = datetime.strptime(f["dob"], "%Y-%m-%d").date()
        except ValueError:
            flash("Enter a valid date of birth.", "error")
            return render_template("patient_form.html", f=f, edit=p)
        p.first_name, p.last_name = f["first_name"].strip(), f["last_name"].strip()
        p.sex, p.phone = f.get("sex"), f.get("phone", "").strip()
        p.address, p.next_of_kin = f.get("address", "").strip(), f.get("next_of_kin", "").strip()
        db.session.commit()
        audit("patient_update", f"patient:{p.id}")
        return redirect(url_for("main.patient", pid=p.id))
    f = {"first_name": p.first_name, "last_name": p.last_name, "dob": p.dob.isoformat(), "sex": p.sex,
         "phone": p.phone, "address": p.address, "next_of_kin": p.next_of_kin}
    return render_template("patient_form.html", f=f, edit=p)


# ---------- amend a finalised record ----------
@bp.route("/submissions/<int:sid>/amend", methods=["POST"])
@login_required(SIGN_ROLES)
def submission_amend(sid):
    s = db.get_or_404(Submission, sid)
    reason = request.form.get("reason", "").strip()
    if s.status != "final":
        flash("Only finalised records can be amended.", "error")
    elif not reason:
        flash("Give a reason for the amendment.", "error")
    elif Submission.query.filter_by(amends_id=s.id, status="draft").first():
        flash("An amendment draft already exists for this record.", "error")
    else:
        n = Submission(patient_id=s.patient_id, template_id=s.template_id, template_version=s.template_version,
                       data=dict(s.data), created_by=g.user.id, amends_id=s.id, amend_reason=reason[:400])
        db.session.add(n)
        db.session.commit()
        audit("form_amend_start", f"submission:{s.id}", f"new:{n.id} {reason}")
        flash("Amendment draft created. The original stays on file until you finalise this one.", "ok")
        return redirect(url_for("main.submission_edit", sid=n.id))
    return redirect(url_for("main.submission", sid=sid))


# ---------- attachments ----------
ALLOWED = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
MAGIC = {"application/pdf": b"%PDF", "image/png": b"\x89PNG", "image/jpeg": b"\xff\xd8\xff"}


@bp.route("/patients/<int:pid>/attachments", methods=["POST"])
@login_required()
def attachment_upload(pid):
    p = db.get_or_404(Patient, pid)
    f = request.files.get("file")
    back = url_for("main.patient", pid=pid)
    if not f or not f.filename:
        flash("Choose a file.", "error")
        return redirect(back)
    name = f.filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1][:200]
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    ctype = ALLOWED.get(ext)
    data = f.read()
    if not ctype or not data.startswith(MAGIC[ctype]):
        flash("Only genuine PDF, PNG or JPG files are accepted.", "error")
        return redirect(back)
    sid = request.form.get("submission_id", type=int)
    if sid and not (db.session.get(Submission, sid) and db.session.get(Submission, sid).patient_id == pid):
        sid = None
    a = Attachment(patient_id=pid, submission_id=sid, filename=name, content_type=ctype, size=len(data), data=data,
                   description=request.form.get("description", "").strip()[:200], uploaded_by=g.user.id)
    db.session.add(a)
    db.session.commit()
    audit("attachment_upload", f"attachment:{a.id}", f"patient:{p.id} {name}")
    flash("File uploaded.", "ok")
    return redirect(request.form.get("next") if (request.form.get("next") or "").startswith("/") else back)


@bp.route("/attachments/<int:aid>")
@login_required()
def attachment_get(aid):
    a = db.get_or_404(Attachment, aid)
    audit("attachment_view", f"attachment:{a.id}")
    safe = "".join(c for c in a.filename if c.isalnum() or c in "._- ") or "file"
    return Response(a.data, mimetype=a.content_type, headers={
        "Content-Disposition": f'inline; filename="{safe}"', "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox", "Cache-Control": "private, no-store"})


@bp.route("/attachments/<int:aid>/delete", methods=["POST"])
@login_required({"admin"})
def attachment_delete(aid):
    a = db.get_or_404(Attachment, aid)
    pid = a.patient_id
    audit("attachment_delete", f"attachment:{a.id}", a.filename)
    db.session.delete(a)
    db.session.commit()
    flash("Attachment deleted.", "ok")
    return redirect(url_for("main.patient", pid=pid))


# ---------- accounts ----------
@bp.route("/account/password", methods=["GET", "POST"])
@login_required()
def account_password():
    if request.method == "POST":
        cur, new = request.form["current"], request.form["new"]
        if not g.user.check_password(cur):
            flash("Current password is wrong.", "error")
        elif len(new) < 10 or new != request.form["confirm"] or new == cur:
            flash("New password must be 10+ characters, different from the old one, and match the confirmation.", "error")
        else:
            g.user.set_password(new)
            g.user.must_change_password = False
            db.session.commit()
            audit("password_change", f"user:{g.user.id}")
            flash("Password updated.", "ok")
            return redirect(url_for("main.dashboard"))
    return render_template("account_password.html")


@bp.route("/admin/users/<int:uid>/reset", methods=["POST"])
@login_required({"admin"})
def admin_user_reset(uid):
    u = db.get_or_404(User, uid)
    if u.hospital_id != g.space_id:
        abort(404)
    temp = secrets.token_urlsafe(9)
    u.set_password(temp)
    u.must_change_password, u.failed_logins, u.locked_until = True, 0, None
    db.session.commit()
    audit("password_reset", f"user:{u.id}")
    flash(f"Temporary password for {u.email}: {temp}  (shown once; they must change it at next sign-in)", "ok")
    return redirect(url_for("main.admin_users"))


@bp.route("/admin/users/<int:uid>/toggle", methods=["POST"])
@login_required({"admin"})
def admin_user_toggle(uid):
    u = db.get_or_404(User, uid)
    if u.hospital_id != g.space_id:
        abort(404)
    if u.id == g.user.id:
        flash("You cannot deactivate yourself.", "error")
    else:
        u.active = not u.active
        db.session.commit()
        audit("user_activate" if u.active else "user_deactivate", f"user:{u.id}")
    return redirect(url_for("main.admin_users"))
