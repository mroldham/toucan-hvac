import os
import json
from urllib.request import Request, urlopen
from urllib.parse import urlencode

ALLOWED_HOSTNAMES = {
    "toucanhvac.com",
    "www.toucanhvac.com",
    "toucanac.com",
    "www.toucanac.com"
}


def turnstile_site_key():
    return os.environ.get("TURNSTILE_SITE_KEY", "").strip()


def verify_turnstile(token, expected_action):
    secret = os.environ.get("TURNSTILE_SECRET_KEY", "").strip()
    site_key = turnstile_site_key()

    if not secret or not site_key:
        return False, "Turnstile configuration unavailable"

    if not token or len(token) > 2048:
        return False, "Missing or invalid verification token"

    data = urlencode({
        "secret": secret,
        "response": token
    }).encode("utf-8")

    req = Request(
        "https://challenges.cloudflare.com/turnstile/v0/siteverify",
        data=data,
        method="POST"
    )

    try:
        with urlopen(req, timeout=5) as response:
            result = json.loads(response.read())

        if result.get("success") is not True:
            return False, "Turnstile verification failed"

        if result.get("hostname", "").lower() not in ALLOWED_HOSTNAMES:
            return False, "Unexpected verification hostname"

        if result.get("action") != expected_action:
            return False, "Unexpected verification action"

        return True, "Verified"

    except Exception:
        return False, "Verification service unavailable"
