// Walks one complaint through the letter: tell, answer, review, filed.
const $ = (id) => document.getElementById(id);
const LANG = { English: "en", Hindi: "hi", Telugu: "te", Tamil: "ta", Kannada: "kn", Malayalam: "ml", Marathi: "mr", Gujarati: "gu", Bengali: "bn", Punjabi: "pa", Odia: "or", Assamese: "as", Urdu: "ur" };
let answers = [];
let draft = null;

async function send(path, body) {
  let reply;
  try {
    reply = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    throw new Error("Can't reach the site. Check your internet and try again.");
  }
  const data = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(data.error || "Something went wrong. Please try again.");
  return data;
}

function notice(text) {
  $("notice").textContent = text;
  $("notice").hidden = !text;
}

// Runs one step with its button switched off, so a double tap can't send twice.
async function busy(button, words, work) {
  const before = button.textContent;
  button.disabled = true;
  button.textContent = words;
  notice("");
  try {
    await work();
  } catch (error) {
    notice(error.message);
  } finally {
    button.disabled = false;
    button.textContent = before;
  }
}

function write(id, text, phone) {
  const line = $(id);
  if (line.textContent === text) return;
  line.textContent = "";
  if (phone) {
    const link = document.createElement("a");
    link.href = `tel:${phone.replace(/[^\d]/g, "")}`;
    link.textContent = text;
    line.append(link);
  } else line.textContent = text;
  line.classList.remove("written");
  void line.offsetWidth; // restarts the writing animation
  line.classList.add("written");
}

function address(office) {
  $("address").hidden = false;
  $("paper").classList.remove("single");
  const local = office.state_portal;
  const helpline = office.helpline || (local && local.helpline);
  write("to-name", office.department);
  write("to-about", local ? `${office.name}, or ${local.name}` : office.name);
  write("to-call", helpline ? `Call ${helpline}` : "No single helpline. Use the official site.", helpline);
}

// Puts the number to call right under what the person typed, above everything else.
// Returns true when it has just appeared.
function urgent(text, number) {
  const appeared = Boolean(text) && $("urgent").hidden;
  $("urgent").hidden = !text;
  if (!text) return false;
  $("urgent-text").textContent = text;
  $("urgent-call").textContent = `Call ${number}`;
  $("urgent-call").href = `tel:${number}`;
  return appeared;
}

function show(id, focus) {
  $(id).hidden = false;
  (focus ? $(focus) : $(id)).focus?.({ preventScroll: true });
  const behavior = matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
  if ($("urgent").hidden) $(id).scrollIntoView({ behavior, block: "nearest" });
  else $("urgent").scrollIntoView({ behavior, block: "start" });
}

async function next() {
  const reply = await send("/api/assist", { problem: $("problem").value, answers, bill: $("bill").value });
  if (reply.step === "emergency" || reply.step === "crisis") {
    $("ask").hidden = $("review").hidden = true;
    urgent(reply.message, reply.number);
    $("urgent-call").focus();
    return;
  }
  draft = reply;
  address(reply.office);
  if ($("call-back-line")) $("call-back-line").hidden = !reply.office.may_ring;
  const callFirst = urgent(reply.office.warning, reply.office.urgent);
  const lang = LANG[reply.language] || "en";
  if (reply.step === "question") {
    $("question").textContent = reply.question;
    $("question").lang = lang;
    $("answer").value = "";
    $("review").hidden = true;
    // Focusing the answer box opens a phone's keyboard, which would cover the number to call.
    show("ask", callFirst ? "urgent-call" : "answer");
  } else {
    $("ask").hidden = true;
    $("summary").textContent = reply.summary;
    $("summary").lang = lang;
    $("complaint").value = reply.complaint;
    show("review", callFirst ? "urgent-call" : "complaint");
  }
}

