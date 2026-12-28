// The page's words in twelve languages, reading them aloud, and the report card.
const $ = (id) => document.getElementById(id);
const { words: WORDS, voices: VOICES, app: APP } = JSON.parse($("words").textContent);
const LANG = { English: "en", Hindi: "hi", Telugu: "te", Tamil: "ta", Kannada: "kn", Malayalam: "ml", Marathi: "mr", Gujarati: "gu", Bengali: "bn", Punjabi: "pa", Odia: "or", Assamese: "as", Urdu: "ur" };

function firstLanguage() {
  try {
    const before = localStorage.getItem("language");
    if (WORDS[before]) return before;
  } catch {} // private windows can refuse this
  const phone = navigator.languages.map((code) => code.slice(0, 2));
  return Object.keys(LANG).find((name) => WORDS[name] && LANG[name] === phone.find((code) => code !== "en")) || "English";
}
let language = firstLanguage();
const word = (key, name = language) => (WORDS[name] || WORDS.English)[key];

function speakLanguage(name) {
  language = name;
  document.documentElement.lang = LANG[name];
  document.querySelectorAll("[data-word]").forEach((place) => (place.textContent = word(place.dataset.word)));
  document.querySelectorAll("[data-language]").forEach((button) => button.setAttribute("aria-pressed", button.dataset.language === name));
  document.querySelectorAll("[data-read]").forEach((button) => (button.hidden = !VOICES.includes(name)));
}
document.querySelectorAll("[data-language]").forEach((button) =>
  button.addEventListener("click", () => {
    quiet();
    speakLanguage(button.dataset.language);
    try {
      localStorage.setItem("language", language);
    } catch {}
  }),
);

// One voice at a time. Pressing again stops it.
let playing = null;
function quiet() {
  if (!playing) return;
  playing.sound?.pause();
  if (playing.sound) URL.revokeObjectURL(playing.sound.src);
  playing.label.textContent = playing.before;
  playing = null;
}
async function readAloud(button, text, name) {
  const same = playing?.button === button;
  quiet();
  if (same || !text.trim()) return;
  const label = button.querySelector("[data-word], .label") || button;
  const mine = (playing = { button, label, before: label.textContent, sound: null });
  label.textContent = word("stop", name);
  try {
    const reply = await fetch("/api/read", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: text.slice(0, 1500), language: name }) });
    if (!reply.ok) throw new Error();
    const sound = new Audio(URL.createObjectURL(await reply.blob()));
    if (playing !== mine) return; // stopped while it was loading
    mine.sound = sound;
    sound.addEventListener("ended", quiet);
    await sound.play();
  } catch {
    if (playing === mine) quiet();
  }
}
document.querySelectorAll("[data-read]").forEach((button) =>
  button.addEventListener("click", () =>
    readAloud(button, button.dataset.read.split(" ").map((id) => $(id).textContent).join(" "), language),
  ),
);

// The report card. Its words follow the language of the complaint, which may not be the page's.
function reportCard(found) {
  const card = $("card").content.firstElementChild.cloneNode(true);
  const at = (name) => card.querySelector(`.${name}`);
  card.lang = LANG[found.language];
  card.querySelectorAll("[data-say]").forEach((place) => (place.textContent = word(place.dataset.say, found.language)));
  at("boxes").replaceChildren(...[...found.reference].map((digit) => Object.assign(document.createElement("i"), { textContent: digit })));
  at("boxes").setAttribute("aria-label", [...found.reference].join(" "));
  at("problem").textContent = found.problem;
  at("office").textContent = found.office;
  at("english").textContent = found.office_english;
  at("english").hidden = !found.office_english;
  at("portal").textContent = found.portal;
  at("portal").hidden = !found.portal;
  at("step").textContent = found.step;
  at("ring").hidden = !found.phone;
  at("ring").href = `tel:${found.phone.replace(/[^\d]/g, "")}`;
  at("digits-shown").textContent = found.phone;
  at("note").textContent = found.phone_note;
  at("site").href = found.link;
  at("whole").textContent = found.complaint;
  at("hear").hidden = !found.can_read_aloud;
  at("hear").addEventListener("click", () => readAloud(at("hear"), found.aloud, found.language));
  at("print").addEventListener("click", () => printLetter(found, at("print")));
  return card;
}

async function printLetter(found, button) {
  button.disabled = true;
  notice("");
  try {
    const reply = await fetch("/api/letter", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: found.title, complaint: found.complaint, category: found.category, state: found.state }),
    });
    if (!reply.ok) throw new Error((await reply.json().catch(() => ({}))).error || "Something went wrong. Please try again.");
    const link = Object.assign(document.createElement("a"), { href: URL.createObjectURL(await reply.blob()), download: "complaint-letter.pdf" });
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  } catch (error) {
    notice(error instanceof TypeError ? "Can't reach the site. Check your internet and try again." : error.message);
  } finally {
    button.disabled = false;
  }
}
function notice(text) {
  $("notice").textContent = text;
  $("notice").hidden = !text;
}

function showCards(cards) {
  $("cards").replaceChildren(...cards.map(reportCard));
  $("done").hidden = false;
  $("done").focus({ preventScroll: true });
  $("done").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
}
speakLanguage(language);
