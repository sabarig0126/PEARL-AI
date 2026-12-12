# Cloudflare FLUX.2 Klein image generation fix

The app uses `@cf/black-forest-labs/flux-2-klein-9b`. Cloudflare documents this model as requiring `multipart/form-data` input and returning the generated image as Base64 in the JSON `image` output field. The app now sends multipart fields with Requests (which generates the multipart boundary) and safely handles both the documented JSON/Base64 response and an `image/*` binary response.

The response handler now:

- checks Cloudflare HTTP/API errors and reports the useful provider error;
- logs response status/content type and a short body preview only when the response is not JSON (never logs the API token);
- accepts plain Base64 or a Base64 data URL;
- validates PNG, JPEG, or WEBP signatures before returning an image data URL;
- rejects HTML/error pages and malformed image data rather than storing them as images.

## Verify with your own Cloudflare account

1. Keep your real `.env` beside `app.py` (do not share it): `CLOUDFLARE_ACCOUNT_ID=...` and `CLOUDFLARE_API_TOKEN=...`.
2. Install dependencies from `requirements.txt` in your project environment.
3. Run `python manual_cloudflare_test.py` from the `chatbox` directory. This makes one live request and consumes your Workers AI quota if accepted.
4. If it fails, copy only the printed error/status/body preview. Never share your API token or `.env` file.

This patch has not been live-tested against the user's Cloudflare account because the account credentials are private and were not provided to this environment.
