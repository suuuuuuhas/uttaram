const $ = (id) => document.getElementById(id);
const make = (tag, text = "", kind = "") => Object.assign(document.createElement(tag), { textContent: text, className: kind });
const RINGS = { ringing: "We rang them. No result yet.", answered: "We rang them, and they picked up.", "no answer": "We rang them. No answer.", failed: "The call didn't go through." };
const when = (at) => new Date(at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
let tray = "", open = "";

function say(text) {
  $("notice").textContent = text;
  $("notice").hidden = !text;
}

async function ask(path, body) {
  const options = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  let reply;
  try {
    reply = await fetch(`/api/office/${path}`, options);
  } catch {
    throw new Error("Can't reach the site. Check your internet and try again.");
  }
  if (reply.status === 401) location.reload(); // The sign-in ran out
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error || "That didn't work. Please try again.");
  return data;
}

// Runs one step with its button switched off, so a double tap can't save or ring twice.
async function once(button, step) {
  button.disabled = true;
  try {
    await step();
  } catch (error) {
    say(error.message);
  } finally {
    button.disabled = false;
  }
}

function drawTrays(counts) {
  const all = Object.values(counts).reduce((sum, count) => sum + count, 0);
  $("trays").replaceChildren(
    ...[["All", "", all], ...Object.entries(counts).map(([name, count]) => [name, name, count])].map(([name, status, count]) => {
      const button = make("button", "", "tray");
      button.type = "button";
      button.setAttribute("aria-pressed", status === tray);
      // The edges of the letters lying in the tray, up to six
      const edges = make("span", "", "edges");
      edges.setAttribute("aria-hidden", "true");
      edges.append(...Array.from({ length: Math.min(6, count) }, () => make("i")));
      button.append(edges, make("strong", count), make("span", name));
      button.addEventListener("click", () => { tray = status; showPile(); });
      return button;
    }),
  );
}

async function showPile() {
  const data = await ask(`letters?status=${encodeURIComponent(tray)}`);
  drawTrays(data.counts);
  $("pile-title").textContent = tray || "All complaints";
  $("empty").textContent = tray ? "This tray is empty." : "No complaints yet. They land here as soon as someone files one.";
  $("empty").hidden = data.letters.length > 0;
  $("pile").replaceChildren(
    ...data.letters.map((letter) => {
      const button = make("button", "", "envelope");
      button.type = "button";
      button.setAttribute("aria-current", letter.id === open);
      const marks = [letter.urgency === "high" && "Urgent", letter.call_back && "Wants a call"].filter(Boolean);
      button.append(make("strong", letter.title), make("span", letter.department), make("span", `${letter.status}, ${when(letter.created_at)}`));
      if (marks.length) button.append(make("span", marks.join(", "), "marks"));
      button.addEventListener("click", () => once(button, () => openLetter(letter.id)));
      const item = make("li");
      item.append(button);
      return item;
    }),
  );
}

function drawLetter(letter) {
  open = letter.id;
  $("title").textContent = letter.title;
  $("facts").textContent = `Reference ${letter.reference}. For ${letter.department}${letter.state ? `, ${letter.state}` : ""}. Came by ${letter.channel} in ${letter.language}. Phone ends in ${letter.phone_ends}.`;
  $("text").textContent = letter.complaint;
  $("updates").replaceChildren(
    ...letter.updates.map((update) => {
      const item = make("li");
      item.append(make("strong", update.status), [`${when(update.at)}.`, update.note, RINGS[update.ring]].filter(Boolean).join(" "));
      return item;
    }),
  );
  $("about-ringing").textContent = letter.about_ringing;
  $("ring").hidden = !letter.can_ring;
  $("ring-line").hidden = !letter.call_back;
  $("note").value = "";
  $("choices").replaceChildren(
    make("legend", "Move it to"),
    ...["Filed", "With the department", "Needs more details", "Resolved"].map((status) => {
      const label = make("label", "", "tick");
      const choice = Object.assign(make("input"), { type: "radio", name: "status", value: status, checked: status === letter.status });
      label.append(choice, ` ${status}`);
      return label;
    }),
  );
  $("letter").hidden = false;
  $("hint").hidden = true;
}

async function openLetter(id) {
  drawLetter(await ask(`letters/${id}`));
  say("");
  document.querySelectorAll(".envelope[aria-current=true]").forEach((button) => button.setAttribute("aria-current", false));
  await showPile();
  $("letter").focus({ preventScroll: true });
  const behavior = matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
  $("letter").scrollIntoView({ behavior, block: "nearest" });
}

$("enter")?.addEventListener("submit", (event) => {
  event.preventDefault();
  once(event.submitter, async () => {
    await ask("enter", { password: $("password").value });
    location.reload();
  });
});

$("leave")?.addEventListener("click", (event) => once(event.target, async () => {
  await ask("leave", {});
  location.reload();
}));

$("change")?.addEventListener("submit", (event) => {
  event.preventDefault();
  once(event.submitter, async () => {
    const status = document.querySelector("input[name=status]:checked").value;
    const ring = !$("ring-line").hidden && $("ring-too").checked;
    const reply = await ask(`letters/${open}`, { status, note: $("note").value, ring });
    drawLetter(reply.letter);
    say(reply.said);
    await showPile();
  });
});

$("ring")?.addEventListener("click", (event) => once(event.target, async () => {
  const reply = await ask(`letters/${open}/ring`, {});
  drawLetter(reply.letter);
  say(reply.said);
}));

if ($("pile")) showPile().catch((error) => { $("empty").textContent = error.message; $("empty").hidden = false; });
