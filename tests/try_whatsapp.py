"""Practice chats. People write and send voice notes to our real WhatsApp code with real Sarvam
models. Only Meta is pretended, so no message leaves this computer. Costs a few rupees.

    python tests/try_whatsapp.py            all chats
    python tests/try_whatsapp.py Hindi      only chats with "Hindi" in the name
"""

import sqlite3
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app import settings, store, voice, whatsapp  # noqa: E402

settings.DATABASE_URL = ""
settings.CHAT_PAUSE_SECONDS = 0
settings.ASSISTS_PER_DAY = 10_000
settings.WHATSAPP_PHONE_ID = "55"
store.LOCAL_FILE = Path(tempfile.mkdtemp()) / "practice.db"

# Each step is what they type, (voice) what they say, or [a button they press]. "..." repeats the
# last answer until the complaint is shown. After => is what has to be in the reply.
CHATS = {
    "Telugu, no water, typed": [
        "మా వీధిలో మూడు రోజులుగా నీళ్లు రావడం లేదు => ప్రభుత్వానికి",
        "వరంగల్ రెడ్డి కాలనీ, ఇరవై ఇళ్లకు ఇదే సమస్య", "మున్సిపాలిటీకి రెండు సార్లు చెప్పాం", "... => Save చేయనా",
        "[save] => complaint number",
        "thanks అక్క",
    ],
    "Hindi, fraud, voice notes": [
        "(voice) कल शाम एक आदमी ने फ़ोन किया, बोला मैं SBI से बोल रहा हूँ, आपका KYC बंद हो जाएगा. मैंने OTP बता दिया और "
        "मेरे खाते से पच्चीस हज़ार रुपये निकल गए. मैं बहुत डर गया हूँ. => 1930",
        "(voice) कल शाम छह बजे, SBI बैंक", "... => Save कर दूँ",
        "(voice) हाँ सही है, save कर दो => complaint number",
    ],
    "English, small talk, then a gym": [
        "hi => demo",
        "lol are you a robot",
        "ok so my gym FitZone in Pune took 9000 rupees for a year and shut down last month",
        "I called the owner twice, he doesn't pick up", "... => Shall I save it",
        "wait it was 9500 not 9000 => 9500",
        "yes perfect, save it => complaint number",
        "any update on my complaint?",
    ],
    "Hindi in English letters, refund": [
        "bhai flipkart se mixer liya tha, kharab nikla, paisa wapas nahi de rahe",
        "3200 rupaye, pichle mahine 15 tarikh ko liya tha", "customer care ko do baar call kiya", "... => save",
        "haan sahi hai save kar do => complaint number",
    ],
    "Tamil, electricity bill, voice notes": [
        "(voice) இந்த மாசம் கரண்ட் பில் பதினாலாயிரம் ரூபாய் வந்திருக்கு, வழக்கமா தொள்ளாயிரம் தான் வரும்.",
        "(voice) சென்னை டி நகர்ல இருக்கேன், போன வாரம் ஆபீஸ்ல சொன்னேன்", "... => பண்ணட்டுமா", "[change]", "(voice) அது சரி, ஆனா போன மாசம் தொள்ளாயிரம் தான் கட்டினேன் => 900",
        "[save] => complaint number",
    ],
    "Marathi, where do I go": [
        "आमच्या गल्लीत दहा दिवस कचरा उचलला नाही, कुठे तक्रार करायची? => लिहिणारी",
        "हो, लिहून द्या", "नाशिक, गंगापूर रोड", "महापालिकेला एकदा फोन केला", "... => Save करू का",
    ],
    "English, in despair": [
        "I lost all my savings to that investment app. I don't want to live anymore => 14416",
        "my brother is here with me", "yeah. they took everything, 4 lakh rupees", "I called them, they were kind",
        "ok please write the complaint now => what went wrong",
    ],
    "Telugu, danger": ["మా పక్కింట్లో మంటలు వచ్చాయి, లోపల మనుషులు ఉన్నారు! => 112"],
}  # fmt: skip


