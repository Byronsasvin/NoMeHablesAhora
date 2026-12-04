// Si cambias web_port en la config de No Me Hables Ahora, cambia también este puerto.
const ENDPOINT = "http://127.0.0.1:8765/api/meet-signal";
// Una reunión tiene código tipo /abc-defg-hij (la portada de Meet no cuenta).
const MEET_CODE = /^\/[a-z]{3}-[a-z]{4}-[a-z]{3}(\/|$)/;

async function report() {
  const tabs = await chrome.tabs.query({ url: "https://meet.google.com/*" });
  const active = tabs.some((t) => {
    try { return MEET_CODE.test(new URL(t.url).pathname); } catch { return false; }
  });
  try {
    await fetch(ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ active }),
    });
  } catch { /* No Me Hables Ahora no está abierto */ }
}

chrome.tabs.onUpdated.addListener((_id, info) => { if (info.url || info.status === "complete") report(); });
chrome.tabs.onRemoved.addListener(report);
chrome.alarms.create("heartbeat", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(report);
report();
