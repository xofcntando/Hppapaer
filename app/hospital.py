"""Hospital workflow: ward/bed board, medication chart (MAR), clinical task list."""
from datetime import datetime, timedelta

from flask import flash, g, redirect, render_template, request, url_for, abort

from flask import has_request_context, session
from sqlalchemy import event
from sqlalchemy.orm import Session, with_loader_criteria

from .models import (TheatreBooking, Incident, Visitor, Equipment, Vaccination, Note, PatientFlag, Triage, Charge, LabOrder, Payment, Shift, StockItem, Vitals, Appointment, Department, Referral, Attachment, AuditLog, Bed, Hospital, MedDose, MedOrder, Patient, Stay, Submission, Task, User, Ward,
                     db, now)
from .views import SIGN_ROLES, audit, bp, login_required

# ---------- spaces: every hospital only ever sees its own rows ----------
SCOPED = (Patient, Ward, Task, Submission, Attachment, MedOrder, AuditLog, Department, Appointment, Referral,
          Vitals, LabOrder, Charge, Payment, StockItem, Shift, Note, PatientFlag, Triage,
          TheatreBooking, Incident, Visitor, Equipment, Vaccination)


@event.listens_for(Session, "do_orm_execute")
def _scope_to_space(state):
    if not state.is_select or state.execution_options.get("skip_scope") or not has_request_context():
        return
    sid = g.get("space_id")
    if not sid:
        return
    for cls in SCOPED:
        state.statement = state.statement.options(
            with_loader_criteria(cls, lambda c: c.hospital_id == sid, include_aliases=True))


@event.listens_for(Session, "before_flush")
def _stamp_space(session_, ctx, instances):
    if not has_request_context() or not g.get("space_id"):
        return
    for obj in session_.new:
        if isinstance(obj, SCOPED) and obj.hospital_id is None:
            obj.hospital_id = g.space_id


def _own_bed(bed):
    if bed.ward.hospital_id != g.space_id:
        abort(404)
    return bed


STATUSES = ["stable", "watch", "critical"]


def _back(default="main.beds"):
    return redirect(request.referrer or url_for(default))


def allergy_text(pid):
    for sub in Submission.query.filter_by(patient_id=pid).order_by(Submission.created_at.desc()):
        if sub.template.slug == "admission" and sub.status != "draft":
            a = (sub.data.get("allergies") or "").strip()
            return "" if a.lower() in ("", "none", "no", "nil", "n/a", "nkda", "no known allergies") else a
    return ""


def overdue_tasks():
    return Task.query.filter(Task.done_at.is_(None), Task.due_at.isnot(None), Task.due_at < now()).count()


@bp.app_context_processor
def hospital_ctx():
    n = overdue_tasks() if g.get("user") else 0
    return {"overdue_count": n}


# ---------- ward & bed board ----------
@bp.route("/beds")
@login_required()
def beds():
    wards = Ward.query.order_by(Ward.name).all()
    total = sum(len(w.beds) for w in wards)
    occ = sum(1 for w in wards for b in w.beds if b.stay)
    return render_template("beds.html", wards=wards, total=total, occ=occ)


@bp.route("/beds/admit", methods=["POST"])
@login_required()
def bed_admit():
    bed = _own_bed(db.get_or_404(Bed, int(request.form["bed_id"])))
    p = Patient.query.filter_by(mrn=request.form.get("mrn", "").strip()).first()
    if not p:
        flash("No patient with that MRN.", "error")
    elif bed.stay:
        flash("That bed is already occupied.", "error")
    elif Stay.query.filter_by(patient_id=p.id, discharged_at=None).first():
        flash(f"{p.full_name} is already admitted to a bed.", "error")
    else:
        db.session.add(Stay(patient_id=p.id, bed_id=bed.id, reason=request.form.get("reason", "").strip()[:300]))
        db.session.commit()
        audit("bed_admit", f"patient:{p.id}", f"{bed.ward.name} {bed.label}")
        flash(f"{p.full_name} admitted to {bed.ward.name} · {bed.label}.")
    return _back()


