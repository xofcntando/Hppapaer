"""Hospital departments: directory, staff & ward assignment, outpatient appointments, inter-department referrals."""
from datetime import datetime, timedelta

from flask import abort, flash, g, redirect, render_template, request, url_for

from .models import Appointment, Bed, Department, Hospital, Patient, Referral, Stay, Task, User, Ward, db, now
from .views import audit, bp, login_required, _dept_id

# (name, code, category)
DEFAULT_DEPARTMENTS = [
    ("Emergency", "ED", "Clinical"), ("Outpatient (OPD)", "OPD", "Clinical"), ("General Medicine", "MED", "Clinical"),
    ("Surgery", "SUR", "Clinical"), ("Maternity & Obstetrics", "OBG", "Clinical"), ("Paediatrics", "PAE", "Clinical"),
    ("Intensive Care (ICU)", "ICU", "Clinical"), ("Cardiology", "CAR", "Clinical"), ("Orthopaedics", "ORT", "Clinical"),
    ("Oncology", "ONC", "Clinical"), ("Psychiatry", "PSY", "Clinical"), ("Ophthalmology", "EYE", "Clinical"),
    ("ENT", "ENT", "Clinical"), ("Dental", "DEN", "Clinical"), ("Radiology", "RAD", "Diagnostic"),
    ("Laboratory", "LAB", "Diagnostic"), ("Pharmacy", "PHA", "Support"), ("Physiotherapy", "PHY", "Support"),
    ("Nutrition & Dietetics", "DIE", "Support"), ("Billing & Records", "REC", "Support"),
]
CATEGORIES = ["Clinical", "Diagnostic", "Support"]
APPT_STATUSES = ["scheduled", "arrived", "completed", "cancelled", "no-show"]
URGENCIES = ["routine", "urgent", "emergency"]


def seed_departments(hospital_id):
    """Give one hospital the standard department list and attach wards/staff whose names match."""
    if Department.query.filter_by(hospital_id=hospital_id).execution_options(skip_scope=True).first():
        return
    rows = {}
    for name, code, cat in DEFAULT_DEPARTMENTS:
        d = Department(hospital_id=hospital_id, name=name, code=code, category=cat)
        db.session.add(d); rows[code] = d
    db.session.flush()
    alias = {"emergency": "ED", "outpatient": "OPD", "general": "MED", "medical": "MED", "surg": "SUR", "matern": "OBG",
             "paed": "PAE", "pedi": "PAE", "icu": "ICU", "intensive": "ICU"}
    for w in Ward.query.filter_by(hospital_id=hospital_id).execution_options(skip_scope=True):
        low = w.name.lower()
        code = next((c for k, c in alias.items() if k in low), None)
        if code and not w.department_id:
            w.department_id = rows[code].id
    db.session.commit()


def seed_all_departments():
    for h in Hospital.query.all():
        seed_departments(h.id)


def _own(model, raw):
    try:
        obj = db.session.get(model, int(raw))
    except (TypeError, ValueError):
        return None
    return obj if obj and obj.hospital_id == g.space_id else None


def _patient_by_mrn(mrn):
    return Patient.query.filter_by(mrn=(mrn or "").strip()).first()


def _doctors():
    return User.query.filter(User.hospital_id == g.space_id, User.active.is_(True),
                             User.role.in_(["admin", "clinician"])).order_by(User.name).all()


def _active_depts():
    return Department.query.filter_by(active=True).order_by(Department.name).all()


# ---------- directory ----------
@bp.route("/departments")
@login_required()
def departments():
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    cards = []
    for d in Department.query.order_by(Department.category, Department.name).all():
        beds = sum(len(w.beds) for w in d.wards)
        occ = sum(1 for w in d.wards for b in w.beds if b.stay)
        cards.append({
            "d": d, "beds": beds, "occ": occ, "staff": sum(1 for u in d.staff if u.active),
            "appts": Appointment.query.filter(Appointment.department_id == d.id, Appointment.at >= today,
                                              Appointment.at < today + timedelta(days=1),
                                              Appointment.status.in_(["scheduled", "arrived"])).count(),
            "refs": Referral.query.filter_by(to_dept_id=d.id, status="pending").count()})
    return render_template("departments.html", cards=cards, categories=CATEGORIES)


