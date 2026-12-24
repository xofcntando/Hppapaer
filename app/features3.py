"""Theatre bookings, incident reports, visitor log, equipment register, vaccinations, 'More' hub."""
from datetime import date, datetime, timedelta

from flask import abort, flash, g, redirect, render_template, request, url_for

from .models import (Department, Equipment, Incident, Patient, TheatreBooking, User, Vaccination, Visitor, db, now)
from .views import audit, bp, login_required
from .departments import _active_depts, _doctors, _own

THEATRES = ["Theatre 1", "Theatre 2", "Theatre 3", "Maternity theatre", "Minor procedures"]
INCIDENT_KINDS = ["Patient fall", "Medication error", "Near miss", "Equipment failure", "Infection control", "Security",
                  "Needle-stick injury", "Complaint", "Other"]


def _dt(v):
    try:
        return datetime.strptime(v, "%Y-%m-%dT%H:%M")
    except (TypeError, ValueError):
        return None


def _d(v):
    try:
        return datetime.strptime(v, "%Y-%m-%d").date() if v else None
    except ValueError:
        return None


def _mrn(v):
    return Patient.query.filter_by(mrn=(v or "").strip()).first()


@bp.route("/more")
@login_required()
def more():
    return render_template("more.html")


# ---------- theatre ----------
@bp.route("/theatre", methods=["GET", "POST"])
@login_required()
def theatre():
    if request.method == "POST":
        if g.user.role not in ("admin", "clinician"):
            abort(403)
        f = request.form
        p, s, e = _mrn(f.get("mrn")), _dt(f.get("start")), _dt(f.get("end"))
        th = f.get("theatre", "").strip()[:60]
        if not p or not f.get("procedure", "").strip() or not s or not e or not th:
            flash("Patient MRN, theatre, procedure and times are required.", "error")
        elif e <= s:
            flash("The end time must be after the start.", "error")
        else:
            clash = TheatreBooking.query.filter(TheatreBooking.theatre == th, TheatreBooking.status.in_(["booked", "in progress"]),
                                                TheatreBooking.start < e, TheatreBooking.end > s).first()
            sur = _own(User, f.get("surgeon_id")) if f.get("surgeon_id") else None
            sclash = sur and TheatreBooking.query.filter(TheatreBooking.surgeon_id == sur.id, TheatreBooking.status.in_(["booked", "in progress"]),
                                                         TheatreBooking.start < e, TheatreBooking.end > s).first()
            if clash:
                flash(f"{th} is already booked {clash.start:%H:%M}-{clash.end:%H:%M} on {clash.start:%d %b}.", "error")
            elif sclash:
                flash(f"{sur.name} already has a case at that time.", "error")
            else:
                db.session.add(TheatreBooking(patient_id=p.id, theatre=th, procedure=f["procedure"].strip()[:200],
                                              surgeon_id=sur.id if sur else None, start=s, end=e, notes=f.get("notes", "").strip()[:300]))
                db.session.commit(); audit("theatre_book", f"patient:{p.id}", f"{th} {s:%d %b %H:%M}")
                flash(f"Booked {th} for {p.full_name}.")
        return redirect(url_for("main.theatre"))
    today = datetime.combine(date.today(), datetime.min.time())
    view = request.args.get("view", "upcoming")
    q = TheatreBooking.query
    q = q.filter(TheatreBooking.start < today + timedelta(days=1)) if view == "past" else q.filter(TheatreBooking.start >= today)
    rows = q.order_by(TheatreBooking.start.desc() if view == "past" else TheatreBooking.start).limit(150).all()
    return render_template("theatre.html", rows=rows, theatres=THEATRES, doctors=_doctors(), view=view)


@bp.route("/theatre/<int:bid>/<status>", methods=["POST"])
@login_required({"admin", "clinician"})
def theatre_status(bid, status):
    b = db.get_or_404(TheatreBooking, bid)
    if status not in ("booked", "in progress", "done", "cancelled"):
        abort(404)
    b.status = status
    db.session.commit(); audit("theatre_status", f"booking:{b.id}", status)
    return redirect(url_for("main.theatre"))


# ---------- incidents ----------
@bp.route("/incidents", methods=["GET", "POST"])
@login_required()
def incidents():
    if request.method == "POST":
        f = request.form
        kind = f.get("kind") if f.get("kind") in INCIDENT_KINDS else "Other"
        p = _mrn(f.get("mrn")) if f.get("mrn", "").strip() else None
        if not f.get("description", "").strip():
            flash("Describe what happened.", "error")
        elif f.get("mrn", "").strip() and not p:
            flash("No patient with that MRN (leave blank if none involved).", "error")
        else:
            db.session.add(Incident(kind=kind, severity=f.get("severity") if f.get("severity") in ("low", "medium", "high") else "low",
                                    location=f.get("location", "").strip()[:120], patient_id=p.id if p else None,
                                    description=f["description"].strip()[:4000], by=g.user.id))
            db.session.commit(); audit("incident", "incident", kind); flash("Incident reported. Thank you.")
        return redirect(url_for("main.incidents"))
    q = Incident.query
    if g.user.role != "admin":
        q = q.filter(Incident.by == g.user.id)  # staff see their own; admins review all
    rows = q.order_by(Incident.at.desc()).limit(200).all()
    return render_template("incidents.html", rows=rows, kinds=INCIDENT_KINDS)


