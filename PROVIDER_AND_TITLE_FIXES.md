# Pearl AI provider and conversation-title fixes

## What was fixed

- Groq GPT-OSS requests now use `max_completion_tokens`, `include_reasoning=False`, and `reasoning_effort=low`. This prevents reasoning tokens from consuming the entire small title output budget.
- Provider responses are checked for missing choices and empty final text. Text content-part arrays are also parsed safely.
- OpenRouter's free router receives a larger title output budget, low reasoning effort, and provider fallback routing. It remains pinned to `openrouter/free`.
- Gemini model settings that still say `gemini-2.5-flash` or the previously suggested `gemini-3.5-flash` are migrated in memory to `gemini-3.8-flash`. Existing API keys are not changed.
- AI-generated titles remain mandatory. No first-message, generic, or image-title fallback is used.
- Failed local chat error bubbles are filtered out when retrying, so they are not sent to the model as conversation history.
- Cloudflare image quota is only marked successful after the AI title and conversation have been saved. A title failure releases the pending reservation.
- Image-generation and image-editing routes now return a clear 503 when AI title generation fails rather than silently substituting a generic title.

## Your existing `.env`

Keep your API keys private. The application automatically migrates these old Gemini model values at runtime:

- `gemini-2.5-flash` -> `gemini-3.8-flash`
- `gemini-3.5-flash` -> `gemini-3.8-flash`

You can also update `GEMINI_MODEL` and `GEMINI_VISION_MODEL` in your local `.env` to `gemini-3.8-flash` yourself. Do not replace or share your API keys.

## Validation

- Python compilation: passed for `app.py`, `chatbot.py`, `models.py`, and provider tests.
- JavaScript syntax check: passed for `static/script.js`.
- Provider unit tests: 3 passed (mocked responses; no external API calls).
- Full Flask application tests could not run in the build environment because Flask, Flask-SQLAlchemy, and Flask-Login are not installed there and package installation was blocked by unavailable network access.
- Live provider authentication/model access was not tested. Run the app locally with your own keys to confirm actual account access and quota.
