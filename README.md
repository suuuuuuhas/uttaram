# Uttaram

Ring a number and say what went wrong, in your own language. Uttaram writes the complaint, finds the right office in India and tells you how to send it. You can also type it, say it or photograph the bill on the website, or send a message or a voice note on WhatsApp.

**Call it:** [+91 80642 77137](tel:+918064277137), day or night, in Telugu, Hindi, English or eight more languages

**Or use the website:** https://uttaram.vercel.app

> **This is a demo.** Complaints are saved in this project only. Nothing is sent to the government or to any company.

*Uttaram* is Sanskrit for "answer". In Telugu it also means "letter". Built for the Sarvam Year-End Hackathon.

## Two ideas to look at first

**The agent can't leak what it doesn't know.** When your complaint moves, the agent can ring you, but someone else may pick up. So it starts the call without knowing what the complaint is about. You say what you had complained about, our site checks, and only then does the agent get the news. [How a call back goes](#how-a-call-back-goes)

**One model writes, another checks.** Sarvam 105B writes the complaint, and Prism checks every draft for facts that were added, lost or swapped. We planted 78 made-up facts to test it. It caught all 78, and flagged none of the 26 clean ones. [How it uses Sarvam](#how-it-uses-sarvam)

## The problem

A wrong UPI payment, a stuck PF claim, a dry tap and a shop that won't refund you all go to different offices, with different websites and helplines. If you don't know which office to use, or can't write a formal complaint, it's hard to even start.

## What it does

1. You describe the problem in your own words.
2. It asks up to three short questions, in your language.
3. It reads the facts back to you and shows the finished complaint in English, which you can correct.
4. You agree, and it saves the complaint and gives you a 6-digit reference.
5. It tells you the official office, helpline and website, with text ready to paste.

It covers 28 kinds of problem, from local (water, roads, ration) to national (PF, income tax, passport, railways) to private companies (shopping, banks, airlines) and disputes with a landlord or neighbour. The list is in [`app/directory.yaml`](app/directory.yaml), and every entry links to the official page it was checked against. Where no official helpline was found, it says so instead of guessing.

## What works today

| Part | Status on 28 December 2026 |
|---|---|
| Phone calls: describe a problem, file it, check an old one, ask where to complain | Working |
| Website: write, file and track a complaint | Working |
| Website: speak instead of typing | Working |
| Website: add a photo of the bill, and it reads the shop, date, amount and numbers | Working |
| Officer page: read a complaint, move it on, leave a note | Working, opens with a password |
| Website: understand a letter you got, and write an answer to it | Working |
| Website: download the complaint as a letter to sign | Working |
| Website: press one button and talk to the agent, which greets you in your language | Working |
| Website: a report card when the talk ends, in your language, that can be read aloud | Working |
| Website: the main screens in 12 languages | Working. Native speakers haven't checked the wording yet |
| Call backs: the agent rings you when your complaint moves | Working |
| WhatsApp: text and voice notes | Working, on Vonage's free test number (each phone joins it once first) |

Phone calls come first, because an ordinary call needs no app, typing or internet.

## Languages

| Language | Phone call | Website, typed | Website, spoken | WhatsApp |
|---|---|---|---|---|
| Telugu | ✅ | ✅ | ✅ | ✅ |
| Hindi | ✅ | ✅ | ✅ | ✅ |
| Tamil | ✅ | ✅ | ✅ | ✅ |
| Kannada | ✅ | ✅ | ✅ | ✅ |
| Malayalam | ✅ | ✅ | ✅ | ✅ |
| Marathi | ✅ | ✅ | ✅ | ✅ |
| Gujarati | ✅ | ✅ | ✅ | ✅ |
| Bengali | ✅ | ✅ | ✅ | ✅ |
| Punjabi | ✅ | ✅ | ✅ | ✅ |
| Odia | ✅ | ✅ | ✅ | ✅ |
| English | ✅ | ✅ | ✅ | ✅ |
| Assamese | Waits for Sarvam's voice, now in beta | ✅ | Not tested yet | ✅ |

You can mix languages, and switch halfway through a call. The finished complaint is in English, for the office, and the questions and the summary are in yours. The website's own buttons and headings are in English.

Hindi and Marathi share a script, and so do Bengali and Assamese. The code looks for words and letters only one of them has, so nobody is answered in their neighbour's language.

## How a call goes

1. You say what happened. It reacts like a person, then asks for one missing detail at a time.
2. It tells the story back in a sentence and asks if it should save it.
3. It checks your phone number, saves the complaint and reads out a 6-digit number, one digit at a time, so you can write it down.
4. It tells you which real office to go to.

Two problems in one call become two complaints, each for its own office. If you lost your complaint number, it finds the complaint from the phone you ring from, once you say what it was about. If a price sounds misheard, such as 1,017.99 for "seventeen ninety-nine", it asks before saving.

If you're scared, it comforts you first. If you're only teasing it, it teases back.

## How a call back goes

An officer moves your complaint on, and if you asked for it, the agent rings you with the news. A family member might pick up, so the agent isn't told what the complaint is about. You say what you had complained about, our site checks that it matches, and only then does the agent get the news. In an earlier version it was simply told to keep quiet, and in a practice call it told someone else about a rejected PF claim.

## How reading a letter goes

People often get a rejection they can't follow. Paste it, or add a photo or screenshot, and Document AI reads it. 105B says what it means and what to do next, in the language you choose. Say what you want to tell the office, and it writes the answer in English. It writes no answer until you've said what you want, because in a test it admitted something on the person's behalf.

If Prism thinks the message is a scam, you get fixed words in your language and 1930, and nothing the AI wrote. In a test the AI's own next step was to pay the scammer.

## How a WhatsApp chat goes

You type or send a voice note, in any of the twelve languages. It asks what's missing, shows the finished complaint, and says in your own language what it says. Three buttons follow: save it, change something, start again. Only that button or a clear yes saves anything. If you sent a voice note, you get one back as well as the text.

On a call an AI leads and our code advises it. In a chat our code leads and the AI only words the friendly lines, so a complaint number or a helpline can't be made up.

## How it uses Sarvam

| Product | Job |
|---|---|
| Voice Agents | Answers the phone. The agent's instructions are in [`agent/instructions.md`](agent/instructions.md), and it asks [`app/calls.py`](app/calls.py) what to do at each step |
| Prism (`sarvam-prism`) | Picks the office and urgency, spots emergencies and despair, finds which detail is missing, and checks every draft for facts that were added, lost or swapped |
| Sarvam 105B (`sarvam-105b-conversations`) | Writes the complaint, the read-back and the next question, and repairs a draft when Prism finds a fault |
| Sarvam Translate | Puts a draft into English when 105B wrote it in the caller's language, and the official advice into theirs on WhatsApp |
| Saaras (`saaras:v4`) | Hears voice notes on WhatsApp |
| Dictate | Lets people speak instead of typing on the website. It keeps only the corrected version of "five days, no, six days" |
| Document AI | Extract reads the shop, item, date, amount and numbers from a photo of a bill. Parse reads a whole letter |
| Token Factory (`glm5.3-flash`) | Runs GLM, an open model that writes the complaint when 105B fails twice. 105B and Prism are reached through it too |
| Bulbul (`bulbul:v4-flash`) | Answers them aloud, in the same voice as the phone agent |

A few things we measured on the way:

- **Digits.** With commas between them, Bulbul read numbers too fast to write down. A full stop after each digit and "then" in the middle fixed it. The numbers are English words in the caller's own script, so Telugu callers hear "nine", not "తొమ్మిది".
- **Prism ignores `criteria` on yes or no questions.** With the guidance moved inside the question, it caught all 78 made-up facts we planted.
- **The writing step never sees the list of details an office wants.** When it did, items from that list turned up in complaints as if the person had said them.
- **A bill in sentences.** Given "shop: SoundBazaar, amount: Rs. 1,799", Prism missed the shop when the story was in Telugu, Tamil or Hindi, and it was asked for again. Given "My bill is from SoundBazaar", it found every detail.
- **People don't pause for a phone agent.** A long story arrives in growing pieces. A question the caller talked over used to count as asked, so a complaint was saved without the shop's name. Now it is asked again.
- **Amounts in voice notes.** Saaras often wrote the Tamil for 900 as 9,000, but its word-for-word mode got it right. So each note is heard both ways, and Prism looks for every number in the spoken words. It caught 25 of 26 wrong amounts we planted.

If Sarvam 105B fails twice, GLM on Token Factory takes over the writing. We tried it and Gemma on nine sample complaints: GLM kept every fact, and Gemma lost one in two of them. If GLM fails as well, Gemini can step in, but only when a Gemini key is set.

## Safety

- **Emergencies** get "call 112" straight away, and no complaint is taken.
- **Online fraud** gets "call 1930" before anything else, because quick reporting can help freeze the money.
- **Someone who may be thinking of ending their life** is pointed to Tele MANAS (14416), and the complaint waits.
- **OTPs, PINs, Aadhaar, card and account numbers** are hidden before the text reaches the AI or the database.
- **Looking up a complaint** needs both the reference and the phone number it was filed with.
- **Call backs** go only to people who said yes, between 9 AM and 9 PM, with a daily limit. Harassment complaints are never rung about.
- **Officers** see the last four digits of a phone number, never the rest.
- **WhatsApp messages** count only if they came from Meta or Vonage. Recordings are never kept here, and words wait in the database only until they are answered.
- **Bill photos** aren't kept here, but Sarvam keeps documents for 45 days. The page says so next to the button.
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

## Switch on WhatsApp

There are two ways in, and the chat is the same in both. Each stays off until its keys are set.

### Vonage's free test number

Good for trying it out. It needs no business papers, and allows 100 messages a month, so a whole reply goes out as one message with numbered choices.

1. Make an account at [dashboard.vonage.com](https://dashboard.vonage.com) and open **Messages API Sandbox**.
2. Put `VONAGE_API_KEY` and `VONAGE_API_SECRET` into Vercel, along with a `WHATSAPP_VERIFY_TOKEN`, which is any 15 or more letters and numbers you make up. Then deploy.
3. In the sandbox, set both webhooks, inbound and status, to `https://your-site/api/vonage/` followed by those letters. They are what keeps strangers out, so don't share the address.
4. Follow the sandbox page to join from your own phone, then send it a message. Everyone who tries it has to join once.

### Meta's own number

For real use, with no company in between. Meta locked our new account until a business is verified, even for its test number (26 December 2026).

1. On [developers.facebook.com](https://developers.facebook.com/apps), make an app and add **WhatsApp** to it. Meta gives you a free test number.
2. Put these into Vercel (or `.env`), then deploy:

| Key | Where it is |
|---|---|
| `WHATSAPP_PHONE_ID` | WhatsApp > API Setup, "Phone number ID" (not the number itself) |
| `WHATSAPP_ACCOUNT_ID` | Next to it, "Messaging account ID". With it, the site asks Meta to pass on real messages when you do step 3, or press Test next to **messages**. Meta's page doesn't mention this, and without it only Meta's own test arrives |
| `WHATSAPP_TOKEN` | API Setup > Generate access token. That one runs out quickly. For one that lasts, make a system user in Business Settings with the permissions `whatsapp_business_messaging` and `whatsapp_business_management` |
| `WHATSAPP_APP_SECRET` | App settings > Basic, "App secret" |
| `WHATSAPP_VERIFY_TOKEN` | Any text you make up |

3. In WhatsApp > Configuration, set the callback address to `https://your-site/api/whatsapp`, type the same verify token, and subscribe to **messages**.
4. Under **Publish**, publish the app. Meta asks for a privacy page, which is at `https://your-site/privacy`. Set `CONTACT_EMAIL` so people can ask for their complaint to be deleted.
5. In API Setup, add your own phone under "To", then send the test number a message.

A test number only talks to phones you have added there. For everyone else, add a real number, and put it in `WHATSAPP_NUMBER` to show a link on the website.

## Tests

```
pytest
python tests/try_samples.py
python tests/try_calls.py
python tests/try_rings.py
python tests/try_whatsapp.py
```

`pytest` uses fake AI replies, so it is free. `try_samples.py` sends real-sounding complaints in Telugu, Hindi and English through the real models, and reports any that went to the wrong office, lost a fact or gained one. `try_calls.py` has one AI play twelve callers (angry, frightened, confused, joking) against the real phone instructions, and scores how human each reply sounds. `try_rings.py` does the same for call backs, including someone else picking up, and reports anything that leaked. `try_whatsapp.py` plays eight WhatsApp chats, some in real voice notes, without sending anything to WhatsApp.

## Where things are

| File | Job |
|---|---|
| `agent/instructions.md` | What the phone agent is told |
| `app/calls.py` | What the phone agent does at each step |
| `app/office.py` | The officer page |
| `app/ring.py`, `agent/call_back.md` | Call backs, and what the agent that makes them is told |
| `app/vonage.py` | Carries the WhatsApp chat over Vonage's test number |
| `app/whatsapp.py`, `app/whatsapp.yaml` | The WhatsApp chat, and its fixed lines in twelve languages |
| `app/talk.py` | What someone in a chat wants, and how a friend would answer |
| `app/voice.py` | Hears and speaks voice notes |
| `app/dictate.py` | Turns speech on the website into text |
| `app/bill.py` | Reads a photo of a bill |
| `app/reply.py` | Explains a letter somebody got, and drafts an answer |
| `app/letter.py` | The complaint as a PDF to print and sign |
| `app/web_call.py`, `app/static/talk.js`, `web/` | Calls in the browser. The key stays on the server |
| `app/card.py`, `app/static/words.js` | The report card, and reading the page aloud |
| `app/words.yaml` | The website's words in 12 languages |
| `app/intake.py` | The one path every complaint takes |
| `app/ai.py` | Picks the office, writes the complaint and checks it |
| `app/directory.yaml` | Offices, helplines and official links |
| `app/privacy.py` | Hides secrets |
| `app/store.py` | Saves and finds complaints |
| `app/main.py` | Website |
