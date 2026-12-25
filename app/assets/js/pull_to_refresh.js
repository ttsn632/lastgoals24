// Pull-to-refresh for the live page: the web view scrolls by itself, so the page reports the
// gesture and the app draws the indicator. Messages: "pull:<0-1>" and "refresh".
(() => {
  if (window.__lg24Pull) return;
  window.__lg24Pull = true;
  const DISTANCE = 110;
  let start = null;
  let sent = 0;

  const send = (message) => Lg24App.postMessage(message);
  const report = (progress) => {
    if (progress !== sent && (progress === 0 || progress === 1 || Math.abs(progress - sent) >= 0.05)) send(`pull:${progress}`);
    else return;
    sent = progress;
  };

  /** Lists and dialogs that scroll by themselves. */
  function scrolls(el) {
    for (; el && el !== document.documentElement; el = el.parentElement) {
      if (el.scrollTop > 0 || el.tagName === "DIALOG") return true;
    }
    return false;
  }

  function cancel() {
    start = null;
    report(0);
  }

  const options = { passive: true };
  window.addEventListener("touchstart", (event) => {
    const [touch] = event.touches;
    start = event.touches.length === 1 && window.scrollY <= 0 && !scrolls(event.target) ? { x: touch.clientX, y: touch.clientY } : null;
  }, options);
  window.addEventListener("touchmove", (event) => {
    if (!start) return;
    const down = event.touches[0].clientY - start.y;
    const aside = Math.abs(event.touches[0].clientX - start.x);
    if (event.touches.length > 1 || window.scrollY > 0 || down < -10 || aside > Math.max(30, down)) cancel();
    else report(Math.min(1, Math.max(0, down / DISTANCE)));
  }, options);
  window.addEventListener("touchend", () => {
    const refresh = start && sent === 1;
    cancel();
    if (refresh) send("refresh");
  }, options);
  window.addEventListener("touchcancel", cancel, options);
})();
