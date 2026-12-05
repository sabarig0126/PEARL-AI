# PEARL AI – 7-point update

## Included changes
1. Security: removed the real `.env` and generated `instance/secret_key` from this distributable. Copy `.env.example` to `.env` locally and add your own rotated credentials.
2. UI: stabilized desktop drawer width and corrected header flex alignment.
3. Appearance: only Light/Dark, Purple/Blue/Cyan, Graphite/Slate, Medium/Large, Hunter/Grayson remain. Defaults: Dark, Cyan, Graphite, Large, Hunter.
4. Chat actions: assistant responses have Copy, Retry, Code (when code exists), and Download image (when generated image exists).
5. User actions: user questions have icon-only Retry and Edit. Edit supports text-only questions; attachment edits are deliberately blocked to avoid silently losing files.
6. Welcome: each empty/new conversation shows the same three welcome lines including Created by Sabarivasan.
7. Backend/testing: retry replaces the prior answer; edit validates the unchanged prefix and replaces the edited question and later turns. Python and JavaScript syntax checks are included in the release validation.

## Setup
- Copy `.env.example` to `.env` and fill in your own API/database settings.
- Do not share `.env`, `instance/secret_key`, database files, or logs containing credentials.
- Install dependencies with `pip install -r requirements.txt`.
- Start using `run_pearl_ai.bat` or your normal Flask command.
- Hard-refresh the browser (`Ctrl+Shift+R`).

## Validation limits
Syntax checks are not an end-to-end test. Provider calls, image generation, database migration, and real browser/mobile interactions must be tested in your own configured environment.
