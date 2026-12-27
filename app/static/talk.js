// Talking to the phone agent in the browser. The site gives a link for one call, never the key.
const $ = (id) => document.getElementById(id);
let agent = null;

function say(text) {
  $("talk-state").textContent = text;
}

function line(role, text) {
  const mine = String(role).toLowerCase().includes("user");
  const last = $("talk-lines").lastElementChild;
  // What someone says arrives again as it grows, so the last line is updated, not repeated.
  if (last && last.className === (mine ? "you" : "it") && text.startsWith(last.textContent.slice(0, 12))) {
    last.textContent = text;
  } else {
    const item = Object.assign(document.createElement("li"), { className: mine ? "you" : "it", textContent: text });
    $("talk-lines").append(item);
  }
  $("talk-lines").scrollTop = $("talk-lines").scrollHeight;
}

function over(text) {
  agent = null;
  $("talk").disabled = false;
  $("hang-up").hidden = true;
  say(text);
}

// Sarvam's package puts our own message inside its error.
function why(error) {
  if (error.name === "NotAllowedError") return "The microphone is blocked. Allow it in your browser, or ring the number.";
  if (error.name === "NotFoundError") return "No microphone was found. You can ring the number instead.";
  return /"error":\s*"([^"]+)"/.exec(error.message)?.[1] || "The call didn't start. Please try again, or ring the number.";
}

$("talk").addEventListener("click", async () => {
  if (agent) return;
  $("talk").disabled = true;
  $("talking").hidden = $("hang-up").hidden = false;
  $("talk-lines").replaceChildren();
  say("Connecting…");
  $("talking").focus({ preventScroll: true });
  $("talking").scrollIntoView({ block: "nearest" });
  try {
    const { ConversationAgent, InteractionType, Microphone } = await import("/static/voice-sdk.js");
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
      },
      audioInterface: new Microphone(16000),
      transcriptCallback: async (heard) => line(heard.role, heard.content),
      endCallback: async () => over("The call has ended."),
    });
    await agent.start();
    if (agent && (await agent.waitForConnect(12))) say("Go ahead, it's listening.");
    else if (agent) throw new Error("no answer");
  } catch (error) {
    await agent?.stop().catch(() => {});
    over(why(error));
  }
});

$("hang-up").addEventListener("click", async () => {
  await agent?.stop().catch(() => {});
  over("The call has ended.");
});
window.addEventListener("pagehide", () => agent?.stop().catch(() => {}));
