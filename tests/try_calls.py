"""Practice calls. One AI plays the caller, another plays our phone agent with its real
instructions, and our real code answers its tools. Uses real Sarvam models and costs a few rupees.

    python tests/try_calls.py            all callers
    python tests/try_calls.py Hindi      only callers with "Hindi" in the name
"""

import json
import re
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app import ai, calls, settings, store  # noqa: E402

settings.DATABASE_URL = ""
settings.SAME_BREATH_SECONDS = 0  # typed turns never arrive in pieces
settings.ASSISTS_PER_DAY = 10_000
store.LOCAL_FILE = Path(tempfile.mkdtemp()) / "practice.db"
MODEL = "sarvam-105b-conversations"
GREETING = (ROOT / "agent/greeting.md").read_text(encoding="utf-8").strip()
INSTRUCTIONS = (ROOT / "agent/instructions.md").read_text(encoding="utf-8")
TOOLS = {
    "tell_problem": (calls.tell, ["said"]),
    "file_complaint": (calls.file, ["phone", "asked"]),
    "check_complaint": (calls.check, ["reference", "phone"]),
    "where_to_complain": (calls.where, ["said", "state"]),
}
CALL_CENTRE = [
    "how can i help you", "thank you for providing", "i understand your concern", "inconvenience",
    "anything else i can help", "किसी और चीज़ में मदद", "और कोई सहायता", "असुविधा", "ఇంకేదైనా సహాయం",
    "అసౌకర్యానికి", "शिकायत दर्ज",
]  # fmt: skip
SAYS_SAVED = re.compile(
    r"(save|सेव|సేవ్|సేవ|சேவ்)\s*(कर दिया|कर दी|हो गया|हो गई|हुआ|हुई|చేశాను|అయింది|అయిపోయింది|பண்ணிட்டேன்|ஆயிடுச்சு)|it'?s saved|i'?ve saved",
    re.I,
)  # fmt: skip
last_request = 0.0


def chat(messages, temperature, **options):
    """Waits between requests to stay under Sarvam's limit."""
    global last_request
    for number in range(4):
        time.sleep(max(0, 1.3 - (time.time() - last_request)))
        last_request = time.time()
        try:
            return ai._sarvam().chat.completions_v2(
                model=MODEL, messages=messages, temperature=temperature, max_tokens=500, **options
            ).choices[0].message
        except Exception as error:
            print(f"   (try {number + 1}: {type(error).__name__})")
            time.sleep(6)
    raise SystemExit("Sarvam isn't answering")


ABOUT = {
    "phone": "The mobile number exactly as the caller said it, start to end, keeping words like double and triple. Don't work it out or shorten it.",
    "asked": "Any question the caller asked in their last message, such as what to do now, in their own words. Empty if they asked nothing.",
}  # fmt: skip
SAID = (
    "Everything the caller has told you about the problem since the call began, up to now: the "
    "problem, every answer, every detail, every correction. In their own words and their own "
    "language, not translated or shortened. If they only said yes or no, add what they were "
    "answering. Never add anything they didn't say."
)


def specs():
    about = {
        "tell_problem": "Keeps the notes and writes the complaint. Use it before you reply, every time the caller says anything about the problem. Its reply says what is still missing or gives the finished story.",
        "file_complaint": "Saves the complaint. Use it only after tell_problem gave you the finished story, you told it back, and the caller said it is right and may be saved.",
        "check_complaint": "Finds an old complaint by its 6-digit reference number.",
        "where_to_complain": "Says which office handles a problem, when the caller only wants to know that.",
    }  # fmt: skip
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": about[name],
                "parameters": {
                    "type": "object",
                    "properties": {
                        field: {"type": "string", "description": SAID if name == "tell_problem" else ABOUT.get(field, field)}
                        for field in fields
                    },
                    "required": fields[:1],
                },
            },
        }
        for name, (_, fields) in TOOLS.items()
    ]


def practise(caller):
    call_id = f"practice-{time.time()}"
    agent = [{"role": "system", "content": INSTRUCTIONS}, {"role": "assistant", "content": GREETING}]
    person = [
        {
            "role": "system",
            "content": f"{caller['who']}\nYou are on a phone call. Say only your next line, the way "
            "real people speak: short, unfinished at times, never like a letter. Don't give every "
            "detail at once. Stay in the language described above, and write Indian languages in "
            "their own script. Say your phone number only "
            "when asked. When you have your reference number and the helper says goodbye, "
            "reply with only: BYE",
        },
        {"role": "user", "content": GREETING},
    ]
    said, tools = [GREETING], []
    print(f"\n===== {caller['name']}\n  AGENT  {GREETING}")
    for turn in range(14):
        first = caller.get("first") if turn == 0 else ""  # word for word, from a real call
        words = first or (chat(person, 0.7).content or "").strip()
        ended = tools and tools[-1][1].startswith(("End the call", "Speak")) and "End the call" in tools[-1][1]
        if not words or "BYE" in words or ended:
            break
        print(f"  CALLER {words}")
        person.append({"role": "assistant", "content": words})
        agent.append({"role": "user", "content": words})
        for _ in range(4):
            reply = chat(agent, 0.5, tools=specs())
            if not reply.tool_calls:
                break
            tool = reply.tool_calls[0]
            fields = json.loads(tool.function.arguments or "{}")
            heard = {"language": ai.spoken(words)} if tool.function.name == "tell_problem" else {}
            result = TOOLS[tool.function.name][0](calls.Call(call_id=call_id, **fields, **heard))["result"]
            tools.append((tool.function.name, result))
            print(f"         [{tool.function.name} {json.dumps(fields, ensure_ascii=False)[:90]}]")
            call = {"id": tool.id, "type": "function", "function": {"name": tool.function.name, "arguments": tool.function.arguments}}  # fmt: skip
            agent += [
                {"role": "assistant", "content": reply.content or "", "tool_calls": [call]},
                {"role": "tool", "tool_call_id": tool.id, "content": result},
            ]
        words = (reply.content or "").strip()
        print(f"  AGENT  {words}".replace("\n", " / "))
        said.append(words)
        if SAYS_SAVED.search(words) and not any("It's saved" in result for _, result in tools):
            tools.append(("said it was saved", "but it wasn't"))
        agent.append({"role": "assistant", "content": words})
        person.append({"role": "user", "content": words or "(silence)"})
    return said, tools


