"""Clinical & operations extras: vitals with early-warning score, lab/imaging orders, billing, pharmacy stock, duty roster."""
from datetime import date, datetime, timedelta

from flask import abort, flash, g, redirect, render_template, request, url_for

from .models import (Charge, Department, LabOrder, Patient, Payment, Shift, Stay, StockItem, Task, User, Vitals, db, now)
from .views import audit, bp, login_required
from .departments import _active_depts, _own

COMMON_TESTS = {"Lab": ["Full blood count", "Urea & electrolytes", "Liver function", "Blood glucose", "HbA1c", "CRP",
                        "Malaria test", "HIV rapid test", "Urinalysis", "Blood culture", "Troponin", "Pregnancy test",
                        "Coagulation (INR)", "Blood group & crossmatch"],
                "Imaging": ["Chest X-ray", "Abdominal ultrasound", "Obstetric ultrasound", "CT head", "CT chest", "MRI",
                            "ECG", "Echocardiogram", "Limb X-ray"]}


def _int(v):
    try:
        return int(v) if v is not None and str(v).strip() != "" else None
    except (ValueError, TypeError):
        return None


def _float(v):
    try:
        return float(v) if v is not None and str(v).strip() != "" else None
    except (ValueError, TypeError):
        return None


def _cents(v):
    try:
        return int(round(float(str(v).replace(",", "")) * 100))
    except (ValueError, TypeError):
        return None


def money(c):
    return f"{(c or 0) / 100:,.2f}"


bp.add_app_template_filter(money, "money")


def _patient(pid):
    return db.get_or_404(Patient, pid)  # scoped to the current space


# ---------- vitals + early warning score (simplified NEWS2) ----------
def early_warning(v):
    s = 0
    def band(x, cuts):  # cuts: list of (upper_inclusive, points); last = default
        for hi, pts in cuts:
            if x <= hi:
                return pts
        return 0
    if v.rr is not None:
        s += band(v.rr, [(8, 3), (11, 1), (20, 0), (24, 2), (999, 3)])
    if v.spo2 is not None:
        s += band(v.spo2, [(91, 3), (93, 2), (95, 1), (100, 0)])
    if v.temp is not None:
        s += band(v.temp, [(35.0, 3), (36.0, 1), (38.0, 0), (39.0, 1), (60, 2)])
    if v.sys is not None:
        s += band(v.sys, [(90, 3), (100, 2), (110, 1), (219, 0), (999, 3)])
    if v.hr is not None:
        s += band(v.hr, [(40, 3), (50, 1), (90, 0), (110, 1), (130, 2), (999, 3)])
    if not v.alert:
        s += 3
    if v.on_o2:
        s += 2
    return s


def score_level(s):
    return "crit" if s >= 7 else ("draft" if s >= 5 else ("final" if s <= 2 else ""))


bp.add_app_template_filter(score_level, "score_level")


@bp.route("/patients/<int:pid>/vitals", methods=["GET", "POST"])
@login_required()
def vitals(pid):
    p = _patient(pid)
    if request.method == "POST":
        f = request.form
        v = Vitals(patient_id=p.id, temp=_float(f.get("temp")), hr=_int(f.get("hr")), rr=_int(f.get("rr")),
                   spo2=_int(f.get("spo2")), sys=_int(f.get("sys")), dia=_int(f.get("dia")),
                   alert=f.get("alert") != "off", on_o2=f.get("on_o2") == "on", note=f.get("note", "").strip()[:300],
                   by=g.user.id)
        if all(x is None for x in (v.temp, v.hr, v.rr, v.spo2, v.sys)):
            flash("Enter at least one measurement.", "error")
        else:
            v.score = early_warning(v)
            db.session.add(v)
            stay = next((s for s in Stay.query.filter_by(patient_id=p.id, discharged_at=None)), None)
            if stay and v.score >= 7 and stay.status != "critical":
                stay.status = "critical"
            elif stay and 5 <= v.score < 7 and stay.status == "stable":
                stay.status = "watch"
            if v.score >= 5:
                db.session.add(Task(patient_id=p.id, priority="urgent", created_by=g.user.id,
                                    text=f"Early-warning score {v.score}: review {p.full_name} now"))
            db.session.commit()
            audit("vitals", f"patient:{p.id}", f"score {v.score}")
            flash(f"Vitals saved. Early-warning score {v.score}" + (" - escalated, urgent task raised." if v.score >= 5 else "."))
        return redirect(url_for("main.vitals", pid=p.id))
    rows = Vitals.query.filter_by(patient_id=p.id).order_by(Vitals.at.desc()).limit(60).all()
    return render_template("vitals.html", p=p, rows=rows)


# ---------- lab & imaging ----------
@bp.route("/lab")
@login_required()
def lab():
    kind = request.args.get("kind")
    show = request.args.get("show", "open")
    q = LabOrder.query
    if kind in ("Lab", "Imaging"):
        q = q.filter_by(kind=kind)
    if show == "open":
        q = q.filter(LabOrder.status.in_(["ordered", "collected"]))
    rows = q.order_by(LabOrder.ordered_at.desc()).limit(200).all()
    pri = {"stat": 0, "urgent": 1, "routine": 2}
    if show == "open":
        rows.sort(key=lambda o: (pri.get(o.priority, 3), o.ordered_at))
    return render_template("lab.html", rows=rows, kind=kind, show=show, tests=COMMON_TESTS, p=None)


