"""Public pages: features, solutions, security, FAQ, about, demo request, sitemap."""
from flask import Response, abort, flash, g, redirect, render_template, request, url_for

from .models import DemoRequest, db
from .views import bp, login_required

SOLUTIONS = {
    "emergency": {
        "title": "Emergency & triage", "icon": "queue",
        "lead": "A live queue that puts the sickest patient first and shows when a target wait has been missed.",
        "points": ["Five triage categories with a target wait for each", "Waiting times turn red the moment a target is missed",
                   "Category 1 and 2 arrivals raise an urgent task automatically", "Seen, admitted and left outcomes recorded with timestamps",
                   "Vitals with an early-warning score that escalates the bed status"],
        "modules": ["Triage queue", "Vitals & early warning", "Tasks"]},
    "wards": {
        "title": "Inpatient wards", "icon": "bed",
        "lead": "Know who is in which bed, how they are doing, and what is due next, without walking the corridor.",
        "points": ["Bed board by ward with stable, watch and critical status", "Admit, move and discharge in one click",
                   "Progress, nursing and handover notes that cannot be edited after saving", "Safety flags on the patient banner: fall risk, isolation, DNR, nil by mouth",
                   "Printable discharge summaries with medication, results and follow-up"],
        "modules": ["Bed board", "Notes & flags", "Discharge summary"]},
    "outpatient": {
        "title": "Outpatient & appointments", "icon": "cal",
        "lead": "Book visits by department and doctor, track who has arrived, and hand patients between departments cleanly.",
        "points": ["Appointments by department and doctor with status tracking", "Referrals between departments: routine, urgent or emergency",
                   "Accept, decline or complete a referral with a note", "Vaccination history with next-due dates",
                   "Duty roster showing who is on shift right now"],
        "modules": ["Visits", "Referrals", "Vaccinations", "Roster"]},
    "theatre": {
        "title": "Operating theatre", "icon": "dept",
        "lead": "Schedule cases without double-booking a theatre or a surgeon.",
        "points": ["Bookings refused if the theatre is already in use", "Bookings refused if the surgeon already has a case",
                   "Case status: booked, in progress, done, cancelled", "Linked to the patient record, consent form and notes"],
        "modules": ["Theatre bookings", "Consent forms"]},
    "diagnostics": {
        "title": "Laboratory & imaging", "icon": "lab",
        "lead": "Orders in, results out, and critical values never sit unseen.",
        "points": ["Routine, urgent and STAT priorities", "Sample collected and resulted stages", "Normal, abnormal and critical flags",
                   "STAT orders and critical results raise urgent tasks", "Results flow into the discharge summary"],
        "modules": ["Lab worklist", "Patient results"]},
    "pharmacy": {
        "title": "Pharmacy & medication", "icon": "pill",
        "lead": "Safer medication rounds and a stock room that warns you before it runs dry.",
        "points": ["Medication chart with given, held and refused logging", "Overdue dose flags and a too-soon-dose guard",
                   "Allergy warnings with an override that is audit-logged", "Stock with reorder levels and expiry warnings",
                   "Every stock adjustment is recorded with a reason"],
        "modules": ["Medication chart", "Pharmacy stock"]},
    "admin": {
        "title": "Billing & records", "icon": "form",
        "lead": "Paper forms replaced by signed digital records, and a clear picture of what is owed.",
        "points": ["Digital forms: draft, sign, lock", "Amendments keep the original, linked to the correction and its reason",
                   "Scans and photos attached to patients and records", "Charges, payments and balances per patient with a printable statement",
                   "CSV export of patients, billing and stock"],
        "modules": ["Digital forms", "Billing", "Exports"]},
    "management": {
        "title": "Management & quality", "icon": "chart",
        "lead": "One screen for how the hospital is doing today, and a trail for what happened.",
        "points": ["Overview of beds, critical patients, queues, open orders and outstanding bills", "Occupancy by department",
                   "Incident reporting with admin review and resolution", "Equipment register with service-due flags",
                   "Full audit log of who did what and when"],
        "modules": ["Overview", "Incidents", "Equipment", "Audit log"]},
}

FEATURE_GROUPS = [
    ("Patient records", ["Patients with MRN, search and edit", "Digital forms with draft, sign and lock", "Amendments with the original preserved",
                         "Scans and photos attached to records", "Printable records", "Vaccination history", "Safety flags on the banner"]),
    ("Wards & care", ["Bed board with status", "Admit, move, discharge", "Medication chart and overdue flags", "Vitals with early-warning score",
                      "Progress, nursing and handover notes", "Discharge summaries", "Shared task list"]),
    ("Departments", ["20 standard departments per hospital", "Staff and wards assigned to departments", "Appointments by department and doctor",
                     "Referrals between departments", "Duty roster"]),
    ("Diagnostics & supplies", ["Laboratory and imaging orders", "Critical result alerts", "Pharmacy stock with reorder and expiry", "Equipment register with service dates"]),
    ("Front of house", ["Triage queue with target waits", "Visitor log", "Operating theatre bookings", "Billing and printable statements"]),
    ("Control & safety", ["Separate private space per hospital", "Roles: admin, clinician, clerk", "Audit log of every action", "Login lockout after repeated failures",
                          "Forced password change for temporary passwords", "Incident reports", "Overview dashboard and CSV exports"]),
]

