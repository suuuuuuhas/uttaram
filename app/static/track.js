const $ = (id) => document.getElementById(id);

$("find").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  $("notice").hidden = $("found").hidden = true;
  try {
    const reply = await fetch("/api/track", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reference: $("reference").value, phone: $("phone").value }),
    });
    const data = await reply.json();
    if (!reply.ok) throw new Error(data.error);
    $("title").textContent = data.title;
    $("office").textContent = `For ${data.office.department}. Saved in this demo only.`;
    $("text").textContent = data.complaint;
    $("updates").replaceChildren(
      ...data.updates.map((update) => {
        const item = document.createElement("li");
        const status = Object.assign(document.createElement("strong"), { textContent: update.status });
        const when = new Date(update.at).toLocaleString("en-IN", { dateStyle: "long", timeStyle: "short" });
        item.append(status, update.note ? `${when}. ${update.note}` : when);
        return item;
      }),
    );
    $("found").hidden = false;
    $("found").focus();
  } catch (error) {
    $("notice").textContent = error instanceof TypeError ? "Can't reach the site. Check your internet and try again." : error.message;
    $("notice").hidden = false;
  } finally {
    button.disabled = false;
  }
});
