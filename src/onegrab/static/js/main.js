/**
 * Main application router and state initializer.
 */

import { getState } from "./api.js";
import { renderAdd } from "./views/add.js";
import { renderBrowse } from "./views/browse.js";
import { renderExport } from "./views/export.js";
import { renderLibrary } from "./views/library.js";
import { renderSync } from "./views/sync.js";

const appEl = document.getElementById("app");
const demoBanner = document.getElementById("demo-banner");
const navLibrary = document.querySelector('[data-testid="nav-library"]');
const navAdd = document.querySelector('[data-testid="nav-add"]');

async function init() {
  try {
    const state = await getState();
    if (state.demo && demoBanner) {
      demoBanner.style.display = "block";
    }
  } catch {
    // If state fetch fails initially, ignore
  }

  window.addEventListener("hashchange", handleRoute);
  handleRoute();
}

function updateNav(activeRoute) {
  if (navLibrary) {
    if (activeRoute === "library") {
      navLibrary.classList.add("active");
    } else {
      navLibrary.classList.remove("active");
    }
  }

  if (navAdd) {
    if (activeRoute === "add") {
      navAdd.classList.add("active");
    } else {
      navAdd.classList.remove("active");
    }
  }
}

function parseHash(hash) {
  const raw = hash.replace(/^#\/?/, "");
  const [routePart, queryPart] = raw.split("?");
  const queryParams = {};

  if (queryPart) {
    for (const pair of queryPart.split("&")) {
      const [k, v] = pair.split("=");
      if (k) {
        queryParams[decodeURIComponent(k)] = decodeURIComponent(v || "");
      }
    }
  }

  const segments = (routePart || "").split("/").filter(Boolean);
  return { segments, queryParams };
}

function handleRoute() {
  const { segments, queryParams } = parseHash(window.location.hash);

  if (segments.length === 0) {
    updateNav("library");
    renderLibrary(appEl);
  } else if (segments[0] === "add") {
    updateNav("add");
    renderAdd(appEl);
  } else if (segments[0] === "sync" && segments[1]) {
    updateNav("");
    renderSync(appEl, segments[1]);
  } else if (segments[0] === "nb" && segments[1] && segments[2] === "export") {
    updateNav("");
    renderExport(appEl, segments[1]);
  } else if (segments[0] === "nb" && segments[1]) {
    updateNav("");
    renderBrowse(appEl, segments[1], queryParams);
  } else {
    // Fallback to library
    window.location.hash = "#/";
  }
}

init();