@bp.route("/lab/new", methods=["POST"])
@login_required({"admin", "clinician"})
def lab_new():
    f = request.form
    p = Patient.query.filter_by(mrn=f.get("mrn", "").strip()).first()
    test = f.get("test", "").strip()
    if not p or not test:
        flash("Enter a valid patient MRN and a test.", "error")
    else:
        o = LabOrder(patient_id=p.id, test=test[:150], kind="Imaging" if f.get("kind") == "Imaging" else "Lab",
                     priority=f.get("priority") if f.get("priority") in ("routine", "urgent", "stat") else "routine",
                     ordered_by=g.user.id)
        db.session.add(o)
        if o.priority == "stat":
            db.session.add(Task(patient_id=p.id, priority="urgent", created_by=g.user.id, text=f"STAT {o.test} for {p.full_name}"))
        db.session.commit()
        audit("lab_order", f"patient:{p.id}", f"{o.test} ({o.priority})")
        flash(f"{o.test} ordered for {p.full_name}.")
    return redirect(request.referrer or url_for("main.lab"))


@bp.route("/lab/<int:oid>/<action>", methods=["POST"])
@login_required()
def lab_action(oid, action):
    o = db.get_or_404(LabOrder, oid)
    if action == "collect" and o.status == "ordered":
        o.status = "collected"
    elif action == "cancel" and o.status in ("ordered", "collected") and g.user.role in ("admin", "clinician"):
        o.status = "cancelled"
    elif action == "result" and o.status in ("ordered", "collected"):
        txt = request.form.get("result", "").strip()
        if not txt:
            flash("Enter the result.", "error")
            return redirect(request.referrer or url_for("main.lab"))
        o.result, o.status = txt[:4000], "resulted"
        o.flag = request.form.get("flag") if request.form.get("flag") in ("normal", "abnormal", "critical") else "normal"
        o.resulted_by, o.resulted_at = g.user.id, now()
        if o.flag == "critical":
            db.session.add(Task(patient_id=o.patient_id, priority="urgent", created_by=g.user.id,
                                text=f"CRITICAL result: {o.test} for {o.patient.full_name}"))
    else:
        abort(400)
    db.session.commit()
    audit(f"lab_{action}", f"lab:{o.id}", o.test)
    return redirect(request.referrer or url_for("main.lab"))


@bp.route("/patients/<int:pid>/labs")
@login_required()
def patient_labs(pid):
    p = _patient(pid)
    rows = LabOrder.query.filter_by(patient_id=p.id).order_by(LabOrder.ordered_at.desc()).all()
    return render_template("lab.html", rows=rows, kind=None, show="all", tests=COMMON_TESTS, p=p)


# ---------- billing ----------
@bp.route("/patients/<int:pid>/billing", methods=["GET", "POST"])
@login_required()
def billing(pid):
    p = _patient(pid)
    if request.method == "POST":
        f = request.form
        if f.get("kind") == "payment":
            amt = _cents(f.get("amount", ""))
            if not amt or amt <= 0:
                flash("Enter a valid payment amount.", "error")
            else:
                db.session.add(Payment(patient_id=p.id, amount_cents=amt, method=f.get("method", "cash")[:30],
                                       note=f.get("note", "").strip()[:200], by=g.user.id))
                db.session.commit(); audit("payment", f"patient:{p.id}", money(amt)); flash("Payment recorded.")
        else:
            amt, qty = _cents(f.get("unit", "")), _int(f.get("qty")) or 1
            desc = f.get("description", "").strip()
            if not desc or amt is None or amt < 0 or not 0 < qty <= 10000:
                flash("Enter a description, quantity and price.", "error")
            else:
                db.session.add(Charge(patient_id=p.id, description=desc[:200], qty=qty, unit_cents=amt, by=g.user.id))
                db.session.commit(); audit("charge", f"patient:{p.id}", f"{desc} x{qty}"); flash("Charge added.")
        return redirect(url_for("main.billing", pid=p.id))
    charges = Charge.query.filter_by(patient_id=p.id).order_by(Charge.at.desc()).all()
    pays = Payment.query.filter_by(patient_id=p.id).order_by(Payment.at.desc()).all()
    billed = sum(c.total_cents for c in charges if not c.voided)
    paid = sum(x.amount_cents for x in pays)
    return render_template("billing.html", p=p, charges=charges, pays=pays, billed=billed, paid=paid, balance=billed - paid)


@bp.route("/charges/<int:cid>/void", methods=["POST"])
@login_required({"admin"})
def charge_void(cid):
    c = db.get_or_404(Charge, cid)
    c.voided = True
    db.session.commit(); audit("charge_void", f"charge:{c.id}", c.description)
    return redirect(request.referrer or url_for("main.billing", pid=c.patient_id))


