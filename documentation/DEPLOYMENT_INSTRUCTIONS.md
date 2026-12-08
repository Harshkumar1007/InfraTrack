# InfraTrack Render Deployment Instructions (Free Tier)

Follow these steps to deploy InfraTrack to Render with Managed PostgreSQL and S3-compatible persistent media storage. Never paste passwords, API keys, or `SECRET_KEY` into chat or Git commits.

---

## Step 1: Set Up Free S3-Compatible Media Storage (Option B)

Render Free Web Services use an ephemeral filesystem (files in local `media/` disappear when the container restarts or redeploys). Configure a free object storage bucket (e.g., **Cloudflare R2 Free Tier** — 10 GB/month free, no egress fees, or **Backblaze B2 Free 10 GB**):

1. Create a bucket (for example, `infratrack-media`).
2. Create an API token / Access Key pair with Object Read & Write permissions for that bucket.
3. Note these values (you will enter them directly into Render Dashboard):
   - `AWS_STORAGE_BUCKET_NAME` = `<your-bucket-name>`
   - `AWS_ACCESS_KEY_ID` = `<your-access-key-id>`
   - `AWS_SECRET_ACCESS_KEY` = `<your-secret-access-key>`
   - `AWS_S3_ENDPOINT_URL` = `<your-s3-or-r2-endpoint-url>` (e.g., Cloudflare R2 `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`)
   - `AWS_S3_REGION_NAME` = `auto` (for R2) or your bucket region (e.g., `us-east-1`)
   - `AWS_S3_SIGNATURE_VERSION` = `s3v4`
   - `AWS_S3_ADDRESSING_STYLE` = `auto`

---

## Step 2: Deploy via Render Blueprint (`render.yaml`)

This repository includes `render.yaml`, `build.sh`, and `Procfile` already pushed to GitHub (`https://github.com/Harshkumar1007/InfraTrack`).

1. Log in to [Render Dashboard](https://dashboard.render.com/).
2. Click **New +** → **Blueprint**.
3. Connect your GitHub repository **`Harshkumar1007/InfraTrack`** (branch: **`main`**).
4. Render reads `render.yaml` and shows:
   - PostgreSQL database **`infratrack-db`** (database name `infratrack_db`, user `infratrack_user`, Free plan).
   - Web Service **`infratrack`** (Python runtime, Free plan, build `bash build.sh`, start `gunicorn infratrack.wsgi:application ...`).
5. When prompted for `sync: false` environment variables (or after initial service creation under **Environment**):
   - Fill in `AWS_STORAGE_BUCKET_NAME`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_S3_ENDPOINT_URL`.
   - Optionally fill in SMTP settings (`EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`) for password reset emails.
   - Note: `SECRET_KEY` and `DATABASE_URL` are generated and wired automatically by Render!
6. Click **Apply / Deploy**. Render will automatically:
   - Install `requirements.txt`
   - Run `python manage.py collectstatic --no-input`
   - Run `python manage.py migrate --no-input` against PostgreSQL (`infratrack_db`)

---

## Step 3: Create the First Admin Account Securely

Once the first deploy finishes cleanly, open **Render Dashboard → infratrack Web Service → Shell** and run:

```bash
python manage.py createsuperuser
```

Follow the interactive prompts to create your initial Admin user (`accounts.User.save()` automatically sets `role='admin'` for newly created superusers, and no hardcoded password ever enters code).

To confirm the created account's role in Render Shell:
```bash
python manage.py shell -c "from django.contrib.auth import get_user_model; u=get_user_model().objects.filter(is_superuser=True).first(); print(u.username, u.role)"
```

---

## Step 4 (Optional): Migrate Existing Local SQLite Data & Media to Render

If you want your existing local records (`9` users, `16` projects, `34` schedule activities, `45` progress logs, etc.) in Render PostgreSQL:

After adding the `AWS_*` keys on Render (and optionally loading them into your local PowerShell session to seed old files), sync the `12` existing files from `backups/pre_deploy_20261208_105123/media/` directly into your S3/R2 bucket:
   ```powershell
   $env:AWS_STORAGE_BUCKET_NAME = "<your-bucket-name>"
   $env:AWS_ACCESS_KEY_ID = "<your-access-key-id>"
   $env:AWS_SECRET_ACCESS_KEY = "<your-secret-access-key>"
   $env:AWS_S3_ENDPOINT_URL = "<your-s3-or-r2-endpoint-url>"
   $env:AWS_S3_REGION_NAME = "auto"
   $env:PYTHONPATH = "$PWD\.venv\Lib\site-packages"
   python manage.py sync_media_to_storage
   ```
2. Temporarily copy Render PostgreSQL's **External Database URL** from **Render Dashboard → infratrack-db → Connect**.
3. From your local project directory (in a terminal, never saving the URL to Git):
   ```powershell
   $env:DATABASE_URL = "<your-render-external-database-url>"
   $env:DB_SSL_REQUIRE = "True"
   $env:PYTHONPATH = "$PWD\.venv\Lib\site-packages"
   python manage.py loaddata backups\pre_deploy_20261208_105123\infratrack_backup.json
   python manage.py shell -c "from django.core.management import call_command; import io; buf = io.StringIO(); call_command('sqlsequencereset', 'accounts', 'projects', stdout=buf); from django.db import connection; c = connection.cursor(); c.execute(buf.getvalue()); print('Sequences reset OK')"
   ```

---

## Step 5: Verify the Live Application

Visit `https://<your-render-service>.onrender.com` and run through the production checks:
1. Log in as Admin, verify Dashboard, Users, and Notifications.
2. As Project Manager, create a test project (*City Water Pipeline*), assign a Site Supervisor, and add an activity (*Pipe Laying*, `1000` m).
3. As Site Supervisor, submit progress (`250` m) with an uploaded evidence image/document.
4. As Project Manager, approve the progress and verify Analytics & Downloads work.
5. Trigger a manual redeploy or wait for service spin-down/wake-up and confirm the uploaded document/image still downloads from S3/R2!
