# NTANDOMODS Paperless - base layer

Digital replacement for hospital paper forms: patient registry, form templates, fill/sign/lock, print view, roles, audit log.

## Deploy on Render
1. Push this folder to a GitHub repo.
2. Render dashboard > New > Blueprint > select the repo (reads `render.yaml`).
3. Set `ADMIN_EMAIL` and `ORG_NAME`; read the generated `ADMIN_PASSWORD` under the web service's Environment tab.
4. Sign in, create users under Admin > Users, then change/remove the bootstrap admin password env var.

## Run locally
    uv run --with-requirements requirements.txt flask --app wsgi run

## Add your own paper form
Admin > Form templates > paste a JSON schema (see the example in the page).

## Before real patient data
Use a paid Render Postgres plan (free one expires at 30 days), enable backups, and get a compliance review (HIPAA/POPIA/GDPR as applicable). This is a base layer, not a certified medical record system.
