// Talks to the local veilgate server. Content scripts on claude.ai cannot call
// localhost themselves (CORS, private network access); the extension's worker can.
const DEFAULT_URL = "http://127.0.0.1:8787";

async function veil(route, session, texts) {
  // An extension cannot read the user's token file: paste its content once into
  // chrome.storage.local under "token" (see docs/INTEGRATIONS.md).
  const { url = DEFAULT_URL, token = "" } = await chrome.storage.local.get(["url", "token"]);
  if (!token) throw new Error("no veilgate token set in the extension");
  const resp = await fetch(`${url}/veil/${route}`, {
    method: "POST",
    headers: { "content-type": "application/json", "x-veilgate-token": token },
    body: JSON.stringify({ session, texts }),
  });
  if (!resp.ok) throw new Error(`veilgate answered HTTP ${resp.status}`);
  return (await resp.json()).texts;
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  veil(msg.route, msg.session, msg.texts)
    .then((texts) => reply({ texts }))
    .catch((err) => reply({ error: String(err.message || err) }));
  return true; // answer asynchronously
});
