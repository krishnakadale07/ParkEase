# ParkEase

ParkEase is a Flask application with a responsive account-management website
and JSON API. The frontend at `/` supports registration, sign-in, profile and
password management, booking-history display, and admin role management. It
also includes responsive navigation, help search/FAQ, light/dark theme, storage
choices, opt-in browser-only UTM/conversion tracking, accessible forms/dialogs,
and print styles. `/privacy` describes the implementation's data handling;
`/terms` is explicitly a draft because operator and jurisdiction details are
not available.

The backend includes user registration, JWT authentication, profile and
password management, admin roles, and a booking-history schema/API. There is
not yet a parking inventory, booking creation, payment, or configured support
contact service.

## Backend setup

Requirements: Python 3.10+ and MySQL 8+.

From PowerShell:

```powershell
Set-Location backend
Copy-Item .env.example .env
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Edit `backend\.env` and set two distinct, randomly generated secrets and your
MySQL credentials. Create the configured database before applying migrations:
On Windows, start the installed MySQL service from an elevated PowerShell
window if it is stopped:

```powershell
Start-Service -Name MySQL80
```

```sql
CREATE DATABASE users CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

Then run:

```powershell
python -m flask --app run.py db upgrade
python -m flask --app run.py create-admin admin@example.com "ParkEase Admin"
python run.py
```

The admin command prompts for a password and requires at least 12 characters.
Do not expose Flask's development server to the public internet; deploy behind
a production WSGI server and HTTPS. Never commit `.env` or use development
secrets in production.

### Enable Google sign-in

Google sign-in is disabled until a Google OAuth 2.0 **Web application** client
ID is configured. In Google Cloud Console, configure the OAuth consent screen
and add the exact site origin (for local development, for example
`http://localhost:5000`) under **Authorized JavaScript origins**. Then set
`GOOGLE_CLIENT_ID` in `backend\.env` and restart Flask. This GIS popup flow does
not require a client secret or redirect URI. Keep account consent/publishing
settings appropriate for your users. The backend verifies each Google ID token
against Google's signing keys and the configured client ID before creating or
linking an account.

## API

The API listens at `http://127.0.0.1:5000`. Protected endpoints require
`Authorization: Bearer <access_token>`. Access tokens expire after 15 minutes;
logout revokes the presented token.

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/auth/register` | Public | Create a user account |
| `POST` | `/api/auth/login` | Public | Verify credentials and issue a JWT |
| `POST` | `/api/auth/google` | Public | Verify a Google ID token and issue a JWT |
| `POST` | `/api/auth/logout` | Authenticated | Revoke the current JWT |
| `GET` | `/api/auth/me` | Authenticated | Read the current profile |
| `PATCH` | `/api/auth/me` | Authenticated | Update profile name and/or email |
| `POST` | `/api/auth/change-password` | Authenticated | Change password after verifying the current password |
| `POST` | `/api/auth/set-password` | Google account | Set a local password on a Google-only account |
| `GET` | `/api/bookings` | Authenticated | Read only the current user's booking history |
| `GET` | `/api/admin/users` | Admin | List users (paginated) |
| `PATCH` | `/api/admin/users/<id>/role` | Admin | Assign `user` or `admin` role |
| `GET` | `/api/health` | Public | API health check |
| `GET` | `/` | Public | ParkEase website |
| `GET` | `/privacy` | Public | Current data/storage disclosure |
| `GET` | `/terms` | Public | Draft terms notice |

List endpoints accept `page` (default `1`) and `per_page` (default `20`, maximum
`100`). Registration accepts `name`, `email`, and `password`; passwords must be
between 12 and 128 characters. Public registration never accepts a role.
Passwords are stored using Werkzeug's password-hashing implementation, not as
plaintext. Responses omit password hashes and booking user IDs.

Import the [Postman collection](backend/postman/ParkEase.postman_collection.json)
to exercise the API. Set `base_url`; run Register, then Login to save the
`access_token` collection variable. Run the other authenticated requests with
that token.

## Booking integration

The `bookings` table and authenticated read-only history endpoint are ready for
the parking/booking subsystem to use. A booking is associated with a user and
contains location, start/end timestamps, status, and optional amount/currency.
No booking creation or payment API is included because this repository does
not yet contain booking or payment logic.

## Migrations and tests

Apply schema changes with `python -m flask --app run.py db upgrade`. Run the
focused backend tests using SQLite:

```powershell
Set-Location backend
python -m unittest discover -s tests -v
```

Expired JWT revocation records can be removed with
`python -m flask --app run.py cleanup-token-revocations`; schedule this command
periodically in production according to the deployment's retention policy.

## Privacy and release readiness

The API stores account name/email, a one-way password hash, booking records,
and JWT revocation identifiers/expiry timestamps. It uses bearer tokens in
request headers and does not itself set browser cookies, collect analytics,
embed third-party trackers, or send data to external services. Hosting,
reverse-proxy, database, and monitoring providers may separately process
network or diagnostic data and must be assessed for the actual deployment.

The frontend does not set cookies or load third-party analytics/advertising
trackers. The sign-in token and optional, opt-in UTM/conversion events are
stored in the current tab's session storage; theme preference is stored in
local storage. Optional attribution events are not sent to a server. The
operator can configure/withdraw that choice from the footer. The support
contact is not configured.

If Google sign-in is enabled, Google Identity Services is loaded on the sign-in
page and receives the browser's Google authentication interaction. The backend
verifies the returned ID token; ParkEase stores the Google subject, verified
email and display name, not the token. This provider integration must be
included in the final privacy notice.

The repository does not establish the website operator's legal identity,
jurisdiction, contact details, retention periods, or hosting vendors. The
privacy page discloses known application behavior; the terms page is a draft.
Both require the operator's verified facts and legal review before production.
The API also has no self-service account deletion or booking deletion process,
so retention and privacy-request handling must be established before launch.