@bp.route("/departments/new", methods=["POST"])
@login_required({"admin"})
def department_new():
    f = request.form
    name = f.get("name", "").strip()
    if not name or Department.query.filter(db.func.lower(Department.name) == name.lower()).first():
        flash("Enter a unique department name.", "error")
    else:
        d = Department(hospital_id=g.space_id, name=name[:120], code=f.get("code", "").strip().upper()[:12] or None,
                       category=f.get("category") if f.get("category") in CATEGORIES else "Clinical")
        db.session.add(d); db.session.commit()
        audit("department_create", f"department:{d.id}", name)
        flash(f"Department “{name}” added.")
    return redirect(url_for("main.departments"))


@bp.route("/departments/<int:did>")
@login_required()
def department(did):
    d = db.get_or_404(Department, did)
    since = now() - timedelta(hours=12)
    stays = [s for w in d.wards for b in w.beds for s in [b.stay] if s]
    appts = Appointment.query.filter(Appointment.department_id == d.id, Appointment.at >= since) \
        .order_by(Appointment.at).limit(30).all()
    incoming = Referral.query.filter_by(to_dept_id=d.id).order_by(Referral.created_at.desc()).limit(20).all()
    outgoing = Referral.query.filter_by(from_dept_id=d.id).order_by(Referral.created_at.desc()).limit(20).all()
    free_wards = Ward.query.filter(Ward.department_id.is_(None)).order_by(Ward.name).all()
    return render_template("department.html", d=d, stays=stays, appts=appts, incoming=incoming, outgoing=outgoing,
                           free_wards=free_wards, categories=CATEGORIES, staff=[u for u in d.staff if u.active])


@bp.route("/departments/<int:did>/edit", methods=["POST"])
@login_required({"admin"})
def department_edit(did):
    d = db.get_or_404(Department, did)
    f = request.form
    d.head_name = f.get("head_name", "").strip()[:120] or None
    d.location = f.get("location", "").strip()[:120] or None
    d.phone = f.get("phone", "").strip()[:50] or None
    if f.get("category") in CATEGORIES:
        d.category = f["category"]
    d.active = f.get("active") == "on"
    db.session.commit()
    audit("department_edit", f"department:{d.id}", d.name)
    flash("Department updated.")
    return redirect(url_for("main.department", did=d.id))


@bp.route("/departments/<int:did>/ward", methods=["POST"])
@login_required({"admin"})
def department_ward(did):
    d = db.get_or_404(Department, did)
    w = _own(Ward, request.form.get("ward_id"))
    if not w:
        abort(404)
    w.department_id = None if request.form.get("remove") else d.id
    db.session.commit()
    audit("ward_department", f"ward:{w.id}", f"{w.name} -> {d.name}" if w.department_id else f"{w.name} unassigned")
    return redirect(url_for("main.department", did=d.id))


@bp.route("/admin/users/<int:uid>/department", methods=["POST"])
@login_required({"admin"})
def admin_user_department(uid):
    u = db.get_or_404(User, uid)
    if u.hospital_id != g.space_id:
        abort(404)
    u.department_id = _dept_id(request.form.get("department_id"))
    db.session.commit()
    audit("user_department", f"user:{u.id}", u.department.name if u.department else "none")
    return redirect(url_for("main.admin_users"))


