/**
 * Browse notebook view (#/nb/<slug>).
 */

import { getManifest, searchNotes } from "../api.js";
import { clearElement, h, hueForName, renderSnippet } from "../dom.js";

export async function renderBrowse(container, slug, queryParams = {}) {
  clearElement(container);

  const loadingEl = h("div", { class: "loading-text" }, "Loading…");
  container.appendChild(loadingEl);

  let manifest;
  try {
    manifest = await getManifest(slug);
  } catch (err) {
    clearElement(container);
    const errBox = h("div", { class: "error-container" },
      h("div", { class: "error-text" }, err.message || "Failed to load notebook"),
      h("button", {
        type: "button",
        class: "btn btn-secondary",
        style: { marginTop: "12px" },
        onclick: () => renderBrowse(container, slug, queryParams),
      }, "Try again"),
    );
    container.appendChild(errBox);
    return;
  }

  const nbName = manifest.name || slug;
  document.title = `${nbName} — onegrab`;
  clearElement(container);

  const sections = manifest.sections || [];
  const allPages = [];
  for (const s of sections) {
    if (s.pages) {
      for (const p of s.pages) {
        allPages.push({ ...p, sectionName: s.name, sectionRel: s.rel });
      }
    }
  }

  // Header and Search bar
  const heading = h("h1", null, nbName);

  const searchInput = h("input", {
    type: "search",
    "data-testid": "search-input",
    class: "search-input",
    placeholder: "Search this notebook",
    autocomplete: "off",
  });

  const searchWrap = h("div", { class: "search-input-wrap" }, searchInput);
  const exportBtn = h("a", {
    href: `#/nb/${encodeURIComponent(slug)}/export`,
    "data-testid": "export-btn",
    class: "btn btn-secondary",
  }, "Export…");
  const topActions = h("div", { class: "browse-top-actions" },
    searchWrap,
    exportBtn,
  );
  const topBar = h("div", { class: "browse-top-bar" },
    heading,
    topActions,
  );

  // Section tabs strip
  const tabsStrip = h("nav", { class: "section-tabs-strip" });

  const pageListEl = h("div", { class: "page-list" });
  const searchHitsEl = h("div", { class: "search-hits-list", style: { display: "none" } });

  const pageListContainer = h("div", { class: "page-list-container" },
    pageListEl,
    searchHitsEl,
  );

  const pageSelect = h("select", { class: "page-select" });
  const pageSelectWrap = h("div", { class: "page-select-wrap" }, pageSelect);

  // Sheet column
  const pageTitleEl = h("div", { class: "page-title" });
  const mdLinkEl = h("a", { class: "page-link", target: "_blank" }, "Markdown");
  const tabLinkEl = h("a", { class: "page-link", target: "_blank" }, "Open in new tab");

  const pageHeader = h("div", { class: "page-header" },
    pageTitleEl,
    h("div", { class: "page-links" },
      mdLinkEl,
      tabLinkEl,
    ),
  );

  const pageFrame = h("iframe", {
    "data-testid": "page-frame",
    class: "page-frame",
    sandbox: "allow-same-origin",
  });

  const sheetWrapper = h("div", { class: "sheet-wrapper" }, pageFrame);

  const sheetCol = h("div", { class: "sheet-col" },
    pageHeader,
    sheetWrapper,
  );

  const browseLayout = h("div", { class: "browse-layout" },
    pageListContainer,
    sheetCol,
  );

  const browseWrap = h("div", { class: "browse-container" },
    h("div", { class: "browse-header" },
      topBar,
      tabsStrip,
    ),
    pageSelectWrap,
    browseLayout,
  );

  if (allPages.length === 0) {
    const emptyState = h("div", {
      class: "tree-empty",
      "data-testid": "tree-empty",
    }, "This notebook has no readable pages yet. Run Sync now from the library.");
    clearElement(sheetCol);
    sheetCol.appendChild(emptyState);
  }

  container.appendChild(browseWrap);

  // Section Tabs State
  let activeSection = null;
  let activePage = null;
  const sectionTabs = new Map(); // section.rel -> tab button

  let lastGroup = null;
  for (const sec of sections) {
    const hue = hueForName(sec.name);

    const tabBtn = h("button", {
      type: "button",
      "data-testid": "section-tab",
      "data-rel": sec.rel,
      class: "section-tab",
      style: {
        "--tab": `oklch(0.74 0.13 ${hue})`,
      },
      onclick: () => selectSection(sec),
    });

    if (sec.group && sec.group !== lastGroup) {
      tabBtn.appendChild(h("span", { class: "section-group-prefix" }, `${sec.group} /`));
      lastGroup = sec.group;
    }

    tabBtn.appendChild(document.createTextNode(sec.name));

    if (!sec.converted && sec.error) {
      tabBtn.appendChild(h("span", {
        class: "badge-error",
        title: sec.error,
      }, "!"));
    }

    tabsStrip.appendChild(tabBtn);
    sectionTabs.set(sec.rel, tabBtn);
  }

  function selectSection(sec, preferredMd = null) {
    activeSection = sec;

    for (const [rel, btn] of sectionTabs.entries()) {
      if (rel === sec.rel) {
        btn.classList.add("active");
      } else {
        btn.classList.remove("active");
      }
    }

    renderPagesForSection(sec, preferredMd);
  }

  function renderPagesForSection(sec, preferredMd = null) {
    clearElement(pageListEl);
    clearElement(pageSelect);

    const pages = sec.pages || [];
    if (pages.length === 0) {
      pageListEl.appendChild(h("div", { class: "text-13", style: { color: "var(--muted)", padding: "12px" } }, "No pages in this section"));
      return;
    }

    let targetPage = pages[0];
    if (preferredMd) {
      const match = pages.find((p) => p.md === preferredMd);
      if (match) {
        targetPage = match;
      }
    }

    for (const p of pages) {
      const pageBtn = h("button", {
        type: "button",
        "data-testid": "page-item",
        "data-md": p.md,
        class: `page-item ${p === targetPage ? "active" : ""}`,
        onclick: () => selectPage(p),
      },
        h("span", { class: "page-title-text" }, p.title || "Untitled"),
      );

      pageListEl.appendChild(pageBtn);

      const option = h("option", {
        value: p.md,
        selected: p === targetPage,
      }, p.title || "Untitled");

      pageSelect.appendChild(option);
    }

    pageSelect.onchange = (e) => {
      const selMd = e.target.value;
      const found = pages.find((p) => p.md === selMd);
      if (found) {
        selectPage(found);
      }
    };

    selectPage(targetPage);
  }

  function selectPage(p) {
    activePage = p;

    // Update active class on page items
    for (const item of pageListEl.children) {
      if (item.getAttribute("data-md") === p.md) {
        item.classList.add("active");
      } else {
        item.classList.remove("active");
      }
    }

    pageSelect.value = p.md;

    // Update Header
    pageTitleEl.textContent = p.title || "Untitled";

    const htmlPath = p.html.startsWith(slug + "/") ? p.html : `${slug}/${p.html}`;
    const mdPath = p.md.startsWith(slug + "/") ? p.md : `${slug}/${p.md}`;

    pageFrame.src = `/files/${htmlPath}`;
    mdLinkEl.href = `/files/${mdPath}`;
    tabLinkEl.href = `/files/${htmlPath}`;

    // Update hash query param without triggering full reload
    const newHash = `#/nb/${slug}?page=${encodeURIComponent(p.md)}`;
    if (window.location.hash !== newHash) {
      history.replaceState(null, "", newHash);
    }
  }

  // Keyboard shortcut: '/' focuses search input
  const keyHandler = (e) => {
    if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) {
      e.preventDefault();
      searchInput.focus();
    }
  };
  window.addEventListener("keydown", keyHandler);

  // Search logic (debounced 200 ms)
  let searchTimer = null;
  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(performSearch, 200);
  });

  searchInput.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      searchInput.value = "";
      clearSearch();
    }
  });

  function clearSearch() {
    searchHitsEl.style.display = "none";
    pageListEl.style.display = "flex";
    clearElement(searchHitsEl);
  }

  async function performSearch() {
    const q = searchInput.value.trim();
    if (!q) {
      clearSearch();
      return;
    }

    pageListEl.style.display = "none";
    searchHitsEl.style.display = "flex";
    clearElement(searchHitsEl);
    searchHitsEl.appendChild(h("div", { class: "text-13", style: { padding: "12px", color: "var(--muted)" } }, "Searching…"));

    try {
      const data = await searchNotes(q, slug);
      const hits = data.hits || [];
      clearElement(searchHitsEl);

      if (hits.length === 0) {
        searchHitsEl.appendChild(h("div", { class: "text-13", style: { padding: "12px", color: "var(--muted)" } }, "No matching pages found"));
        return;
      }

      for (const hit of hits) {
        const hitEl = h("div", {
          class: "search-hit",
          "data-testid": "search-hit",
          onclick: () => {
            // Find section and page
            pageFrame.src = `/files/${hit.html_path}`;
            pageTitleEl.textContent = hit.title || "Untitled";
            mdLinkEl.href = `/files/${hit.md_path}`;
            tabLinkEl.href = `/files/${hit.html_path}`;

            // Switch to section if found
            const matchingSec = sections.find((s) => s.name === hit.section);
            if (matchingSec) {
              const relHtml = hit.html_path.replace(`${slug}/`, "");
              const p = matchingSec.pages.find((p) => p.html === relHtml);
              if (p) {
                activeSection = matchingSec;
                for (const [rel, btn] of sectionTabs.entries()) {
                  if (rel === matchingSec.rel) {
                    btn.classList.add("active");
                  } else {
                    btn.classList.remove("active");
                  }
                }
              }
            }
          },
        },
          h("div", { class: "hit-title" }, hit.title),
          h("div", { class: "hit-section mono" }, hit.section),
          h("div", { class: "hit-snippet" }, renderSnippet(hit.snippet)),
        );

        searchHitsEl.appendChild(hitEl);
      }
    } catch (err) {
      clearElement(searchHitsEl);
      searchHitsEl.appendChild(h("div", { class: "error-text" }, err.message || "Search failed"));
    }
  }

  // Initial Section and Page Selection
  const initialPageMd = queryParams.page || null;
  let initSec = sections[0];
  if (initialPageMd) {
    for (const s of sections) {
      if (s.pages && s.pages.some((p) => p.md === initialPageMd)) {
        initSec = s;
        break;
      }
    }
  }

  if (initSec) {
    selectSection(initSec, initialPageMd);
  }
}
