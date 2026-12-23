// veilgate for claude.ai, prototype.
//
// Before a message is sent, its text is replaced in the composer by the masked version
// from the local veilgate server. Answers are restored on screen only: claude.ai keeps
// the tokens. Fails closed: if the server does not answer, the message is not sent.
//
// claude.ai's page structure is not a public API; the selectors below will need updating
// when it changes.

const TOKEN = /<(PERSON|EMAIL|PHONE|IBAN|CARD|IP|NIR|SIRET|ADDRESS|LOCATION|ORG|PRIVATE)_\d{1,4}>/i;
const COMPOSER = 'div[contenteditable="true"]';
const SEND = 'button[aria-label*="Send" i], button[aria-label*="Envoyer" i]';
let passing = false; // set while we re-send the masked message ourselves

function session() {
  const chat = location.pathname.match(/\/chat\/([\w-]+)/);
  return `claude-ai-${chat ? chat[1] : "new-conversation"}`;
}

function ask(route, texts) {
  return new Promise((resolve, reject) =>
    chrome.runtime.sendMessage({ route, session: session(), texts }, (answer) =>
      !answer || answer.error ? reject(new Error(answer?.error || "no answer")) : resolve(answer.texts),
    ),
  );
}

function banner(text) {
  let el = document.getElementById("veilgate-banner");
  if (!el) {
    el = document.createElement("div");
    el.id = "veilgate-banner";
    el.style.cssText =
      "position:fixed;bottom:12px;right:12px;z-index:99999;padding:8px 12px;border-radius:8px;" +
      "font:13px system-ui;background:#1b1d22;color:#f7f5ef;box-shadow:0 2px 8px #0004";
    document.body.appendChild(el);
  }
  el.textContent = text;
  clearTimeout(el._t);
  el._t = setTimeout(() => el.remove(), 4000);
}

async function maskThenSend(composer, resend) {
  const text = composer.innerText;
  if (!text.trim()) return resend();
  let masked;
  try {
    [masked] = await ask("mask", [text]);
  } catch (err) {
    banner(`veilgate: not sent, the local server did not answer (${err.message}).`);
    return;
  }
  composer.focus();
  document.execCommand("selectAll");
  document.execCommand("insertText", false, masked);
  if (masked !== text) banner("veilgate: personal data masked before sending.");
  setTimeout(resend, 50); // let the editor take the new text in
}

document.addEventListener(
  "keydown",
  (ev) => {
    const composer = ev.target.closest?.(COMPOSER);
    if (!composer || passing || ev.key !== "Enter" || ev.shiftKey || ev.isComposing) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    maskThenSend(composer, () => {
      passing = true;
      composer.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true }));
      passing = false;
    });
  },
  true,
);

document.addEventListener(
  "click",
  (ev) => {
    const button = ev.target.closest?.(SEND);
    const composer = document.querySelector(COMPOSER);
    if (!button || !composer || passing) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    maskThenSend(composer, () => {
      passing = true;
      button.click();
      passing = false;
    });
  },
  true,
);

// Restore tokens on screen, outside the composer.
const pending = new Set();
let scheduled = false;

function collect(root) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (TOKEN.test(node.nodeValue) && !node.parentElement?.closest(COMPOSER)) pending.add(node);
  }
}

async function restorePending() {
  scheduled = false;
  const nodes = [...pending].filter((n) => n.isConnected);
  pending.clear();
  if (!nodes.length) return;
  try {
    const restored = await ask("unmask", nodes.map((n) => n.nodeValue));
    nodes.forEach((n, i) => {
      if (n.nodeValue !== restored[i]) n.nodeValue = restored[i];
    });
  } catch {
    /* tokens stay visible: nothing leaks, the screen is just less readable */
  }
}

new MutationObserver((records) => {
  for (const r of records) {
    if (r.type === "characterData") collect(r.target.parentNode || document.body);
    r.addedNodes.forEach((n) => (n.nodeType === 3 ? collect(n.parentNode) : n.nodeType === 1 && collect(n)));
  }
  if (pending.size && !scheduled) {
    scheduled = true;
    setTimeout(restorePending, 150); // batch while an answer streams in
  }
}).observe(document.body, { childList: true, subtree: true, characterData: true });
collect(document.body);
