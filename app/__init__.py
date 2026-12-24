import os
from flask import Flask
from sqlalchemy import inspect, text
from .models import db
from .seed import seed_all


_H = ("hospital_id", "INTEGER")
NEW_COLUMNS = {
    "patient": [_H], "ward": [_H, ("department_id", "INTEGER")], "task": [_H], "med_order": [_H], "attachment": [_H], "audit_log": [_H],
    "user": [_H, ("department_id", "INTEGER"), ("must_change_password", "BOOLEAN DEFAULT FALSE"), ("failed_logins", "INTEGER DEFAULT 0"), ("locked_until", "TIMESTAMP")],
    "submission": [_H, ("amends_id", "INTEGER"), ("amend_reason", "VARCHAR(400)")],
}


def migrate_columns():
    """create_all() never alters existing tables, so add any columns introduced after first deploy."""
    insp = inspect(db.engine)
    for table, cols in NEW_COLUMNS.items():
        have = {c["name"] for c in insp.get_columns(table)}
        for name, ddl in cols:
            if name not in have:
                db.session.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {name} {ddl}'))
    if db.engine.dialect.name == "postgresql":  # ward names are now unique per hospital, not globally
        db.session.execute(text('ALTER TABLE ward DROP CONSTRAINT IF EXISTS ward_name_key'))
    db.session.commit()


def create_app():
    app = Flask(__name__)
    uri = os.environ.get("DATABASE_URL", "sqlite:///paperless.db")
    # Always use the psycopg2 driver explicitly (newer SQLAlchemy may default to psycopg3).
    for prefix in ("postgres://", "postgresql://"):
        if uri.startswith(prefix):
            uri = "postgresql+psycopg2://" + uri[len(prefix):]
    app.config.update(
        SQLALCHEMY_DATABASE_URI=uri,
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER")),
        PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
        MAX_CONTENT_LENGTH=8 * 1024 * 1024,
        SITE_NAME=os.environ.get("SITE_NAME", "CareLedger"),
        ORG_NAME=os.environ.get("ORG_NAME", "Your Hospital Name"),
    )
    if os.environ.get("RENDER") and not os.environ.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY must be set in production")
    db.init_app(app)

    from .views import bp
    from . import hospital  # noqa: F401  (adds ward, medication and task routes to bp)
    from . import departments  # noqa: F401  (departments, appointments, referrals)
    from . import features  # noqa: F401  (vitals, lab, billing, pharmacy stock, roster)
    from . import features2  # noqa: F401  (notes, flags, triage, discharge summary, overview, exports)
    from . import sitepages  # noqa: F401  (public marketing pages)
    from . import features3  # noqa: F401  (theatre, incidents, visitors, equipment, vaccinations)
    app.register_blueprint(bp)

    with app.app_context():
        db.create_all()
        migrate_columns()
        seed_all()
        departments.seed_all_departments()
    return app