@bp.route("/stays/<int:sid>/<action>", methods=["POST"])
@login_required()
def stay_action(sid, action):
    s = db.get_or_404(Stay, sid)
    if s.patient is None or s.discharged_at:
        abort(400)
    if action == "discharge":
        if g.user.role not in SIGN_ROLES:
            abort(403)
        s.discharged_at = now()
        s.discharge_note = request.form.get("note", "").strip()[:300]
        audit("bed_discharge", f"patient:{s.patient_id}", s.discharge_note)
        flash(f"{s.patient.full_name} discharged.")
    elif action == "transfer":
        nb = _own_bed(db.get_or_404(Bed, int(request.form["bed_id"])))
        if nb.stay:
            flash("Target bed is occupied.", "error")
        else:
            audit("bed_transfer", f"patient:{s.patient_id}", f"{s.bed.ward.name} {s.bed.label} -> {nb.ward.name} {nb.label}")
            s.discharged_at = now(); s.discharge_note = f"Transferred to {nb.ward.name} {nb.label}"
            db.session.add(Stay(patient_id=s.patient_id, bed_id=nb.id, reason=s.reason, status=s.status))
            flash("Patient transferred.")
    elif action == "status" and request.form.get("status") in STATUSES:
        s.status = request.form["status"]
        audit("bed_status", f"patient:{s.patient_id}", s.status)
    db.session.commit()
    return _back()


@bp.route("/wards/new", methods=["POST"])
@login_required({"admin"})
def ward_new():
    name = request.form.get("name", "").strip()
    count = max(1, min(60, int(request.form.get("beds") or 1)))
    if not name or Ward.query.filter_by(name=name).first():
        flash("Enter a unique ward name.", "error")
    else:
        w = Ward(name=name)
        w.beds = [Bed(label=f"Bed {i}") for i in range(1, count + 1)]
        db.session.add(w); db.session.commit()
        audit("ward_create", f"ward:{w.id}", f"{name} x{count}")
        flash(f"Ward “{name}” created with {count} beds.")
    return _back()


@bp.route("/wards/<int:wid>/bed", methods=["POST"])
@login_required({"admin"})
def ward_add_bed(wid):
    w = db.get_or_404(Ward, wid)  # scoped to this space
    db.session.add(Bed(ward_id=w.id, label=request.form.get("label", "").strip() or f"Bed {len(w.beds) + 1}"))
    db.session.commit()
    return _back()


# ---------- medication chart ----------
@bp.route("/patients/<int:pid>/meds", methods=["GET", "POST"])
@login_required()
def meds(pid):
    p = db.get_or_404(Patient, pid)
    allergy = allergy_text(pid)
    if request.method == "POST":
        if g.user.role not in SIGN_ROLES:
            abort(403)
        f = request.form
        drug = f.get("drug", "").strip()
        hit = allergy and any(w and w in allergy.lower() for w in drug.lower().split())
        if hit and not f.get("override"):
            flash(f"ALLERGY WARNING: chart lists “{allergy}”. Tick the override box to prescribe {drug} anyway.", "error")
        elif drug and f.get("dose", "").strip():
            db.session.add(MedOrder(patient_id=pid, drug=drug, dose=f["dose"].strip(), route=f.get("route", "PO"),
                                    interval_h=int(f.get("interval_h") or 0), ordered_by=g.user.id))
            db.session.commit()
            audit("med_order", f"patient:{pid}", f"{drug} {f['dose']}" + (" (allergy override)" if hit else ""))
            flash(f"{drug} ordered.")
        return redirect(url_for("main.meds", pid=pid))
    orders = MedOrder.query.filter_by(patient_id=pid).order_by(MedOrder.active.desc(), MedOrder.ordered_at.desc()).all()
    stay = Stay.query.filter_by(patient_id=pid, discharged_at=None).first()
    return render_template("meds.html", p=p, orders=orders, allergy=allergy, stay=stay, now=now())


@bp.route("/meds/<int:oid>/give", methods=["POST"])
@login_required(SIGN_ROLES)
def med_give(oid):
    o = db.get_or_404(MedOrder, oid)
    outcome = request.form.get("outcome", "given")
    lg = o.last_given
    if (outcome == "given" and o.interval_h and lg and not request.form.get("force")
            and now() - lg.at < timedelta(hours=o.interval_h / 2)):
        flash(f"{o.drug} was given {int((now() - lg.at).total_seconds() // 60)} min ago. Use “Give anyway” if intended.", "error")
    elif o.active:
        db.session.add(MedDose(order_id=o.id, outcome=outcome if outcome in ("given", "held", "refused") else "given",
                               note=request.form.get("note", "").strip()[:300], by=g.user.id))
        db.session.commit()
        audit("med_" + outcome, f"patient:{o.patient_id}", f"{o.drug} {o.dose}")
    return redirect(url_for("main.meds", pid=o.patient_id))


