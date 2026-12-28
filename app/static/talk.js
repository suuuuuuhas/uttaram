// Talking to the phone agent in the browser. The site gives a link for one call, never the key.
// $, word, quiet, notice and showCards come from words.js.
let agent = null;
let talk = null; // the talk going on now, so a late answer from an earlier one is ignored

// Whose turn it is, in one word and one picture.
function turn(whose) {
  if ($("turn").dataset.turn === whose && whose !== "wait") return; // or a screen reader repeats it
  $("turn").dataset.turn = whose;
  $("talk-state").textContent = word({ you: "your_turn", it: "speaking", wait: "connecting" }[whose]);
}

function line(role, text) {
  const mine = String(role).toLowerCase().includes("user");
  const last = $("talk-lines").lastElementChild;
  // What someone says arrives again as it grows, so the last line is updated, not repeated.
  // The agent also starts replies it drops when the caller goes on, so only its newest one stays.
  if (last && last.className === (mine ? "you" : "it") && (!mine || text.startsWith(last.textContent.slice(0, 12)))) {
    last.textContent = text;
  } else {
    const item = Object.assign(document.createElement("li"), { className: mine ? "you" : "it", textContent: text });
    $("talk-lines").append(item);
  }
  $("talk-lines").scrollTop = $("talk-lines").scrollHeight;
}

// Back to the first screen, with the report card if the talk saved a complaint.
async function over(trouble) {
  if (!talk) return; // hanging up ends the call twice, once from each side
  const id = agent?.getInteractionId?.();
  agent = talk = null;
  $("talking").hidden = true;
  $("welcome").hidden = $("start").hidden = false;
  $("talk").disabled = false;
  document.body.classList.remove("in-talk");
  if (trouble) return notice(trouble);
  notice(word("looking"));
  let cards = [];
  for (let tries = 0; id && tries < 2; tries++) {
    try {
      const reply = await fetch("/api/card", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ call_id: id }) });
      if (reply.ok) {
        cards = (await reply.json()).cards;
        break;
      }
    } catch {}
    await new Promise((later) => setTimeout(later, 1500));
  }
  notice(cards.length ? "" : word("not_saved"));
  if (!cards.length) return;
  $("start").hidden = true;
  showCards(cards);
}

// Sarvam's package puts our own message inside its error.
function why(error) {
  if (error.name === "NotAllowedError" || error.name === "NotFoundError") return word("mic_blocked");
  const ours = /"error":\s*"([^"]+)"/.exec(error.message)?.[1];
  return ours && language === "English" ? ours : word("no_start");
}

$("talk").addEventListener("click", async () => {
  if (talk) return;
  const mine = (talk = {});
  let talksUntil = 0;
  quiet();
  notice("");
  $("talk").disabled = true;
  $("talk-lines").replaceChildren();
  $("welcome").hidden = $("start").hidden = $("done").hidden = true;
  ["tell", "got", "explained", "ask", "review", "urgent", "address"].forEach((id) => ($(id).hidden = true));
  $("talking").hidden = $("heard").hidden = false;
  document.body.classList.add("in-talk");
  turn("wait");
  $("talking").focus({ preventScroll: true });
  try {
    const { ConversationAgent, InteractionType, Microphone } = await import("/static/voice-sdk.js");
    if (talk !== mine) return; // they pressed Finish while it was loading
    // The package says when the agent starts talking but not when it stops (tried 28 Dec 2026), so
    // this goes by its voice. Sound arrives early and waits in a queue, whose end is nextPlayTime.
    const sound = new Microphone(16000, {
      outputLevelCallback: ({ rms }) => {
        if (rms > 0.01) talksUntil = Date.now() + (sound.nextPlayTime - sound.playbackContext.currentTime) * 1000;
      },
    });
    agent = new ConversationAgent({
      apiKey: "",
      baseUrl: "/api/voice/",
      config: {
        org_id: "site",
        workspace_id: "site",
        app_id: "helpline",
        user_identifier: "website visitor",
        user_identifier_type: "custom",
        interaction_type: InteractionType.CALL,
        input_sample_rate: 16000,
        output_sample_rate: 16000,
        // Without a voice for the language, the agent greets in its usual way.
        ...(VOICES.includes(language) && { initial_bot_message: word("hello").replace("{name}", APP) }),
      },
      audioInterface: sound,
      eventCallback: async (event) => {
        if (String(event.type).endsWith("user_interrupt")) talksUntil = 0;
      },
      transcriptCallback: async (heard) => line(heard.role, heard.content),
      endCallback: async () => talk === mine && over(),
    });
    const call = agent;
    await call.start();
    if (talk !== mine) return void call.stop().catch(() => {});
    if (!(await call.waitForConnect(12)) && talk === mine) throw new Error("no answer");
    talksUntil ||= Date.now() + 4000; // it greets first
    const watch = setInterval(() => {
      if (talk !== mine) return clearInterval(watch);
      turn(Date.now() - talksUntil < 700 ? "it" : "you");
    }, 200);
  } catch (error) {
    if (talk !== mine) return; // they pressed Finish before it connected
    const call = agent;
    over(why(error));
    await call?.stop().catch(() => {});
  }
});

$("hang-up").addEventListener("click", async () => {
  const call = agent;
  over();
  await call?.stop().catch(() => {});
});
window.addEventListener("pagehide", () => agent?.stop().catch(() => {}));
