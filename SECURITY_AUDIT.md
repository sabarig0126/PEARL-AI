# Pearl AI Chatbox - code audit and hardening notes

## Changes made

- Removed the bundled virtual environment, Python bytecode/cache, local database, and private `.env` from the distributable project.
- Added a safe `.env.example`; no API key or database password is included.
- Removed the weak hard-coded Flask secret fallback. If `SECRET_KEY` is not set, the app creates a cryptographically random key and stores it under the ignored `instance/` directory.
- Kept the app able to start without a Groq key; chat now returns a clear configuration message instead of failing during module import.
- Added CSRF validation for form submissions, chat POSTs, conversation deletion, and logout. Logout now uses POST rather than GET.
- Added basic per-process request limits for registration, login, and chat POST requests.
- Added security response headers and hardened session cookie settings. `COOKIE_SECURE=1` enables Secure cookies and HSTS for HTTPS deployments.
- Disabled Flask debug mode by default and restricted the default bind address to localhost.
- Improved PDF error messages for HTML/cookie-check pages masquerading as `.pdf` files. Browser-side PDF signature checking now gives quicker feedback; server-side validation remains authoritative.
- Added a Windows launcher, setup instructions, and automated tests.

## Validation performed in this environment

- Python syntax/AST checks: passed.
- JavaScript syntax check with Node: passed.
- Automated tests: 6 passed (security headers, CSRF rejection, password policy, fake PDF/HTML rejection, registration/login/logout flow).
- ZIP integrity: checked when packaging.

## Not verified / deployment limitations

- A live Groq API request was not performed because this package intentionally contains no API key and this environment cannot make external network requests.
- Browser visual testing across devices was not performed.
- The included rate limiter is in-process and suitable for a local/single-process app. A public multi-worker deployment should use a shared Redis-backed limiter.
- Use a production WSGI server and HTTPS for public deployment. Do not expose Flask's development server directly to the internet.
- Existing database schema migration is not handled automatically; this release keeps the current models and calls `create_all()` as before.
- Scanned/image-only PDFs still require OCR; this app extracts selectable PDF text only.
