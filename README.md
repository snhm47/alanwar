# ALANWAR Smart Restaurant

Python 3.10+ / FastAPI / SQLite. Existing menu, translations and visual identity retained. The supplied HTML/CSS/SVG are included. Original image assets were not supplied: copy the existing site's `images/` and `uploads/` folders into `public/` before deployment.

## Local test

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export ADMIN_PASSWORD='replace-with-a-long-unique-password'
export COOKIE_SECURE=0
uvicorn app:app --host 127.0.0.1 --port 8000
```

Windows PowerShell: `.venv\Scripts\Activate.ps1`, `$env:ADMIN_PASSWORD='your-long-unique-password'`, `$env:COOKIE_SECURE='0'`.

Customer: http://127.0.0.1:8000/ ; owner: http://127.0.0.1:8000/admin .

## Production
Use HTTPS, set COOKIE_SECURE=1 (default), choose a strong private ADMIN_PASSWORD and persist DATA_DIR outside the public directory. Run behind a reverse proxy with request-size limits and correctly configured trusted proxy IPs. Back up the database and media directory; restrict host access. Add a privacy notice and a data retention procedure before public deployment. Never put credentials in HTML or commit them. Static-only hosting is not enough. The app does not send SMS/WhatsApp or emails automatically. Admin dashboard refreshes every 30 seconds; owner must contact guests to confirm. Requests are not guaranteed reservations. Default slots 12:00–21:30 in 30-minute intervals, 1–20 people, up to 90 days ahead; these assumptions are adjustable in app.py and upgrade.js. No table inventory or capacity automation; owner checks availability before confirmation. Images can replace existing dishes and 11 hero slots; restore removes the override. No additional gallery slots in this version.

## V2 upgrade (Windows)
Stop the server. Back up the existing project including `data/`. Copy the files from this ZIP over the existing project, preserving `data/`, `.venv/`, `public/images/`, and `public/uploads/`. Run `python -m pip install -r requirements.txt`. Existing SQLite bookings are migrated on startup. Gallery: `/gallery`; upload/delete only via authenticated `/admin`. Only publish photos with permission.

### Customer notifications
The optional booking email is used when management confirms, declines or cancels. Set SMTP credentials in the same terminal before starting the server. Example PowerShell (replace placeholders with your mail provider's values):

```powershell
$env:SMTP_HOST="smtp.example.com"
$env:SMTP_PORT="587"
$env:SMTP_USER="your-account@example.com"
$env:SMTP_PASSWORD="your-app-password"
$env:SMTP_FROM="your-account@example.com"
```

Port 587 uses STARTTLS; 465 uses implicit TLS. Without configuration no email is sent; admin sees the result and can retry. WhatsApp opens a prepared message for manual sending, not automatic delivery. Israeli local telephone numbers are normalized to +972 for that link. SMTP acceptance is not a guarantee of inbox delivery. This local SQLite version is not ready for Vercel. Do not put credentials in source control. Earlier README statements about no email/gallery are superseded by V2.
