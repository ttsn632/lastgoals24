// Loaded synchronously in <head> so the saved theme applies before first paint.
// Light is the default; "dark" is the only other value.
try {
  if (localStorage.getItem("lg24.theme") === "dark") {
    document.documentElement.dataset.theme = "dark";
  }
} catch {
  // localStorage can be blocked (private mode); light theme it is.
}
