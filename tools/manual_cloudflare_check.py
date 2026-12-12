"""Manual live test for the exact Cloudflare model configured in app.py.

Run from the chatbox directory after setting CLOUDFLARE_ACCOUNT_ID and
CLOUDFLARE_API_TOKEN in .env. This makes one real API request and may consume
Workers AI quota.
"""
import base64
import os
import sys

import requests
from dotenv import load_dotenv

load_dotenv()

ACCOUNT_ID = (os.getenv("CLOUDFLARE_ACCOUNT_ID") or "").strip()
API_TOKEN = (os.getenv("CLOUDFLARE_API_TOKEN") or "").strip()
MODEL = "@cf/black-forest-labs/flux-2-klein-9b"
URL = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}/ai/run/{MODEL}"

if not ACCOUNT_ID or not API_TOKEN:
    print("ERROR: CLOUDFLARE_ACCOUNT_ID or CLOUDFLARE_API_TOKEN is missing in .env")
    raise SystemExit(1)

try:
    print(f"Testing Cloudflare Workers AI model: {MODEL}")
    response = requests.post(
        URL,
        headers={"Authorization": f"Bearer {API_TOKEN}"},
        files={
            "prompt": (None, "A realistic portrait of a Tamil young man, natural daylight, detailed photography"),
            "width": (None, "1024"),
            "height": (None, "1024"),
        },
        timeout=180,
    )
    response.raise_for_status()

    if response.headers.get("Content-Type", "").lower().startswith("image/"):
        image_bytes = response.content
    else:
        payload = response.json()
        if payload.get("success") is False:
            errors = payload.get("errors") or []
            raise RuntimeError(errors[0].get("message", "Cloudflare request failed") if errors else "Cloudflare request failed")
        image_base64 = (payload.get("result") or {}).get("image")
        if not image_base64:
            raise RuntimeError(f"No result.image field in response. Response keys: {list(payload.keys())}")
        if image_base64.startswith("data:"):
            image_base64 = image_base64.split(",", 1)[1]
        image_bytes = base64.b64decode("".join(image_base64.split()), validate=True)

    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        extension = "png"
    elif image_bytes.startswith(b"\xff\xd8\xff"):
        extension = "jpg"
    elif image_bytes.startswith(b"RIFF") and image_bytes[8:12] == b"WEBP":
        extension = "webp"
    else:
        raise RuntimeError(f"Response is not a supported image. Content-Type={response.headers.get('Content-Type')!r}; first bytes={image_bytes[:24]!r}")

    output = f"cloudflare_test.{extension}"
    with open(output, "wb") as file:
        file.write(image_bytes)
    print(f"SUCCESS: valid image saved to {output} ({len(image_bytes):,} bytes)")

except requests.HTTPError as error:
    print(f"HTTP ERROR: {error}")
    try:
        print("Cloudflare response:", response.text[:1000])
    except Exception:
        pass
    raise SystemExit(1)
except Exception as error:
    print(f"ERROR: {error}")
    raise SystemExit(1)
