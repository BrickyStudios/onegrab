/**
 * DOM construction, snippet parsing, and styling helpers for onegrab.
 */

export function h(tag, attrs = null, ...children) {
  const el = document.createElement(tag);

  if (attrs) {
    for (const [key, val] of Object.entries(attrs)) {
      if (val === null || val === undefined) {
        continue;
      }
      if (key === "class" || key === "className") {
        el.className = val;
      } else if (key.startsWith("on") && typeof val === "function") {
        el.addEventListener(key.slice(2).toLowerCase(), val);
      } else if (key === "style" && typeof val === "object") {
        Object.assign(el.style, val);
      } else if (typeof val === "boolean") {
        if (val) {
          el.setAttribute(key, "");
        }
      } else {
        el.setAttribute(key, String(val));
      }
    }
  }

  function appendChild(child) {
    if (child === null || child === undefined || child === false) {
      return;
    }
    if (Array.isArray(child)) {
      for (const c of child) {
        appendChild(c);
      }
    } else if (child instanceof Node) {
      el.appendChild(child);
    } else {
      el.appendChild(document.createTextNode(String(child)));
    }
  }

  for (const child of children) {
    appendChild(child);
  }

  return el;
}

export function clearElement(el) {
  while (el.firstChild) {
    el.removeChild(el.firstChild);
  }
}

export function hashString(str) {
  let h = 0;
  for (let i = 0; i < str.length; i++) {
    h = (Math.imul(31, h) + str.charCodeAt(i)) | 0;
  }
  return Math.abs(h);
}

export function hueForName(name) {
  return hashString(name || "") % 360;
}

export function formatBytes(bytes) {
  if (bytes === 0 || !bytes) {
    return "0 B";
  }
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  const val = bytes / Math.pow(1024, i);
  const formatted = i === 0 ? val.toFixed(0) : val.toFixed(val >= 10 ? 0 : 1);
  return `${formatted} ${units[i]}`;
}

export function formatRelativeTime(isoString) {
  if (!isoString) {
    return "never";
  }
  try {
    const d = new Date(isoString);
    const now = new Date();
    const diffSec = Math.floor((now.getTime() - d.getTime()) / 1000);

    if (diffSec < 60) {
      return "just now";
    }
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) {
      return `${diffMin} min ago`;
    }
    const diffHours = Math.floor(diffMin / 60);
    if (diffHours < 24) {
      return `${diffHours} hour${diffHours === 1 ? "" : "s"} ago`;
    }
    const diffDays = Math.floor(diffHours / 24);
    if (diffDays === 1) {
      return "yesterday";
    }
    if (diffDays < 30) {
      return `${diffDays} days ago`;
    }
    return d.toLocaleDateString();
  } catch {
    return "recently";
  }
}

function unescapeHtml(str) {
  return str
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#x27;/g, "'")
    .replace(/&#39;/g, "'");
}

export function renderSnippet(snippet) {
  const container = document.createElement("span");
  if (!snippet) {
    return container;
  }

  const parts = snippet.split(/(<\/?[mM][aA][rR][kK]>)/);
  let isMark = false;

  for (const part of parts) {
    const lower = part.toLowerCase();
    if (lower === "<mark>") {
      isMark = true;
    } else if (lower === "</mark>") {
      isMark = false;
    } else if (part) {
      const text = unescapeHtml(part);
      if (isMark) {
        const mark = document.createElement("mark");
        mark.textContent = text;
        container.appendChild(mark);
      } else {
        container.appendChild(document.createTextNode(text));
      }
    }
  }

  return container;
}
