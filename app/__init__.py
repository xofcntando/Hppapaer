import os
from flask import Flask
from .models import db
from .seed import seed_all


def create_app():
    app = Flask(__name__)
    uri = os.environ.get("DATABASE_URL", "sqlite:///paperless.db")
    if uri.startswith("postgres://"):
        uri = uri.replace("postgres://", "postgresql://", 1)
    app.config.update(
        SQLALCHEMY_DATABASE_URI=uri,
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER")),
        PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
        ORG_NAME=os.environ.get("ORG_NAME", "Your Hospital Name"),
    )
    db.init_app(app)

    from .views import bp
    app.register_blueprint(bp)

    with app.app_context():
        db.create_all()
        seed_all()
    return app
