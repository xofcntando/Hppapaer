"""Notes, safety flags, triage queue, discharge summary, operations overview, CSV exports."""
import csv
import io
from datetime import date, timedelta

from flask import Response, abort, flash, g, redirect, render_template, request, url_for

from .models import (Appointment, Bed, Charge, Department, LabOrder, MedOrder, Note, Patient, PatientFlag, Payment,
                     Referral, Stay, StockItem, Task, Triage, Vitals, Ward, db, now)
from .views import audit, bp, login_required

NOTE_KINDS = ["progress", "nursing", "doctor round", "handover"]
FLAG_KINDS = ["Fall risk", "Isolation", "DNR / limits of care", "Diabetic", "Pressure sore risk", "Aggressive / safety",
              "Language / interpreter", "Nil by mouth", "Other"]
TRIAGE = {1: ("Resuscitation", 0, "crit"), 2: ("Emergent", 10, "crit"), 3: ("Urgent", 30, "draft"),
          4: ("Less urgent", 60, "final"), 5: ("Non-urgent", 120, "")}


def _patient(pid):
    return db.get_or_404(Patient, pid)


def patient_flags(pid):
    return PatientFlag.query.filter_by(patient_id=pid, active=True).order_by(PatientFlag.at).all()


bp.add_app_template_global(patient_flags, "patient_flags")


# ---------- notes ----------
@bp.route("/patients/<int:pid>/notes", methods=["GET", "POST"])
@login_required()
def notes(pid):
    p = _patient(pid)
    if request.method == "POST":
        text = request.form.get("text", "").strip()
        kind = request.form.get("kind") if request.form.get("kind") in NOTE_KINDS else "progress"
        if not text:
            flash("Write something first.", "error")
        else:
            db.session.add(Note(patient_id=p.id, kind=kind, text=text[:5000], by=g.user.id))
            db.session.commit(); audit("note", f"patient:{p.id}", kind); flash("Note saved.")
        return redirect(url_for("main.notes", pid=p.id))
    rows = Note.query.filter(Note.patient_id == p.id, Note.kind != "discharge").order_by(Note.at.desc()).all()
    return render_template("notes.html", p=p, rows=rows, kinds=NOTE_KINDS, flag_kinds=FLAG_KINDS, flags=patient_flags(p.id))


@bp.route("/patients/<int:pid>/flags", methods=["POST"])
@login_required()
def flag_add(pid):
    p = _patient(pid)
    kind = request.form.get("kind")
    if kind in FLAG_KINDS:
        db.session.add(PatientFlag(patient_id=p.id, kind=kind, detail=request.form.get("detail", "").strip()[:200], by=g.user.id))
        db.session.commit(); audit("flag_add", f"patient:{p.id}", kind)
    return redirect(request.referrer or url_for("main.notes", pid=p.id))


@bp.route("/flags/<int:fid>/clear", methods=["POST"])
@login_required({"admin", "clinician"})
def flag_clear(fid):
    f = db.get_or_404(PatientFlag, fid)
    f.active = False
    db.session.commit(); audit("flag_clear", f"patient:{f.patient_id}", f.kind)
    return redirect(request.referrer or url_for("main.notes", pid=f.patient_id))


# ---------- triage queue ----------
@bp.route("/triage", methods=["GET", "POST"])
@login_required()
def triage():
    if request.method == "POST":
        f = request.form
        p = Patient.query.filter_by(mrn=f.get("mrn", "").strip()).first()
        cat = int(f["category"]) if f.get("category", "").isdigit() and 1 <= int(f["category"]) <= 5 else 3
        if not p or not f.get("complaint", "").strip():
            flash("Enter a valid MRN and the presenting complaint.", "error")
        else:
            db.session.add(Triage(patient_id=p.id, complaint=f["complaint"].strip()[:300], category=cat, by=g.user.id))
            if cat <= 2:
                db.session.add(Task(patient_id=p.id, priority="urgent", created_by=g.user.id,
                                    text=f"Triage {cat} ({TRIAGE[cat][0]}): see {p.full_name} immediately"))
            db.session.commit(); audit("triage", f"patient:{p.id}", f"cat {cat}"); flash(f"{p.full_name} added to the queue.")
        return redirect(url_for("main.triage"))
    waiting = Triage.query.filter_by(status="waiting").order_by(Triage.category, Triage.arrived_at).all()
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    done = Triage.query.filter(Triage.status != "waiting", Triage.arrived_at >= today).order_by(Triage.arrived_at.desc()).limit(30).all()
    return render_template("triage.html", waiting=waiting, done=done, T=TRIAGE, now=now())


@bp.route("/triage/<int:tid>/<status>", methods=["POST"])
@login_required()
def triage_status(tid, status):
    t = db.get_or_404(Triage, tid)
    if status not in ("seen", "admitted", "left"):
        abort(404)
    t.status = status
    t.seen_at = t.seen_at or now()
    db.session.commit(); audit(f"triage_{status}", f"triage:{t.id}")
    return redirect(url_for("main.triage"))


