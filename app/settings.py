"""Every setting in one place. Change APP_NAME once and the whole app follows."""

import hashlib
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env_file():
    """A value filled in in .env wins over one already on the computer."""
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, _, value = line.partition("=")
        if value.strip() and not name.lstrip().startswith("#"):
            os.environ[name.strip()] = value.strip()


_load_env_file()


def _get(name, default=""):
    return os.environ.get(name, "").strip() or default


APP_NAME = _get("APP_NAME", "Uttaram")
PHONE_NUMBER = _get("PHONE_NUMBER")
DATABASE_URL = _get("DATABASE_URL")
SARVAM_API_KEY = _get("SARVAM_API_KEY")
GEMINI_API_KEY = _get("GEMINI_API_KEY")
GEMINI_MODEL = _get("GEMINI_MODEL", "gemini-3.8-flash")
APP_SECRET = _get("APP_SECRET") or secrets.token_hex(16)
# The phone agent's password. Worked out from APP_SECRET, so there is one secret fewer to set up.
CALL_TOKEN = hashlib.sha256(f"phone-agent:{APP_SECRET}".encode()).hexdigest()
ON_VERCEL = bool(_get("VERCEL"))
# Opens the office desk. Without one, the desk stays closed.
OFFICE_PASSWORD = _get("OFFICE_PASSWORD")
# Call backs stay off until both are set. The route is where the call-back agent lives in Sarvam:
# org/workspace/agent/version/connection
VOICE_AGENTS_KEY = _get("VOICE_AGENTS_KEY")
CALL_BACK_ROUTE = _get("CALL_BACK_ROUTE")
CALL_BACKS_ON = bool(VOICE_AGENTS_KEY and CALL_BACK_ROUTE and PHONE_NUMBER)
# Talking to the phone agent in the browser. The ID of the agent that answers the helpline.
WEB_AGENT = _get("WEB_AGENT")
WEB_CALLS_ON = bool(VOICE_AGENTS_KEY and WEB_AGENT and CALL_BACK_ROUTE.count("/") >= 1)
# WhatsApp stays off until all four are set. They come from the app's page on developers.facebook.com,
# apart from the verify token, which is any text you make up and type in both places.
WHATSAPP_TOKEN = _get("WHATSAPP_TOKEN")
WHATSAPP_PHONE_ID = _get("WHATSAPP_PHONE_ID")
WHATSAPP_ACCOUNT_ID = _get("WHATSAPP_ACCOUNT_ID")  # optional, see _connect in whatsapp.py
WHATSAPP_APP_SECRET = _get("WHATSAPP_APP_SECRET")
WHATSAPP_VERIFY_TOKEN = _get("WHATSAPP_VERIFY_TOKEN")
WHATSAPP_ON = bool(WHATSAPP_TOKEN and WHATSAPP_PHONE_ID and WHATSAPP_APP_SECRET and WHATSAPP_VERIFY_TOKEN)
# WhatsApp through Vonage's free test number instead. Needs WHATSAPP_VERIFY_TOKEN too.
VONAGE_API_KEY = _get("VONAGE_API_KEY")
VONAGE_API_SECRET = _get("VONAGE_API_SECRET")
VONAGE_NUMBER = _get("VONAGE_NUMBER", "14157386102")  # their shared test number
VONAGE_ON = bool(VONAGE_API_KEY and VONAGE_API_SECRET and WHATSAPP_VERIFY_TOKEN)
WHATSAPP_NUMBER = _get("WHATSAPP_NUMBER")  # only for the link on the website
CONTACT_EMAIL = _get("CONTACT_EMAIL")  # shown on the privacy page, for deleting a complaint
SITE_ADDRESS = _get("VERCEL_PROJECT_PRODUCTION_URL")  # Vercel fills this in

MAX_QUESTIONS = 3
MAX_TURNS = 8  # questions plus corrections in one phone call
MAX_TEXT = 3000

# Limits, so nobody can use up the Sarvam credits
ASSISTS_PER_VISITOR_PER_HOUR = 30
ASSISTS_PER_DAY = 600
LOOKUPS_PER_HOUR = 10
BILLS_PER_VISITOR_PER_HOUR = 10
BILLS_PER_DAY = 100  # about a rupee each
BILL_SECONDS = 45  # reading one usually takes 7
REPLIES_PER_VISITOR_PER_HOUR = 10
REPLIES_PER_DAY = 100
WEB_CALLS_PER_VISITOR_PER_HOUR = 5
WEB_CALLS_PER_DAY = 30  # about 7 rupees for two minutes
READS_PER_VISITOR_PER_HOUR = 40
READS_PER_DAY = 400
CLIPS_PER_VISITOR_PER_HOUR = 40
CLIPS_PER_DAY = 400  # half a minute costs 25 paise
MAX_UPLOAD = 4_000_000  # Vercel refuses anything over 4.5 MB
PASSWORD_TRIES_PER_HOUR = 8
DESK_HOURS = 12  # how long an officer stays signed in
CALL_BACK_HOURS = (9, 21)  # India time. Nobody is rung early or late
CALL_BACKS_PER_DAY = 20
CALL_BACKS_PER_NUMBER = 3  # in a day
TURNS_PER_CALL = 60  # one sentence can arrive in several growing pieces
SAME_BREATH_SECONDS = 5.5  # too soon to have heard a question and answered it (8 on a real call)
ANSWERS_PER_CALL = 3  # questions answered while saving, so the call still gets there
MESSAGES_PER_CHAT_PER_HOUR = 60
CHAT_PAUSE_SECONDS = 2  # people send one thought as several short messages
TURN_SECONDS = 120  # the longest one reply may take before another may start
VOICE_SECONDS = 180  # the longest voice note
HICCUPS_PER_CALL = 2  # how often the AI may fail before a caller is asked to ring again