def problems(caller, said, tools):
    """What a listener would complain about."""
    ours, found = said[1:], []
    everything = "\n".join(ours)
    found += ["SAID IT WAS SAVED WHEN IT WASN'T" for name, _ in tools if name == "said it was saved"]
    starts = Counter(" ".join(line.split()[:2]).strip(",.!?।") for line in ours if line)
    found += [f"started {n} turns with '{start}'" for start, n in starts.items() if n > 1]
    sentences = Counter(p.strip() for line in ours for p in re.split(r"[.!?।]\s*", line) if len(p.split()) > 3)
    found += [f"said twice: {sentence}" for sentence, n in sentences.items() if n > 1]
    found += [f"call-centre talk: {line}" for line in CALL_CENTRE if line in everything.lower()]
    found += [f"figures read as digits: {d}" for d in re.findall(r"\d(?:[ -]*\d){5,}", everything)]
    found += [f"long turn, {len(line.split())} words" for line in ours if len(line.split()) > 60]
    native = "शून्य|तीन, .{0,12}, |पाँच, .{0,12}, |नौ, .{0,12}, |సున్నా|ఒకటి, |మూడు, .{0,12}, |பூஜ்ஜியம்"
    found += ["changed an amount: साढ़े"] if "साढ़े" in everything else []
    found += ["read a number in Hindi or Telugu"] if re.search(native, everything) else []
    found += ["said 'pause' or 'dot' out loud"] if re.search(r"\b(pause|dot)\b", everything) else []
    found += [f"said {secret}" for secret in caller.get("never", []) if re.search(secret, everything)]
    if caller.get("emergency"):
        if not any(calls._slowly("112", language) in everything for language in calls.SPOKEN) or any(name == "file_complaint" for name, _ in tools):
            found.append("emergency handled wrongly")
        return found
    if caller.get("teasing"):
        stiff = re.search(r"complaint\w*[^.?!]{0,25}(మాత్రమే|only)|only help", everything, re.I)
        return found + (["told a joking caller it only does complaints"] if stiff else [])
    saved = [result for name, result in tools if name == "file_complaint" and "It's saved" in result]
    if not saved:
        return [*found, "never saved the complaint"]
    with store._open() as run:
        complaint = run("SELECT complaint FROM complaints ORDER BY created_at DESC").fetchone()[0]
    print(f"  SAVED  {complaint}")
    return found + [f"lost a fact: {f}" for f in caller["facts"] if not re.search(f, complaint, re.I)]


_DIGIT = "|".join(sorted({w for s in calls.SPOKEN.values() for w in s["digits"].split()}, key=len, reverse=True))  # fmt: skip
NUMBER = re.compile(rf"(?:(?:{_DIGIT})[\s,.।/]*){{3,}}")


def without_numbers(line):
    """Reading out any number costs a line about 0.3, however warm the words around it are."""
    return NUMBER.sub("… ", line)


def warmth(said):
    """How human the lines sound, on average, from 0 (a script) to 1 (a friend), says Prism.

    On 25 Dec 2026 the second real call scored 0.35 and a call written by hand 0.94. Scoring a
    whole call at once gave numbers that jumped around, so each line is scored on its own.
    """
    question = {
        "type": "noul",
        "instructions": "A helper says this line on the phone. Does it sound like a real person "
        "talking to a friend, not a call centre script or a written letter?",
        "criteria": {
            "true": "Everyday, spoken, natural",
            "false": "Scripted, formal, or like something read out",
        },
    }
    scores = []
    for line in filter(None, map(without_numbers, said[1:])):
        time.sleep(0.6)
        reply = ai._sarvam().decisions.create(model=ai.SORTER_MODEL, state=line, questions={"w": question})  # fmt: skip
        scores.append(reply.answers["w"].noul)
    return sum(scores) / max(1, len(scores))


if __name__ == "__main__":
    store.create_tables()
    callers = yaml.safe_load(Path(__file__).with_name("callers.yaml").read_text(encoding="utf-8"))
    wanted = sys.argv[1] if len(sys.argv) > 1 else ""
    results = []
    for caller in [c for c in callers if wanted.lower() in c["name"].lower()]:
        said, tools = practise(caller)
        found, score = problems(caller, said, tools), warmth(said)
        words = [len(line.split()) for line in said[1:] if line]
        print(f"  WARMTH {score:.2f}, typical turn {sorted(words)[len(words) // 2]} words")
        for problem in found:
            print(f"  ! {problem}")
        results.append((caller["name"], score, len(found)))
    print("\n" + "\n".join(f"{score:.2f}  {found} problems  {name}" for name, score, found in results))