# ---------- discharge summary ----------
@bp.route("/patients/<int:pid>/discharge", methods=["GET", "POST"])
@login_required()
def discharge_summary(pid):
    p = _patient(pid)
    if request.method == "POST":
        if g.user.role not in ("admin", "clinician"):
            abort(403)
        f = request.form
        txt = (f"DIAGNOSIS: {f.get('diagnosis', '').strip()}\nTREATMENT: {f.get('treatment', '').strip()}\n"
               f"INSTRUCTIONS: {f.get('instructions', '').strip()}\nFOLLOW-UP: {f.get('followup', '').strip()}")
        db.session.add(Note(patient_id=p.id, kind="discharge", text=txt[:5000], by=g.user.id))
        db.session.commit(); audit("discharge_summary", f"patient:{p.id}"); flash("Discharge summary saved.")
        return redirect(url_for("main.discharge_summary", pid=p.id))
    stay = Stay.query.filter_by(patient_id=p.id).order_by(Stay.admitted_at.desc()).first()
    saved = Note.query.filter_by(patient_id=p.id, kind="discharge").order_by(Note.at.desc()).first()
    parts = {}
    if saved:
        for line in saved.text.split("\n"):
            k, _, v = line.partition(": ")
            parts[k] = v
    return render_template("discharge.html", p=p, stay=stay, saved=saved, parts=parts, flags=patient_flags(p.id),
                           meds=MedOrder.query.filter_by(patient_id=p.id, active=True).all(),
                           labs=LabOrder.query.filter_by(patient_id=p.id, status="resulted").order_by(LabOrder.resulted_at.desc()).limit(15).all(),
                           vit=Vitals.query.filter_by(patient_id=p.id).order_by(Vitals.at.desc()).first(),
                           org=g.get("space"))


# ---------- operations overview ----------
@bp.route("/overview")
@login_required({"admin", "clinician"})
def overview():
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    wards = Ward.query.all()
    beds = sum(len(w.beds) for w in wards)
    occ = sum(1 for w in wards for b in w.beds if b.stay)
    crit = sum(1 for w in wards for b in w.beds if b.stay and b.stay.status == "critical")
    ward_ids = [w.id for w in wards]
    bed_ids = [b.id for w in wards for b in w.beds]
    adm = Stay.query.filter(Stay.bed_id.in_(bed_ids), Stay.admitted_at >= today).count() if bed_ids else 0
    dis = Stay.query.filter(Stay.bed_id.in_(bed_ids), Stay.discharged_at >= today).count() if bed_ids else 0
    depts = []
    for d in Department.query.filter_by(active=True).order_by(Department.name).all():
        b = sum(len(w.beds) for w in d.wards)
        if b:
            depts.append({"d": d, "beds": b, "occ": sum(1 for w in d.wards for x in w.beds if x.stay)})
    charges = sum(c.total_cents for c in Charge.query.filter_by(voided=False))
    paid = sum(x.amount_cents for x in Payment.query)
    stock_low = [i for i in StockItem.query if i.qty <= i.reorder_level]
    expiring = [i for i in StockItem.query if i.expiry and i.expiry <= date.today() + timedelta(days=60)]
    waiting = Triage.query.filter_by(status="waiting").all()
    breached = [t for t in waiting if (now() - t.arrived_at).total_seconds() / 60 > TRIAGE[t.category][1]]
    overdue_meds = [o for o in MedOrder.query.filter_by(active=True) if o.next_due and o.next_due < now()]
    stats = {
        "beds": beds, "occ": occ, "crit": crit, "adm": adm, "dis": dis, "patients": Patient.query.count(),
        "appts": Appointment.query.filter(Appointment.at >= today, Appointment.at < today + timedelta(days=1)).count(),
        "labs": LabOrder.query.filter(LabOrder.status.in_(["ordered", "collected"])).count(),
        "stat_labs": LabOrder.query.filter(LabOrder.status.in_(["ordered", "collected"]), LabOrder.priority == "stat").count(),
        "refs": Referral.query.filter_by(status="pending").count(), "waiting": len(waiting), "breached": len(breached),
        "overdue_meds": len(overdue_meds), "outstanding": charges - paid,
        "tasks": Task.query.filter(Task.done_at.is_(None)).count(),
    }
    return render_template("overview.html", s=stats, depts=depts, low=stock_low, expiring=expiring)


# ---------- CSV exports (admin) ----------
def _csv(name, header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow([("'" + str(c) if isinstance(c, str) and c[:1] in "=+-@" else c) for c in r])  # block CSV formula injection
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={name}-{date.today()}.csv"})


@bp.route("/export/<what>")
@login_required({"admin"})
def export(what):
    if what == "patients":
        rows = [(p.mrn, p.first_name, p.last_name, p.dob, p.sex, p.phone, p.address, p.next_of_kin) for p in Patient.query.order_by(Patient.mrn)]
        out = _csv("patients", ["MRN", "First name", "Last name", "DOB", "Sex", "Phone", "Address", "Next of kin"], rows)
    elif what == "billing":
        rows = [(c.at.date(), c.patient.mrn, c.patient.full_name, c.description, c.qty, c.unit_cents / 100, c.total_cents / 100,
                 "void" if c.voided else "") for c in Charge.query.order_by(Charge.at)]
        out = _csv("charges", ["Date", "MRN", "Patient", "Description", "Qty", "Unit", "Total", "Voided"], rows)
    elif what == "stock":
        rows = [(i.name, i.qty, i.unit, i.reorder_level, i.expiry or "") for i in StockItem.query.order_by(StockItem.name)]
        out = _csv("stock", ["Item", "Qty", "Unit", "Reorder level", "Expiry"], rows)
    else:
        abort(404)
    audit("export", what)
    return out
