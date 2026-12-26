// Reads the visible text of the current page for "Diesen Schein importieren".
//
// Only text nodes: never cookies, storage, attributes or the content of form fields. A page
// with a visible password field is not read at all. The result is evaluated by the app; the
// page itself gets no access to it and no message about it.
(() => {
  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "INPUT", "TEXTAREA", "SELECT", "OPTION", "DATALIST", "SVG", "CANVAS", "VIDEO", "AUDIO", "NAV", "FOOTER", "IFRAME"]);
  const MAX = 60000;
  let length = 0;

  const visible = (el) => {
    const style = el.ownerDocument.defaultView.getComputedStyle(el);
    return style.display !== "none" && style.visibility !== "hidden";
  };

  /** Open shadow roots and frames of the same site belong to the page. */
  function childrenOf(el) {
    if (el.shadowRoot) return el.shadowRoot.childNodes;
    if (el.tagName === "SLOT" && el.assignedNodes().length > 0) return el.assignedNodes();
    return el.childNodes;
  }

  function frameBody(el) {
    try {
      return el.contentDocument?.body ?? null;
    } catch {
      return null; // another site
    }
  }

  function hasPassword(root) {
    for (const el of root.querySelectorAll("*")) {
      if (el.tagName === "INPUT" && el.type === "password" && el.getClientRects().length > 0) return true;
      if (el.shadowRoot && hasPassword(el.shadowRoot)) return true;
      const frame = el.tagName === "IFRAME" && el.getClientRects().length > 0 && frameBody(el);
      if (frame && hasPassword(frame)) return true;
    }
    return false;
  }

  /** The bar at the top with name and balance; the header of a slip stays. */
  const isPageHeader = (el) => el.tagName === "HEADER" && !el.closest("main, article, section, li, dialog, [role=dialog], [role=main]");

  function read(node, out) {
    if (length > MAX) return;
    if (node.nodeType === Node.TEXT_NODE) {
      const text = node.data.replace(/\s+/g, " ");
      if (text.trim()) {
        out.push(text);
        length += text.length;
      }
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    if (node.tagName === "IFRAME") {
      const body = node.getClientRects().length > 0 && frameBody(node);
      if (body) {
        out.push("\n");
        read(body, out);
        out.push("\n");
      }
      return;
    }
    if (SKIP.has(node.tagName.toUpperCase()) || node.isContentEditable || isPageHeader(node)) return;
    if (/^(navigation|banner|contentinfo)$/.test(node.getAttribute("role") ?? "") || !visible(node)) return;
    const inline = node.ownerDocument.defaultView.getComputedStyle(node).display.startsWith("inline");
    if (!inline || node.tagName === "BR") out.push("\n");
    for (const child of childrenOf(node)) read(child, out);
    out.push(inline ? " " : "\n");
  }

  if (!document.body) return JSON.stringify({ login: false, text: "" });
  if (hasPassword(document)) return JSON.stringify({ login: true, text: "" });
  const out = [];
  read(document.body, out);
  const text = out.join("").replace(/[ \t]+/g, " ").replace(/ ?\n[ \n]*/g, "\n").trim();
  return JSON.stringify({ login: false, text });
})();