@bp.route("/meds/<int:oid>/stop", methods=["POST"])
@login_required(SIGN_ROLES)
def med_stop(oid):
    o = db.get_or_404(MedOrder, oid)
    o.active = False
    db.session.commit()
    audit("med_stop", f"patient:{o.patient_id}", o.drug)
    return redirect(url_for("main.meds", pid=o.patient_id))


# ---------- tasks ----------
@bp.route("/tasks", methods=["GET", "POST"])
@login_required()
def tasks():
    if request.method == "POST":
        f = request.form
        p = Patient.query.filter_by(mrn=f.get("mrn", "").strip()).first() if f.get("mrn", "").strip() else None
        if f.get("mrn", "").strip() and not p:
            flash("No patient with that MRN.", "error")
        elif f.get("text", "").strip():
            due = None
            if f.get("due"):
                due = datetime.strptime(f["due"], "%Y-%m-%dT%H:%M")
            db.session.add(Task(text=f["text"].strip()[:300], patient_id=p.id if p else None, due_at=due,
                                priority=f.get("priority", "normal"), created_by=g.user.id))
            db.session.commit()
            flash("Task added.")
        return redirect(url_for("main.tasks"))
    open_ = Task.query.filter(Task.done_at.is_(None)).order_by(Task.priority.desc(), Task.due_at.is_(None), Task.due_at).all()
    done = Task.query.filter(Task.done_at.isnot(None)).order_by(Task.done_at.desc()).limit(15).all()
    return render_template("tasks.html", open_=open_, done=done, now=now())


@bp.route("/tasks/<int:tid>/done", methods=["POST"])
@login_required()
def task_done(tid):
    t = db.get_or_404(Task, tid)
    if not t.done_at:
        t.done_at = now(); t.done_by = g.user.id
        db.session.commit()
    return _back("main.tasks")


# ---------- spaces management (platform admin) ----------
@bp.route("/spaces")
@login_required({"platform"})
def spaces():
    rows = []
    for hsp in Hospital.query.order_by(Hospital.name).all():
        q = lambda m: db.session.execute(db.select(db.func.count()).select_from(m).where(m.hospital_id == hsp.id)
                                         .execution_options(skip_scope=True)).scalar()
        rows.append({"h": hsp, "patients": q(Patient), "staff": q(User), "beds": db.session.execute(
            db.select(db.func.count()).select_from(Bed).join(Ward).where(Ward.hospital_id == hsp.id)
            .execution_options(skip_scope=True)).scalar()})
    return render_template("spaces.html", rows=rows)


@bp.route("/spaces/new", methods=["POST"])
@login_required({"platform"})
def space_new():
    import secrets as _s
    f = request.form
    name, email, admin_name = f.get("name", "").strip(), f.get("email", "").strip().lower(), f.get("admin_name", "").strip()
    if not name or not email or "@" not in email or not admin_name:
        flash("Enter the hospital name and its administrator's name and email.", "error")
    elif Hospital.query.filter_by(name=name).first():
        flash("A space with that name already exists.", "error")
    elif User.query.filter_by(email=email).first():
        flash("That email is already used by another account.", "error")
    else:
        hsp = Hospital(name=name); db.session.add(hsp); db.session.flush()
        w = Ward(name="General Ward", hospital_id=hsp.id); w.beds = [Bed(label=f"Bed {i}") for i in range(1, 9)]
        pw = _s.token_urlsafe(9)
        u = User(email=email, name=admin_name, role="admin", hospital_id=hsp.id, must_change_password=True)
        u.set_password(pw)
        db.session.add_all([w, u]); db.session.commit()
        from .departments import seed_departments
        seed_departments(hsp.id)
        audit("space_create", f"hospital:{hsp.id}", name)
        flash(f"“{name}” created. Its administrator signs in with {email} / temporary password {pw} "
              "(shown once, they must change it at first sign-in).")
    return redirect(url_for("main.spaces"))


@bp.route("/spaces/<int:hid>/enter", methods=["POST"])
@login_required({"platform"})
def space_enter(hid):
    hsp = db.get_or_404(Hospital, hid)
    session["space"] = hsp.id
    return redirect(url_for("main.dashboard"))


@bp.route("/spaces/exit", methods=["POST"])
@login_required({"platform"})
def space_exit():
    session.pop("space", None)
    return redirect(url_for("main.spaces"))
