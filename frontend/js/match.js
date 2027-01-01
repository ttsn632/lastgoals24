// Keeps an open match page current while the match has not ended. The page itself is
// complete without this script. When the live stream reports a change of this match, the
// page is loaded again in the background and its content replaced.

const WATCHDOG_MS = 45_000; // the server pings every 20 s, see sync.js
const CHECK_MS = 10_000;

const main = () => document.getElementById("match-page");
const matchId = main().dataset.matchId;

let source = null;
let watchdog = null;
let lastSeen = 0;
let loading = false;
let again = false; // something changed while loading

async function refresh() {
  if (loading) {
    again = true;
    return;
  }
  loading = true;
  try {
    // The header keeps this out of the page views (see `_is_page` in backend/main.py).
    const response = await fetch(location.pathname, { headers: { "X-LG24-Refresh": "1" } });
    if (response.ok) show(new DOMParser().parseFromString(await response.text(), "text/html"));
  } catch {
    // Offline: the next message or the return to the page tries again.
  }
  loading = false;
  if (again) {
    again = false;
    refresh();
  }
}

function show(next) {
  const content = next.getElementById("match-page");
  if (!content) return;
  document.title = next.title;
  // The list of all countries stays open when the score changes.
  if (main().querySelector(".tv-more")?.open) content.querySelector(".tv-more")?.setAttribute("open", "");
  if (content.innerHTML !== main().innerHTML) main().replaceWith(document.adoptNode(content));
  if (!("follow" in content.dataset)) stop();
}

function connect() {
  source?.close();
  source = new EventSource("/api/stream");
  lastSeen = Date.now();
  const on = (type, handler) =>
    source.addEventListener(type, (event) => {
      lastSeen = Date.now();
      handler(event);
    });
  on("ping", () => {});
  on("hello", refresh); // also after every reconnect
  on("resync", refresh);
  on("changes", (event) => {
    const { matches, removed } = JSON.parse(event.data);
    if (matches.some((match) => match.id === matchId) || removed.includes(matchId)) refresh();
  });
}

function checkStream() {
  if (Date.now() - lastSeen >= WATCHDOG_MS) connect();
}

function onVisible() {
  if (!document.hidden) connect(); // the greeting loads the page again
}

function stop() {
  source.close();
  clearInterval(watchdog);
  document.removeEventListener("visibilitychange", onVisible);
}

connect();
watchdog = setInterval(checkStream, CHECK_MS);
document.addEventListener("visibilitychange", onVisible);