// One thing at a time: the start, a new complaint, or a letter somebody got.
const SCREENS = ["start", "tell", "got", "explained"];
function go(to) {
  notice("");
  SCREENS.forEach((id) => ($(id).hidden = id !== to));
  if (to === "start") {
    $("ask").hidden = $("review").hidden = true;
    urgent("");
  }
  const first = { tell: "problem", got: "letter" }[to];
  show(to, first);
}
document.querySelectorAll("[data-go]").forEach((button) => button.addEventListener("click", () => go(button.dataset.go)));

$("tell").addEventListener("submit", (event) => {
  event.preventDefault();
  answers = [];
  busy(event.submitter, "Writing…", next);
});

function answer(button, words) {
  return busy(button, "Writing…", async () => {
    answers.push({ question: draft.question, answer: words });
    try {
      await next();
    } catch (error) {
      answers.pop(); // so trying again doesn't count as another question
      throw error;
    }
  });
}
$("ask").addEventListener("submit", (event) => {
  event.preventDefault();
  const words = $("answer").value.trim();
  if (!words) return notice("Type an answer, or skip this question.");
  answer(event.submitter, words);
});
$("skip").addEventListener("click", (event) => answer(event.target, "I don't know"));

$("review").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.submitter, "Filing…", async () => {
    const filed = await send("/api/complaints", {
      title: draft.title,
      complaint: $("complaint").value,
      category: draft.office.category,
      state: draft.state,
      language: draft.language,
      urgency: draft.urgency,
      phone: $("phone").value,
      agreed: $("agreed").checked,
      call_back: $("call_back")?.checked ?? false,
    });
    [...$("pin").children].forEach((box, i) => (box.textContent = filed.reference[i]));
    $("pin").setAttribute("aria-label", `Reference ${filed.reference.split("").join(" ")}`);
    const { office } = filed;
    const local = office.state_portal;
    const steps = [office.first_step];
    if (office.helpline) steps.push(`Call ${office.helpline}. ${office.helpline_note}`.trim());
    if (local) steps.push(`Use ${local.name}, your state's own portal. ${local.note}`.trim());
    steps.push("Open the official site, sign in yourself and paste your complaint.");
    $("steps").replaceChildren(...steps.map((text) => Object.assign(document.createElement("li"), { textContent: text })));
    $("open").href = local ? local.link : office.link;
    $("tell").hidden = $("review").hidden = true;
    show("filed");
  });
});

// Sends a photo or a recording as it is, without a form around it.
async function upload(path, file) {
  let reply;
  try {
    reply = await fetch(path, { method: "POST", headers: { "Content-Type": file.type }, body: file });
  } catch {
    throw new Error("Can't reach the site. Check your internet and try again.");
  }
  const data = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(data.error || "Something went wrong. Please try again, or type it.");
  return data;
}

// Phone photos are 5 to 10 MB. This keeps the print readable and leaves out where it was taken.
async function smaller(photo) {
  let picture;
  try {
    picture = await createImageBitmap(photo);
  } catch {
    throw new Error("That photo can't be opened here. Try a JPG or PNG.");
  }
  const scale = Math.min(1, 2000 / Math.max(picture.width, picture.height));
  const sheet = document.createElement("canvas");
  sheet.width = Math.round(picture.width * scale);
  sheet.height = Math.round(picture.height * scale);
  sheet.getContext("2d").drawImage(picture, 0, 0, sheet.width, sheet.height);
  return new Promise((done) => sheet.toBlob(done, "image/jpeg", 0.85));
}

function takesPhoto(button, input, words, use) {
  $(button).addEventListener("click", () => $(input).click());
  $(input).addEventListener("change", () => {
    const [photo] = $(input).files;
    $(input).value = ""; // so the same photo can be picked again
    if (photo) busy($(button), words, async () => use(await smaller(photo)));
  });
}
takesPhoto("add-bill", "photo", "Reading the bill, about 10 seconds…", async (photo) => {
  $("bill").value = (await upload("/api/bill", photo)).bill;
  $("bill-box").hidden = false;
  $("bill").focus();
});
takesPhoto("add-letter", "letter-photo", "Reading the letter, about 10 seconds…", async (photo) => {
  $("letter").value = (await upload("/api/read-letter", photo)).letter;
  $("letter").focus();
});