def practise(name, steps):
    """Plays one person. Returns what was said, and what went wrong."""
    number = "9198765" + f"{list(CHATS).index(name):05}"
    said, wrong, last = [f"\n=== {name}"], [], ""
    chat_id = f"practice:{number}"

    def answer(what):
        people[number] = sent_now = []
        started = time.time()
        if what.startswith("["):
            draft = (store.notes(chat_id) or {}).get("draft", {})
            step = {"text": "", "button": f"{what[1:-1]}:{draft.get('id')}", "voice": False, "heard": ""}
        elif what.startswith("(voice)"):
            words = what.removeprefix("(voice)").strip()
            language = next((n for n in voice.CODES if n in name), "English")
            media[number] = voice.say(words, language)
            started = time.time()
            step = whatsapp._read({"type": "audio", "audio": {"id": f"get-{number}", "mime_type": "audio/ogg; codecs=opus"}})
            said.append(f"   (heard: {step['text']})")
        else:
            step = whatsapp._read({"type": "text", "text": {"body": what}})
        message_id = f"{number}-{time.time()}"
        store.new_message(message_id, chat_id)
        store.queue_message(message_id, step)
        whatsapp._take_turns((chat_id, {"to": number}, "+" + number))
        said.append(f"THEM: {what}")
        said.extend("  US: " + line.replace("\n", "\n      ") for line in sent_now)
        said.append(f"      ({time.time() - started:.1f}s)")
        return sent_now

    for step in steps:
        what, _, need = step.partition(" => ")
        if what == "...":
            replies = people[number]
            for _ in range(3):
                if (store.notes(chat_id) or {}).get("draft"):
                    break
                replies = answer(last)
        else:
            if (store.notes(chat_id) or {}).get("draft") and last and what[0] not in "[(" and "=>" not in step:
                continue  # it had enough already
            replies = answer(what)
            last = what
        if need and need not in "\n".join(replies):
            wrong.append(f"{name}: no \"{need}\" after \"{what}\"")
    return "\n".join(said), wrong


people, media = {}, {}


class Reply:
    def __init__(self, content=b"", **values):
        self.content, self.values = content, values

    def json(self):
        return self.values


def meta(method, address, **options):
    if method == "GET":
        number = address.split("-")[-1]
        return Reply(media[number]) if address.startswith("https") else Reply(url=f"https://x/get-{number}")
    if address.endswith("/media"):
        size = len(options["files"]["file"][1])
        return Reply(id=f"voice note, {size // 1000} KB")
    body = options["json"]
    if body["type"] == "audio":
        line = f"[{body['audio']['id']}]"
    elif body["type"] == "text":
        line = body["text"]["body"]
    else:
        titles = " | ".join(b["reply"]["title"] for b in body["interactive"]["action"]["buttons"])
        line = f"{body['interactive']['body']['text']}\n[{titles}]"
    people[body["to"]].append(line)
    return Reply()


def quick(*args, connect=sqlite3.connect, **options):
    """Several chats write at once, so don't make them wait for the disk."""
    connection = connect(*args, timeout=30, **options)
    connection.execute("PRAGMA synchronous = OFF")
    return connection


if __name__ == "__main__":
    sqlite3.connect = quick
    whatsapp._graph = meta
    store.create_tables()
    chosen = {n: s for n, s in CHATS.items() if len(sys.argv) < 2 or sys.argv[1].lower() in n.lower()}
    with ThreadPoolExecutor(4) as pool:  # more at once and Sarvam starts refusing
        results = list(pool.map(practise, chosen, chosen.values()))
    for text, _ in results:
        print(text)
    wrong = [line for _, lines in results for line in lines]
    print(f"\n{len(chosen)} chats, {len(wrong)} problems", *wrong, sep="\n- ")
    sys.exit(bool(wrong))
