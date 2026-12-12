# Pearl AI Chatbox

A Flask-based AI chat application with account registration/login, persistent database-backed conversations, pinned chats, delete confirmation, AI-generated conversation titles, image generation, Photoroom Sandbox image editing/background removal, image uploads, and PDF text extraction.

## Requirements

- Python 3.11 or newer (Python 3.14 may work if all dependencies provide compatible wheels)
- At least one configured AI provider key. Groq is supported alongside Gemini and OpenRouter free routing.

## Windows PowerShell setup

1. Extract the ZIP and open the `chatbox` folder in PowerShell or VS Code.
2. Create a virtual environment:

   ```powershell
   py -m venv .venv
   ```

3. Activate it:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks activation, run this once in the current terminal and activate again:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   ```

4. Install packages:

   ```powershell
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   ```

5. If this is an update to your existing project, keep your current `.env` file and do not overwrite working keys or your Neon `DATABASE_URL`. For a fresh setup, copy `.env.example` to `.env` and add your provider keys. Add the Photoroom Sandbox key as `PHOTOROOM_API_KEY`. Do not share or upload `.env`.

6. Start Pearl AI:

   ```powershell
   python app.py
   ```

7. Open http://127.0.0.1:5000 in your browser.

## Configuration

- `GROQ_API_KEY`: existing Groq key.
- `GEMINI_API_KEY`: Google AI Studio key. Default model is configurable with `GEMINI_MODEL`.
- `OPENROUTER_API_KEY`: OpenRouter key. The application is deliberately hard-pinned to `openrouter/free`; it does not select paid OpenRouter models. Free-model availability and rate limits can change.
- `AI_PROVIDER_ORDER`: fallback order, default `groq,openrouter,gemini`. Only providers with a non-empty key are attempted.
- `PUTER_API_TOKEN`: reserved only. Puter is not enabled as a server-side fallback here because Puter.js normally uses per-user browser authentication. A shared token could charge or consume the owner's account for all users; implement a proper per-user sign-in flow before enabling it.
- `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`: Cloudflare image-generation settings. Each user gets 3 successful image generations per India calendar day (IST midnight reset); failed generations do not consume a slot. The counter is stored in the configured database.
- `PHOTOROOM_API_KEY`: Photoroom Sandbox key only. It must begin with `sandbox_`; Live keys are rejected by the application to prevent paid calls. Photoroom sandbox supports up to 1,000 calls/month and 100/day with watermarked outputs, subject to provider limits.
- `DATABASE_URL`: keep your existing Neon PostgreSQL connection string. Blank uses local SQLite.
- `SECRET_KEY`, `FLASK_DEBUG`, `COOKIE_SECURE`, `HOST`: existing Flask settings.

**Billing safety:** OpenRouter is fixed to the free router. Other providers use their configured models and may have account-specific free quotas/rate limits; configure provider-side billing controls and never enable billing if you require zero-cost-only operation. No provider has guaranteed unlimited free use. Puter is intentionally not wired in this server-side release.

## Security notes

- CSRF tokens protect form submissions and state-changing chat/history requests.
- Login, registration, and chat POST requests have basic in-process rate limits.
- Session cookies use HttpOnly and SameSite=Lax; Secure cookies and HSTS are enabled when `COOKIE_SECURE=1`.
- Security response headers are set by Flask.
- Passwords are stored as Werkzeug password hashes.
- Uploaded images and PDFs are size/type/signature checked. Cloudflare handles image generation. Photoroom Sandbox handles image editing and background removal; only Sandbox keys are accepted. Generated and edited image results are saved with their conversation in the database. PDFs are parsed with `pypdf` and text-only PDFs are supported; scanned PDFs require OCR, which is not included.
- Conversation messages are appended to the database; earlier messages are never deleted when a new message is sent. Existing conversation rows are preserved. Startup adds the `is_pinned` column safely when needed.
- Pinned conversations appear above unpinned chats. Deleting a conversation requires browser confirmation and permanently deletes that conversation and its messages.
- New conversation titles are generated from the first user request and stored in the database.
- Never share `.env` or `instance/secret_key`. The project ZIP retains `instance/pearl_ai.db` so existing local chat records can be preserved. If you use Neon, keep your existing local `.env` and its `DATABASE_URL` when replacing the project files.

The built-in rate limiter stores counters in process memory. For a public multi-worker deployment, replace it with a shared Redis-backed limiter and deploy behind a production WSGI server with HTTPS. Flask's built-in server is for local development only.

## Tests

Run the included lightweight checks with:

```powershell
python -m unittest discover -s tests -v
```

These tests cover security helpers and PDF validation. They do not replace a live provider API tests or a browser end-to-end test.

## One-click Windows launcher

Double-click `run_pearl_ai.bat`. It creates `.venv` if needed, installs dependencies, creates `.env` from the example if missing, opens `.env` so you can add your Groq key, and then starts the Flask app. Keep the terminal window open while using Pearl AI.

## Updates in this build

- Conversation messages are cached in the browser after the first load, so switching back to an already-opened chat is immediate. Requests are guarded against stale responses when switching quickly.
- Delete confirmation now appears inline under the selected conversation in the sidebar instead of using the browser-wide confirmation dialog.
- The plus menu contains only **Upload Image** and **Upload PDF**. Image editing/background removal remain available through natural-language requests after an image is attached.
- The assistant typing indicator uses a small spinner and “Pearl is thinking…” label instead of the lone “P” avatar.
- Each assistant answer displays a compact attribution line showing the provider and model that actually returned that answer. The attribution is also stored with the assistant message and appears when the conversation is reopened. Cloudflare image generation and Photoroom Sandbox editing carry their own service labels.

**Provider coverage note:** This ZIP has working server-side routing/configuration for Groq, Gemini and OpenRouter, plus Cloudflare image generation and Photoroom Sandbox editing. Puter remains a documented placeholder, not an active integration; it requires a tested per-user Puter.js sign-in flow and is not falsely shown as used. Neon is the database.


## AI routing and image quota

- Text requests use Groq first, then OpenRouter's free router, then Gemini. The provider actually used is recorded with the assistant message. Gemini is currently optional if its API is timing out.
- New image generation uses Cloudflare Workers AI only. Each signed-in user has a separate limit of 3 successful generations per day, resetting at midnight IST. Concurrent requests reserve slots so a user cannot exceed the limit. Failed Cloudflare requests release their reservation.
- Photoroom Sandbox is used only when the user explicitly requests editing of an existing/generated image; it is not automatically called after every Cloudflare generation. Its Sandbox allowance is separate and provider-controlled.
- SambaNova and terminal API health-check files are not included in this package.


## Conversation sharing

Use the chat history menu's **Share** action to create an unlisted public URL. The link opens a read-only view and does not require the recipient to sign in. Share links are stored in the database and are removed when the original conversation is deleted. Anyone who has the link can view its contents, so only share conversations you are comfortable making accessible to link holders.


## Full account sync across devices

This release stores profile photos and appearance preferences in the signed-in user's database record instead of keeping them only in one browser. The following existing account data is also database-backed and therefore follows the account across devices: PEARL ID/name/email, conversations and chat history, pinned/renamed chats, uploaded message attachments, generated images, and image-generation quota.

- Profile photos (PNG/JPG/WEBP, up to 2 MB) are saved in the central database and loaded after login on every device.
- Theme, accent color, chat background, font size/style, and animation preference are saved to the account and restored after login.
- Existing chats are the app's saved project/workspace records; their messages and supported attachments are stored in the database.
- Existing databases are upgraded additively at startup; existing users, chats and messages are preserved.

**Important for multi-device sync:** every device/instance must connect to the same shared database. For a hosted PEARL AI site, configure its server with one persistent PostgreSQL `DATABASE_URL` (for example, the same Neon database). If you run separate local copies with SQLite, each computer has its own database and data will not synchronize. Do not copy a database URL or API keys into public source control. Keep your existing `.env` file private when replacing project files.