FAQ = [
    ("Does it replace our paper forms?", "Yes. Admission, consent and other forms are digital with draft, sign and lock. Administrators can paste in a new form definition for any other paper form."),
    ("Can several hospitals use one installation?", "Yes. Each hospital gets its own private space. Staff only see their own hospital's patients, beds, medication, tasks and audit log, and this is enforced in the database layer, not only in the menus."),
    ("Who can do what?", "Administrators manage staff, departments, wards and stock. Clinicians can sign records, prescribe, order tests and discharge. Clerks capture records and drafts."),
    ("What happens if someone makes a mistake in a signed record?", "Signed records are locked. A correction creates an amendment that links to the original, which is kept, along with the reason."),
    ("Is the early-warning score safe to rely on?", "It is a decision aid based on a simplified NEWS2 scale. It does not replace clinical judgement, and clinicians should validate the thresholds before use."),
    ("Is it certified for HIPAA, GDPR or POPIA?", "No. It is a strong base layer with access control and auditing, but it is not a certified medical record system. Get a compliance review before holding real patient data."),
    ("Where is the data stored?", "In the PostgreSQL database you deploy it with. Use a paid database plan with backups before real patient data."),
    ("Can we export our data?", "Administrators can export patients, billing and stock as CSV, and every export is recorded in the audit log."),
]


def _page(tpl, **kw):
    return render_template(tpl, solutions=SOLUTIONS, **kw)


@bp.route("/features")
def features_page():
    return _page("site/features.html", groups=FEATURE_GROUPS)


@bp.route("/solutions")
def solutions():
    return _page("site/solutions.html")


@bp.route("/solutions/<slug>")
def solution(slug):
    s = SOLUTIONS.get(slug)
    if not s:
        abort(404)
    return _page("site/solution.html", s=s, slug=slug)


@bp.route("/security")
def security():
    return _page("site/security.html")


@bp.route("/faq")
def faq():
    ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in FAQ]}
    return _page("site/faq.html", faq=FAQ, ld=ld)


@bp.route("/about")
def about():
    return _page("site/about.html")


@bp.route("/get-started")
def get_started():
    return _page("site/get_started.html")


@bp.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        f = request.form
        name, email = f.get("name", "").strip(), f.get("email", "").strip()
        if f.get("website"):  # honeypot: bots fill hidden fields
            return redirect(url_for("main.contact"))
        if not name or "@" not in email or "." not in email.split("@")[-1]:
            flash("Please enter your name and a valid email.", "error")
        elif DemoRequest.query.filter_by(email=email.lower()).filter(DemoRequest.at > __import__("datetime").datetime.utcnow() - __import__("datetime").timedelta(hours=1)).count() >= 2:
            flash("We already have your request. We'll be in touch.", "error")
        else:
            db.session.add(DemoRequest(name=name[:150], email=email.lower()[:200], organisation=f.get("organisation", "").strip()[:200],
                                       size=f.get("size", "")[:30], message=f.get("message", "").strip()[:1500]))
            db.session.commit()
            flash("Thanks. We have your request and will reply by email.")
        return redirect(url_for("main.contact"))
    return _page("site/contact.html")


@bp.route("/spaces/requests", methods=["GET", "POST"])
@login_required({"platform"})
def demo_requests():
    if request.method == "POST":
        r = db.session.get(DemoRequest, request.form.get("id", type=int))
        if r:
            r.handled = not r.handled
            db.session.commit()
        return redirect(url_for("main.demo_requests"))
    return render_template("site/requests.html", rows=DemoRequest.query.order_by(DemoRequest.handled, DemoRequest.at.desc()).limit(300).all())


@bp.route("/robots.txt")
def robots():
    body = "User-agent: *\nAllow: /\nDisallow: /patients\nDisallow: /admin\nDisallow: /spaces\n"
    body += f"Sitemap: {request.url_root}sitemap.xml\n"
    return Response(body, mimetype="text/plain")


@bp.route("/sitemap.xml")
def sitemap():
    paths = ["/", "/features", "/solutions", "/security", "/faq", "/about", "/get-started", "/contact"] + [f"/solutions/{k}" for k in SOLUTIONS]
    xml = '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    xml += "".join(f"<url><loc>{request.url_root.rstrip('/')}{p}</loc></url>" for p in paths) + "</urlset>"
    return Response(xml, mimetype="application/xml")