// Speaking instead of typing. Sarvam takes 30 seconds at a time, and people can go again.
const SECONDS = 28;
function speaking(button) {
  const box = $(button.dataset.speak);
  const words = button.textContent;
  let recorder = null;
  button.hidden = false;
  button.addEventListener("click", async () => {
    if (recorder) return recorder.stop();
    notice("");
    button.disabled = true;
    let mic;
    try {
      mic = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      return notice("The microphone is blocked. Allow it in your browser, or type instead.");
    } finally {
      button.disabled = false;
    }
    const pieces = [];
    recorder = new MediaRecorder(mic);
    let left = SECONDS;
    const count = () => (button.textContent = `Stop and write it (${left})`);
    const clock = setInterval(() => (--left > 0 ? count() : recorder.stop()), 1000);
    count();
    recorder.addEventListener("dataavailable", (event) => pieces.push(event.data));
    recorder.addEventListener("stop", () => {
      clearInterval(clock);
      mic.getTracks().forEach((track) => track.stop());
      const sound = new Blob(pieces, { type: recorder.mimeType || "audio/webm" });
      recorder = null;
      button.textContent = words;
      busy(button, "Writing what you said…", async () => {
        const { text } = await upload("/api/hear", sound);
        box.value = `${box.value.trim()} ${text}`.trim().slice(0, box.maxLength);
        box.focus();
      });
    });
    recorder.start();
  });
}
if (window.MediaRecorder && navigator.mediaDevices) document.querySelectorAll("[data-speak]").forEach(speaking);

const copies = (button, box, sorry) =>
  $(button).addEventListener("click", async (event) => {
    try {
      await navigator.clipboard.writeText($(box).value);
      event.target.textContent = "Copied";
    } catch {
      notice(sorry);
    }
  });
copies("copy", "complaint", "Your browser blocked copying. Find the text under Track a complaint.");
copies("copy-reply", "reply", "Your browser blocked copying. Select the text and copy it yourself.");

// The letter as a PDF, with blanks for the name, address and signature.
$("pdf").addEventListener("click", (event) =>
  busy(event.target, "Making the letter…", async () => {
    const reply = await fetch("/api/letter", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: draft.title, complaint: $("complaint").value, category: draft.office.category, state: draft.state }),
    }).catch(() => {
      throw new Error("Can't reach the site. Check your internet and try again.");
    });
    if (!reply.ok) throw new Error((await reply.json().catch(() => ({}))).error || "Something went wrong. Please try again.");
    const link = Object.assign(document.createElement("a"), { href: URL.createObjectURL(await reply.blob()), download: "complaint-letter.pdf" });
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  }),
);

$("got").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.submitter, "Reading it…", async () => {
    const found = await send("/api/explain", { letter: $("letter").value, wish: $("wish").value, language: $("language").value });
    const lang = LANG[$("language").value] || "en";
    $("scam").hidden = !found.fraud;
    $("meant").hidden = found.fraud;
    if (found.fraud) {
      $("scam-text").textContent = found.meaning;
      $("scam-text").lang = lang;
      $("scam-call").textContent = `Call ${found.number}`;
      $("scam-call").href = `tel:${found.number}`;
    }
    for (const [id, text] of [["meaning", found.meaning], ["next-step", found.next_step]]) {
      $(id).textContent = text;
      $(id).lang = lang;
    }
    $("last-date").hidden = !found.last_date;
    $("last-date").textContent = `Time limit in the letter: ${found.last_date}`;
    $("answered").hidden = !found.answer;
    $("no-answer").hidden = Boolean(found.answer) || found.fraud;
    $("reply").value = found.subject ? `Subject: ${found.subject}\n\n${found.answer}` : found.answer;
    go("explained");
  });
});
$("restart").addEventListener("click", () => location.reload());
document.querySelectorAll(".example").forEach((example) =>
  example.addEventListener("click", () => {
    $("problem").value = example.textContent;
    $("problem").focus();
  }),
);
