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
  (focus ? $(focus) : $(id)).focus({ preventScroll: true });
  const behavior = matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
  if ($("urgent").hidden) $(id).scrollIntoView({ behavior, block: "nearest" });
  else $("urgent").scrollIntoView({ behavior, block: "start" });
}

async function next() {
  const reply = await send("/api/assist", { problem: $("problem").value, answers });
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

$("copy").addEventListener("click", async (event) => {
  try {
    await navigator.clipboard.writeText($("complaint").value);
    event.target.textContent = "Copied";
  } catch {
    notice("Your browser blocked copying. Find the text under Track a complaint.");
  }
});
$("restart").addEventListener("click", () => location.reload());
document.querySelectorAll(".example").forEach((example) =>
  example.addEventListener("click", () => {
    $("problem").value = example.textContent;
    $("problem").focus();
  }),
);
