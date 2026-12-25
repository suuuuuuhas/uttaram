# Uttaram

Say what went wrong, in Telugu, Hindi or English. Uttaram writes the complaint, finds the right office in India and tells you how to send it.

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
| Website: write, file and track a complaint | Working |
| Phone calls: file, check and get called back | Next |
| WhatsApp text and voice notes | Planned |
| More Indian languages | Planned |

Phone calls are the main goal, because an ordinary call needs no app, typing or internet.

## How it uses Sarvam

| Model | Job |
|---|---|
| Prism (`sarvam-prism`) | Picks the office and urgency, spots emergencies, and finds which detail is still missing |
| Sarvam 105B (`sarvam-105b-conversations`) | Writes the complaint, the read-back and the next question |
| Prism again | Compares the draft with what you said. If a fact was added or lost, or it mixed up who did what, 105B repairs it |

The writing step never sees the list of details an office wants. When it did, items from that list turned up in complaints as if the person had said them. So Prism checks the list, and 105B only words the question.

If Sarvam 105B is down, Gemini can take over the writing. This only happens when a Gemini key is set.

## Safety

- **Emergencies** get "call 112" straight away, and no complaint is taken.
- **Online fraud** gets "call 1930" before anything else, because quick reporting can help freeze the money.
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
```

`pytest` uses fake AI replies, so it is free. `try_samples.py` sends real-sounding complaints in Telugu, Hindi and English through the real models, and reports any that went to the wrong office, lost a fact or gained one.

## Where things are

| File | Job |
|---|---|
| `app/intake.py` | The one path every complaint takes |
| `app/ai.py` | All AI calls |
| `app/directory.yaml` | Offices, helplines and official links |
| `app/privacy.py` | Hides secrets |
| `app/store.py` | Saves and finds complaints |
| `app/main.py` | Website |