# ---------- pharmacy / supply stock ----------
@bp.route("/pharmacy", methods=["GET", "POST"])
@login_required()
def pharmacy():
    if request.method == "POST":
        if g.user.role != "admin":
            abort(403)
        f = request.form
        name = f.get("name", "").strip()
        try:
            exp = datetime.strptime(f["expiry"], "%Y-%m-%d").date() if f.get("expiry") else None
        except ValueError:
            exp = None
        dept = _own(Department, f.get("department_id")) if f.get("department_id") else None
        if not name:
            flash("Enter an item name.", "error")
        else:
            db.session.add(StockItem(name=name[:150], unit=f.get("unit", "units").strip()[:30] or "units",
                                     qty=max(0, _int(f.get("qty")) or 0), reorder_level=max(0, _int(f.get("reorder")) or 0),
                                     expiry=exp, department_id=dept.id if dept else None))
            db.session.commit(); audit("stock_add", "stock", name); flash(f"{name} added to stock.")
        return redirect(url_for("main.pharmacy"))
    items = StockItem.query.order_by(StockItem.name).all()
    soon = date.today() + timedelta(days=60)
    return render_template("pharmacy.html", items=items, soon=soon, today=date.today(), departments=_active_depts(),
                           q=request.args.get("q", "").strip().lower())


@bp.route("/pharmacy/<int:iid>/adjust", methods=["POST"])
@login_required()
def stock_adjust(iid):
    it = db.get_or_404(StockItem, iid)
    d = _int(request.form.get("delta"))
    if not d:
        flash("Enter a non-zero quantity.", "error")
    elif it.qty + d < 0:
        flash(f"Only {it.qty} {it.unit} of {it.name} in stock.", "error")
    else:
        it.qty += d
        db.session.commit()
        audit("stock_adjust", f"stock:{it.id}", f"{it.name} {d:+d} -> {it.qty} ({request.form.get('reason', '')[:60]})")
    return redirect(url_for("main.pharmacy"))


@bp.route("/pharmacy/<int:iid>/delete", methods=["POST"])
@login_required({"admin"})
def stock_delete(iid):
    it = db.get_or_404(StockItem, iid)
    audit("stock_delete", f"stock:{it.id}", it.name)
    db.session.delete(it); db.session.commit()
    return redirect(url_for("main.pharmacy"))


# ---------- duty roster ----------
SHIFT_TIMES = {"day": (7, 19), "night": (19, 7), "on-call": (0, 24)}


@bp.route("/roster", methods=["GET", "POST"])
@login_required()
def roster():
    if request.method == "POST":
        if g.user.role != "admin":
            abort(403)
        f = request.form
        u = _own(User, f.get("user_id"))
        dept = _own(Department, f.get("department_id")) if f.get("department_id") else None
        kind = f.get("kind") if f.get("kind") in SHIFT_TIMES else "day"
        try:
            day = datetime.strptime(f["day"], "%Y-%m-%d")
        except (KeyError, ValueError):
            day = None
        if not u or not day:
            flash("Pick a staff member and a date.", "error")
        else:
            a, b = SHIFT_TIMES[kind]
            start = day + timedelta(hours=a)
            end = day + timedelta(hours=b) + (timedelta(days=1) if b <= a else timedelta())
            db.session.add(Shift(user_id=u.id, department_id=dept.id if dept else u.department_id, start=start, end=end, kind=kind))
            db.session.commit(); audit("shift_add", f"user:{u.id}", f"{kind} {day:%Y-%m-%d}"); flash("Shift added.")
        return redirect(url_for("main.roster", week=f.get("week", "")))
    try:
        base = datetime.strptime(request.args["week"], "%Y-%m-%d")
    except (KeyError, ValueError):
        base = datetime.combine(date.today(), datetime.min.time())
    monday = base - timedelta(days=base.weekday())
    dept_id = request.args.get("department_id", type=int)
    q = Shift.query.filter(Shift.start >= monday - timedelta(days=1), Shift.start < monday + timedelta(days=7))
    if dept_id:
        q = q.filter(Shift.department_id == dept_id)
    shifts = q.order_by(Shift.start).all()
    days = [monday + timedelta(days=i) for i in range(7)]
    by_day = {d.date(): [s for s in shifts if s.start.date() == d.date()] for d in days}
    on_now = [s for s in Shift.query.filter(Shift.start <= now(), Shift.end > now()).all()]
    staff = User.query.filter_by(hospital_id=g.space_id, active=True).order_by(User.name).all()
    return render_template("roster.html", days=days, by_day=by_day, monday=monday, prev=monday - timedelta(days=7),
                           nxt=monday + timedelta(days=7), departments=_active_depts(), dept=dept_id, staff=staff,
                           on_now=on_now, today=date.today())


@bp.route("/roster/<int:sid>/delete", methods=["POST"])
@login_required({"admin"})
def shift_delete(sid):
    s = db.get_or_404(Shift, sid)
    db.session.delete(s); db.session.commit(); audit("shift_delete", f"shift:{sid}")
    return redirect(request.referrer or url_for("main.roster"))
