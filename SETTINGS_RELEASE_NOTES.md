# PEARL AI Settings refresh

This patch keeps the existing project version and adds the requested Settings UI and behaviors.

- Your Account: Name, Email and Pearl ID are view-only. Profile photo can be changed or removed.
- Appearance: System, Light and Dark themes; Purple, Blue, Cyan, Pink, Green and Orange accents; live chat background preview; Small / Medium / Large font sizes; Hunter / Grayson / Default font styles; smooth animations toggle.
- Change Password: password visibility, live strength meter, requirements checklist and existing secure backend validation.
- Danger Zone: open existing chat history, clear all chats with a custom confirmation, and delete account after current-password verification and typing DELETE.
- About: existing PEARL AI About modal retained.

Preferences are stored in this browser. Font styles Hunter and Grayson use local system font stacks (Georgia and Trebuchet MS fallbacks) because no font files were provided.

Validation: Python compilation and JavaScript syntax checks passed. Flask is not installed in the build environment, so backend/database/browser integration tests remain to be run in the configured local environment.

Security: the distribution ZIP intentionally excludes `.env` and `instance/secret_key`. Keep your existing local copies backed up and place them back into the project folder after extracting.