# ---------- appointments ----------
@bp.route("/appointments", methods=["GET", "POST"])
@login_required()
def appointments():
    if request.method == "POST":
        f = request.form
        p, d = _patient_by_mrn(f.get("mrn")), _own(Department, f.get("department_id"))
        try:
            at = datetime.strptime(f.get("at", ""), "%Y-%m-%dT%H:%M")
        except ValueError:
            at = None
        doc = _own(User, f.get("doctor_id")) if f.get("doctor_id") else None
        if not p:
            flash("No patient with that MRN.", "error")
        elif not d or not at:
            flash("Choose a department and a date/time.", "error")
        else:
            db.session.add(Appointment(patient_id=p.id, department_id=d.id, doctor_id=doc.id if doc else None, at=at,
                                       reason=f.get("reason", "").strip()[:300], created_by=g.user.id))
            db.session.commit()
            audit("appointment_create", f"patient:{p.id}", d.name)
            flash(f"Appointment booked: {p.full_name}, {d.name}, {at.strftime('%d %b %H:%M')}.")
        return redirect(url_for("main.appointments"))
    q = Appointment.query
    dept = request.args.get("department_id", type=int)
    view = request.args.get("view", "upcoming")
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    if dept:
        q = q.filter(Appointment.department_id == dept)
    if view == "today":
        q = q.filter(Appointment.at >= today, Appointment.at < today + timedelta(days=1))
    elif view == "past":
        q = q.filter(Appointment.at < today)
    else:
        q = q.filter(Appointment.at >= today)
    rows = q.order_by(Appointment.at.desc() if view == "past" else Appointment.at).limit(200).all()
    return render_template("appointments.html", rows=rows, departments=_active_depts(), doctors=_doctors(),
                           dept=dept, view=view, statuses=APPT_STATUSES, mrn=request.args.get("mrn", ""))


@bp.route("/appointments/<int:aid>/status", methods=["POST"])
@login_required()
def appointment_status(aid):
    a = db.get_or_404(Appointment, aid)
    s = request.form.get("status")
    if s not in APPT_STATUSES:
        abort(400)
    a.status = s
    db.session.commit()
    audit("appointment_status", f"appointment:{a.id}", s)
    return redirect(request.referrer or url_for("main.appointments"))


# ---------- referrals ----------
@bp.route("/referrals", methods=["GET", "POST"])
@login_required()
def referrals():
    if request.method == "POST":
        f = request.form
        p, to = _patient_by_mrn(f.get("mrn")), _own(Department, f.get("to_dept_id"))
        frm = _own(Department, f.get("from_dept_id")) if f.get("from_dept_id") else None
        reason = f.get("reason", "").strip()
        if not p:
            flash("No patient with that MRN.", "error")
        elif not to or not reason:
            flash("Choose the receiving department and give a reason.", "error")
        elif frm and frm.id == to.id:
            flash("Pick two different departments.", "error")
        else:
            urg = f.get("urgency") if f.get("urgency") in URGENCIES else "routine"
            r = Referral(patient_id=p.id, from_dept_id=frm.id if frm else None, to_dept_id=to.id, urgency=urg,
                         reason=reason[:400], created_by=g.user.id)
            db.session.add(r)
            if urg != "routine":
                db.session.add(Task(patient_id=p.id, text=f"{urg.upper()} referral to {to.name}: {reason}"[:300],
                                    priority="urgent", created_by=g.user.id))
            db.session.commit()
            audit("referral_create", f"patient:{p.id}", f"{frm.name if frm else '-'} -> {to.name} ({urg})")
            flash(f"{p.full_name} referred to {to.name}.")
        return redirect(url_for("main.referrals"))
    show = request.args.get("show", "open")
    q = Referral.query
    if show == "open":
        q = q.filter(Referral.status.in_(["pending", "accepted"]))
    rows = q.order_by(Referral.status.desc(), Referral.created_at.desc()).limit(200).all()
    rows.sort(key=lambda r: (URGENCIES[::-1].index(r.urgency) if r.urgency in URGENCIES else 9, r.created_at), reverse=False)
    return render_template("referrals.html", rows=rows, departments=_active_depts(), show=show,
                           mrn=request.args.get("mrn", ""))


@bp.route("/referrals/<int:rid>/<action>", methods=["POST"])
@login_required({"admin", "clinician"})
def referral_action(rid, action):
    r = db.get_or_404(Referral, rid)
    new = {"accept": "accepted", "complete": "completed", "decline": "declined"}.get(action)
    if not new:
        abort(404)
    r.status, r.responded_at = new, now()
    r.response_note = request.form.get("note", "").strip()[:300] or r.response_note
    db.session.commit()
    audit(f"referral_{new}", f"referral:{r.id}", r.to_dept.name)
    return redirect(request.referrer or url_for("main.referrals"))