@bp.route("/incidents/<int:iid>/review", methods=["POST"])
@login_required({"admin"})
def incident_review(iid):
    i = db.get_or_404(Incident, iid)
    st = request.form.get("status")
    if st in ("open", "reviewing", "closed"):
        i.status = st
        i.resolution = request.form.get("resolution", "").strip()[:400] or i.resolution
        db.session.commit(); audit("incident_review", f"incident:{i.id}", st)
    return redirect(url_for("main.incidents"))


# ---------- visitors ----------
@bp.route("/visitors", methods=["GET", "POST"])
@login_required()
def visitors():
    if request.method == "POST":
        f = request.form
        p = _mrn(f.get("mrn"))
        if not p or not f.get("name", "").strip():
            flash("Enter the patient MRN and the visitor's name.", "error")
        else:
            db.session.add(Visitor(patient_id=p.id, name=f["name"].strip()[:150], relation=f.get("relation", "").strip()[:60],
                                   id_ref=f.get("id_ref", "").strip()[:60]))
            db.session.commit(); audit("visitor_in", f"patient:{p.id}", f["name"].strip()[:60]); flash("Visitor signed in.")
        return redirect(url_for("main.visitors"))
    inside = Visitor.query.filter(Visitor.time_out.is_(None)).order_by(Visitor.time_in).all()
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    gone = Visitor.query.filter(Visitor.time_out.isnot(None), Visitor.time_in >= today).order_by(Visitor.time_out.desc()).limit(40).all()
    return render_template("visitors.html", inside=inside, gone=gone)


@bp.route("/visitors/<int:vid>/out", methods=["POST"])
@login_required()
def visitor_out(vid):
    v = db.get_or_404(Visitor, vid)
    v.time_out = v.time_out or now()
    db.session.commit(); audit("visitor_out", f"patient:{v.patient_id}")
    return redirect(url_for("main.visitors"))


# ---------- equipment ----------
@bp.route("/equipment", methods=["GET", "POST"])
@login_required()
def equipment():
    if request.method == "POST":
        if g.user.role != "admin":
            abort(403)
        f = request.form
        dept = _own(Department, f.get("department_id")) if f.get("department_id") else None
        if not f.get("name", "").strip():
            flash("Enter the equipment name.", "error")
        else:
            db.session.add(Equipment(name=f["name"].strip()[:150], tag=f.get("tag", "").strip()[:40], location=f.get("location", "").strip()[:120],
                                     department_id=dept.id if dept else None, next_service=_d(f.get("next_service"))))
            db.session.commit(); audit("equipment_add", "equipment", f["name"].strip()[:60]); flash("Equipment added.")
        return redirect(url_for("main.equipment"))
    items = Equipment.query.order_by(Equipment.name).all()
    return render_template("equipment.html", items=items, today=date.today(), soon=date.today() + timedelta(days=30), departments=_active_depts())


@bp.route("/equipment/<int:eid>/update", methods=["POST"])
@login_required()
def equipment_update(eid):
    e = db.get_or_404(Equipment, eid)
    st = request.form.get("status")
    if st in ("in service", "maintenance", "out of order"):
        e.status = st
    if request.form.get("serviced") and g.user.role in ("admin", "clinician"):
        e.next_service = date.today() + timedelta(days=int(request.form.get("interval") or 180)); e.status = "in service"
    db.session.commit(); audit("equipment_update", f"equipment:{e.id}", e.status)
    return redirect(url_for("main.equipment"))


# ---------- vaccinations ----------
@bp.route("/patients/<int:pid>/vaccines", methods=["GET", "POST"])
@login_required()
def vaccines(pid):
    p = db.get_or_404(Patient, pid)
    if request.method == "POST":
        f = request.form
        given = _d(f.get("given_on"))
        if not f.get("vaccine", "").strip() or not given:
            flash("Vaccine and date given are required.", "error")
        else:
            db.session.add(Vaccination(patient_id=p.id, vaccine=f["vaccine"].strip()[:100], dose=f.get("dose", "").strip()[:30],
                                       given_on=given, next_due=_d(f.get("next_due")), batch=f.get("batch", "").strip()[:40], by=g.user.id))
            db.session.commit(); audit("vaccination", f"patient:{p.id}", f["vaccine"].strip()[:60]); flash("Vaccination recorded.")
        return redirect(url_for("main.vaccines", pid=p.id))
    rows = Vaccination.query.filter_by(patient_id=p.id).order_by(Vaccination.given_on.desc()).all()
    return render_template("vaccines.html", p=p, rows=rows, today=date.today())
