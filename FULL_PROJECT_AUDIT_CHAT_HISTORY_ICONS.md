# PEARL AI – Chat History Icon Update

## Changes
- Replaced the text/emoji pin controls in the chat history with consistent outline SVG icons.
- Unpinned conversations show a pushpin icon; pinned conversations show a pushpin-off icon.
- Replaced the delete `×` with a trash-can outline icon.
- Added accessible labels/titles and hover styling consistent with the existing theme.
- Kept existing pin/unpin and delete handlers/API behavior unchanged.
- Updated the static asset cache version in `templates/index.html`.

## Validation
- `node --check static/script.js`: passed.
- `python -m py_compile app.py chatbot.py models.py`: passed.
- Live browser/UI testing: not performed.

## Scope note
This update changes the icons for the existing chat-history actions. Rename, Share, Lock, Move to project, and Archive are not implemented by this patch; they require additional backend/UI workflows.

## Security
The distributable ZIP excludes `.env`, `instance/secret_key`, and Python bytecode caches. Configure local secrets using `.env.example` and generate a new Flask secret key locally.


## Follow-up: premium message action icons (2026-12-02)

The previous plain Unicode symbols for message actions were replaced with inline SVG outline icons and tactile dark-theme button styling. User messages now show Edit only. Assistant messages show Copy and Retry; generated-image messages additionally show Download. The extra Copy Code action and user-message Retry action are removed to match the requested action set. Hover, active, keyboard-focus, and reduced-motion states are styled.

Validation: `node --check static/script.js` passed; `python -m py_compile app.py chatbot.py models.py` passed. Live browser interaction and visual appearance have not been tested.
