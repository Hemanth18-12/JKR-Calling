"""Run the demo-flow Playwright API against disposable loopback services only."""
import os
import re
import stat
import sys
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn


def main():
    for key, test_key in (("DATABASE_URL", "JKR_TEST_DATABASE_URL"), ("REDIS_URL", "JKR_TEST_REDIS_URL")):
        value = os.environ.get(test_key, "")
        if urlsplit(value).hostname not in {"127.0.0.1", "::1"}:
            raise SystemExit(f"Set {test_key} to a disposable loopback service")
        os.environ[key] = value
    inbox = Path(os.environ["JKR_E2E_INBOX"]).resolve(strict=True)
    if not inbox.is_dir() or inbox.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise SystemExit("Use a private temporary directory for JKR_E2E_INBOX")
    os.environ.update(
        APP_ENV="test", ENABLE_LIVE_CALLS="false", APPOINTMENT_WHATSAPP_ENABLED="false",
        DEFER_CALL_CALENDAR_SYNC="false", AUTO_START_VOICE_WORKER="false",
        APP_BASE_URL="http://127.0.0.1:18981", API_BASE_URL="http://127.0.0.1:18980",
    )

    def restrict_connect(event, args):
        if event == "socket.connect":
            address = args[1]
            if isinstance(address, tuple) and address[0] not in {"127.0.0.1", "::1"}:
                raise OSError("External connections disabled in the local test API")

    sys.addaudithook(restrict_connect)

    # Never read the developer's provider settings or use a real mail transport.
    from app.config import Settings
    Settings.model_config["env_file"] = None
    from app.modules.identity import service

    async def capture(*, to_email, code, purpose, **kwargs):
        if purpose != "signup" or not re.fullmatch(r"e2e-[0-9]{8}@example\.demo", to_email):
            return False, "Only synthetic signup mail is supported"
        with (inbox / to_email).open("x") as out:
            out.write(code)
        return True, None

    service.send_otp_email = capture
    from app.main import app
    uvicorn.run(app, host="127.0.0.1", port=18980, loop="asyncio")


if __name__ == "__main__":
    main()
