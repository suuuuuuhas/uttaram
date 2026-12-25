# Uttaram

Ring a number and say what went wrong, in your own language. Uttaram writes the complaint, finds the right office in India and tells you how to send it. You can also type it on the website.

**Try it:** https://uttaram.vercel.app

*Uttaram* is Sanskrit for "answer". In Telugu it also means "letter".

> **This is a demo.** Complaints are saved in this project only. Nothing is sent to the government or to any company.

Built for the Sarvam Year-End Hackathon.

## The problem

A wrong UPI payment, a stuck PF claim, a dry tap and a shop that won't refund you all go to different offices, with different websites and helplines. If you don't know which office to use, or can't write a formal complaint, it's hard to even start.

## What it does

1. You describe the problem in your own words.
2. It asks up to three short questions, in your language.
3. It reads the facts back to you and shows the finished complaint in English, which you can correct.
4. You agree, and it saves the complaint and gives you a 6-digit reference.
5. It tells you the official office, helpline and website, with text ready to paste.

It covers 25 kinds of problem, from local (water, roads, ration) to national (PF, income tax, passport, railways) to private companies (shopping, banks, airlines). The list is in [`app/directory.yaml`](app/directory.yaml), and every entry links to the official page it was checked against. Where no official helpline was found, it says so instead of guessing.

## What works today

| Part | Status on 25 December 2026 |
|---|---|
| Phone calls: describe a problem, file it, check an old one, ask where to complain | Working |
| Website: write, file and track a complaint | Working |
| Officer page and call backs when a complaint moves | Being built |
| WhatsApp text and voice notes | Planned |

Phone calls come first, because an ordinary call needs no app, typing or internet.

**Languages on a call:** Telugu, Hindi, Tamil, Kannada, Malayalam, Marathi, Gujarati, Bengali, Punjabi, Odia and English. You can mix them and switch halfway. Assamese is written but waits for Sarvam's voice, which is in beta. The website's own text is in English, and you can type in Telugu, Hindi or English.

## How a call goes

1. You say what happened. It reacts like a person, then asks for one missing detail at a time.
2. It tells the story back in a sentence and asks if it should save it.
3. It checks your phone number, saves the complaint and reads out a 6-digit number, one digit at a time, so you can write it down.
4. It tells you which real office to go to.

If you're scared, it comforts you first. If you're only teasing it, it teases back.

## How it uses Sarvam

| Product | Job |
|---|---|
| Voice Agents | Answers the phone. The agent's instructions are in [`agent/instructions.md`](agent/instructions.md), and it asks [`app/calls.py`](app/calls.py) what to do at each step |
| Prism (`sarvam-prism`) | Picks the office and urgency, spots emergencies and despair, finds which detail is missing, and checks every draft for facts that were added, lost or swapped |
| Sarvam 105B (`sarvam-105b-conversations`) | Writes the complaint, the read-back and the next question, and repairs a draft when Prism finds a fault |
| Sarvam Translate | Puts a draft into English when 105B wrote it in the caller's language |

A few things we measured on the way:

- **Digits.** With commas between them, Bulbul read numbers too fast to write down. A full stop after each digit and "then" in the middle fixed it. The numbers are English words in the caller's own script, so Telugu callers hear "nine", not "తొమ్మిది".
- **Prism ignores `criteria` on yes or no questions.** With the guidance moved inside the question, it caught all 78 made-up facts we planted.
- **The writing step never sees the list of details an office wants.** When it did, items from that list turned up in complaints as if the person had said them.

If Sarvam 105B is down, Gemini can take over the writing. This only happens when a Gemini key is set.

## Safety

- **Emergencies** get "call 112" straight away, and no complaint is taken.
- **Online fraud** gets "call 1930" before anything else, because quick reporting can help freeze the money.
- **Someone who may be thinking of ending their life** is pointed to Tele MANAS (14416), and the complaint waits.
- **OTPs, PINs, Aadhaar, card and account numbers** are hidden before the text reaches the AI or the database.
- **Looking up a complaint** needs both the reference and the phone number it was filed with.
- **Nothing is filed** until the person has read it and agreed.

## Run it on your computer

You need Python 3.12 and a [Sarvam API key](https://indus.sarvam.ai).

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env
```

Put your key in `.env`, then start it:

```
uvicorn app.main:app --reload
```

Open http://localhost:8000. Complaints go into a file called `local.db` until you set `DATABASE_URL` to a Postgres address.

On a Mac or Linux, use `source .venv/bin/activate` and `cp` in place of the second and fourth commands.

## Tests

```
pytest
python tests/try_samples.py
python tests/try_calls.py
```

`pytest` uses fake AI replies, so it is free. `try_samples.py` sends real-sounding complaints in Telugu, Hindi and English through the real models, and reports any that went to the wrong office, lost a fact or gained one. `try_calls.py` has one AI play eleven callers (angry, frightened, confused, joking) against the real phone instructions, and scores how human each reply sounds.

## Where things are

| File | Job |
|---|---|
| `agent/instructions.md` | What the phone agent is told |
| `app/calls.py` | What the phone agent does at each step |
| `app/intake.py` | The one path every complaint takes |
| `app/ai.py` | All AI calls |
| `app/directory.yaml` | Offices, helplines and official links |
| `app/privacy.py` | Hides secrets |
| `app/store.py` | Saves and finds complaints |
| `app/main.py` | Website |
