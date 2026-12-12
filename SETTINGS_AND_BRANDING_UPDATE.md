# Settings and Pearl Logo Update

This update adds working account settings to the existing Flask project:

- Edit and save the account full name.
- Display the account email and Pearl ID; copy the full Pearl ID.
- Change password after verifying the current password and validating the new password.
- Persist System / Light / Dark theme preference in the browser.
- Delete all conversations only after confirmation and current-password verification. Conversation/message ORM cascades are used.
- Use the existing transparent `pearl-robot.png` mascot as the favicon and app logo across landing, login, register, get-started and chat pages. No separate square favicon tile is added.

API routes are protected by the existing session login requirement and CSRF middleware. The ZIP excludes `.env`, the local database, and instance secrets.

Validation: Python compilation and JavaScript syntax checks passed. The unit test suite could not run in this environment because Flask is not installed. Live browser, database and account API tests remain to be run in the user's configured environment.


## Settings navigation and password visibility update (2026-11-28)

Implemented in this patch:
- Settings home now contains five separate arrow-navigation rows: Your Account, Appearance, Change Password, Delete All Chats, and About Pearl AI.
- Account, appearance, password, and delete panels open inside the settings modal and include a back-to-settings control.
- Pearl ID copy remains available in Your Account.
- Password show/hide controls are added independently to Sign In, both Register password fields, and all three Change Password fields. Password fields remain hidden by default.
- Change Password continues to validate the current password server-side before changing it.
- Delete All Chats no longer requests or verifies an account password. The user must confirm the irreversible delete action in a confirmation dialog.

Validation performed:
- Python syntax compilation passed for app.py, chatbot.py, and models.py.
- JavaScript syntax check passed for static/script.js.
- Live browser interaction, database integration, and provider API calls were not tested in this environment.


## Complete Settings refresh (2026-11-30)

- Account information is view-only (name, email and Pearl ID); profile photo can be changed or removed. Existing browser-local photo replacement is shared across the sidebar and account settings avatars.
- Appearance now includes selectable System / Light / Dark cards, accent colors, chat background with live preview, font size, Hunter / Grayson / Default font-family options, and a smooth-animation toggle. Preferences persist in browser localStorage.
- Change Password includes show/hide controls, a live strength meter and requirement checklist; the existing authenticated server-side password endpoint is retained.
- Danger Zone includes a Chat History shortcut to the existing sidebar history, a custom confirmation dialog for Clear All Chats, and account deletion protected by current-password verification plus typing DELETE.
- About Pearl AI continues to use the existing About modal and original robot artwork.
- The previous chat, login, logout, image, PDF and provider code paths were retained.

Validation for this patch: Python source compilation and JavaScript syntax checks passed. Flask is not installed in the build environment, so automated Flask tests, live database operations, and browser interaction tests could not be executed here.
