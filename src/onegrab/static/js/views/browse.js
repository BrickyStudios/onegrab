/**
 * Browse notebook view (#/nb/<slug>) laid out like a OneNote navigation pane.
 */

import { getLibrary, getManifest, searchNotes } from "../api.js";
import { clearElement, h, hueForName, renderSnippet } from "../dom.js";
import {
  booksIcon,
  checkIcon,
  chevronDownIcon,
  chevronRightIcon,
  exportIcon,
  pagesNavIcon,
  searchIcon,
} from "./browse/icons.js";
import {
  ancestorPaths,
  buildSectionTree,
  collectGroupPaths,
  firstSectionInTree,
  loadCollapsedState,
  saveCollapsedState,
} from "./browse/tree.js";

let activeCleanup = null;

function formatPageDate(isoStr) {
  if (!isoStr || typeof isoStr !== "string") {
    return "";
  }
  const parts = isoStr.split("-");
  if (parts.length !== 3) {
    return isoStr;
  }
  const [y, m, d] = parts.map(Number);
  if (!y || !m || !d) {
    return isoStr;
  }
  return new Date(y, m - 1, d).toLocaleDateString(undefined, {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

function formatPageDates(page) {
  const c = formatPageDate(page?.created);
  const u = formatPageDate(page?.updated);
  if (c && u) {
    return `Created ${c} · edited ${u}`;
  }
  if (c) {
    return `Created ${c}`;
  }
  if (u) {
    return `Edited ${u}`;
  }
  return "";
}

function isNarrowViewport() {
  return window.innerWidth < 760;
}

export async function renderBrowse(container, slug, queryParams = {}) {
  if (activeCleanup) {
    activeCleanup();
    activeCleanup = null;
  }

  clearElement(container);
  container.appendChild(h("div", { class: "loading-text" }, "Loading…"));

  const libraryPromise = getLibrary().catch(() => null);

  let manifest;
  try {
    manifest = await getManifest(slug);
  } catch (err) {
    clearElement(container);
    container.appendChild(
      h("div", { class: "error-container" },
        h("div", { class: "error-text" }, err.message || "Failed to load notebook"),
        h("button", {
          type: "button",
          class: "btn btn-secondary",
          style: { marginTop: "12px" },
          onclick: () => renderBrowse(container, slug, queryParams),
        }, "Try again"),
      ),
    );
    return;
  }

  const ac = new AbortController();
  const { signal } = ac;
  activeCleanup = () => ac.abort();

  const nbName = manifest.name || slug;
  document.title = `${nbName} — onegrab`;
  clearElement(container);

  const sections = manifest.sections || [];
  const treeRoot = buildSectionTree(sections);
  const allGroupPaths = collectGroupPaths(treeRoot);

  // Determine initial section & page
  const initialPageMd = queryParams.page || null;
  let initSec = null;
  if (initialPageMd) {
    initSec = sections.find((s) => (s.pages || []).some((p) => p.md === initialPageMd)) || null;
  }
  if (!initSec) {
    initSec = firstSectionInTree(treeRoot) || sections[0] || null;
  }

  const collapsedSet = loadCollapsedState(slug, allGroupPaths, initSec);

  // --- Rail ---
  const railLibraryLink = h("a", {
    href: "#/",
    "data-testid": "rail-library",
    class: "rail-btn",
    title: "Library",
    "aria-label": "Library",
  }, booksIcon());

  const railNavBtn = h("button", {
    type: "button",
    "data-testid": "rail-nav",
    class: "rail-btn rail-nav-btn",
    title: "Pages",
    "aria-label": "Pages",
    "aria-expanded": "false",
  }, pagesNavIcon());

  const railSearchBtn = h("button", {
    type: "button",
    "data-testid": "rail-search",
    class: "rail-btn",
    title: "Search",
    "aria-label": "Search",
    "aria-pressed": "false",
  }, searchIcon());

  const railExportLink = h("a", {
    href: `#/nb/${encodeURIComponent(slug)}/export`,
    "data-testid": "export-btn",
    class: "rail-btn",
    title: "Export",
    "aria-label": "Export",
  }, exportIcon());

  const railEl = h("nav", {
    class: "browse-rail",
    "data-testid": "rail",
    "aria-label": "Notebook navigation",
  },
    railLibraryLink,
    railNavBtn,
    railSearchBtn,
    railExportLink,
  );

  // --- Notebook switcher ---
  const nbGlyph = h("span", {
    class: "nb-glyph",
    "aria-hidden": "true",
    style: `--nb-hue: ${hueForName(nbName)}`,
  });

  const nbSwitchBtn = h("button", {
    type: "button",
    class: "nb-switch-btn",
    "data-testid": "nb-switch",
    "aria-haspopup": "listbox",
    "aria-expanded": "false",
    title: nbName,
  },
    nbGlyph,
    h("span", { class: "nb-switch-name" }, nbName),
    chevronDownIcon(),
  );

  const nbSwitchMenu = h("div", {
    class: "nb-switch-menu",
    role: "listbox",
    "aria-label": "Switch notebook",
    hidden: true,
  });

  const sectionsHeader = h("div", { class: "browse-sections-header" },
    nbSwitchBtn,
    nbSwitchMenu,
  );

  const sectionTreeEl = h("div", {
    class: "section-tree",
    "data-testid": "section-tree",
    role: "tree",
    "aria-label": "Sections",
  });

  const sectionsCol = h("aside", { class: "browse-sections", "aria-label": "Sections" },
    sectionsHeader,
    h("div", { class: "browse-sections-scroll" }, sectionTreeEl),
  );

  // --- Page column ---
  const pagesHeaderTitle = h("div", { class: "browse-pages-sec-name" });
  const pagesHeader = h("div", { class: "browse-pages-header" }, pagesHeaderTitle);
  const pageListEl = h("div", {
    class: "page-list",
    role: "listbox",
    "aria-label": "Pages",
  });

  const pagesCol = h("aside", { class: "browse-pages", "aria-label": "Pages" },
    pagesHeader,
    h("div", { class: "browse-pages-scroll" }, pageListEl),
  );

  // --- Search column (replaces sections + pages when open) ---
  const searchInput = h("input", {
    type: "search",
    "data-testid": "search-input",
    class: "search-input",
    placeholder: "Search this notebook",
    autocomplete: "off",
    "aria-label": "Search this notebook",
  });

  const searchHitsEl = h("div", { class: "search-hits-list" });
  const searchCol = h("aside", {
    class: "browse-search",
    "aria-label": "Search notebook",
    hidden: true,
  },
    h("div", { class: "browse-search-header" }, searchInput),
    h("div", { class: "browse-search-scroll" }, searchHitsEl),
  );

  const drawerBackdrop = h("div", { class: "browse-drawer-backdrop", hidden: true });
  const navShell = h("div", { class: "browse-nav-shell" },
    sectionsCol,
    pagesCol,
    searchCol,
  );

  // --- Content column ---
  const pageTitleEl = h("div", { class: "browse-page-title" });
  const pageDatesEl = h("span", { class: "page-dates" });
  const mdLinkEl = h("a", { class: "page-link", target: "_blank" }, "Markdown");
  const tabLinkEl = h("a", { class: "page-link", target: "_blank" }, "Open in new tab");
  const pageLinksEl = h("div", { class: "browse-toolbar-right" },
    pageDatesEl,
    mdLinkEl,
    tabLinkEl,
  );

  const contentToolbar = h("div", { class: "browse-toolbar" },
    pageTitleEl,
    pageLinksEl,
  );

  const pageFrame = h("iframe", {
    "data-testid": "page-frame",
    class: "page-frame",
    sandbox: "allow-same-origin",
    title: "Page content",
  });

  const sectionErrorEl = h("div", { class: "browse-section-error", hidden: true });
  const emptyNotebookEl = h("div", {
    class: "tree-empty browse-empty",
    "data-testid": "tree-empty",
    hidden: true,
  }, "This notebook has no readable pages yet. Run Sync now from the library.");

  const contentCol = h("section", { class: "browse-content", "aria-label": "Page content" },
    contentToolbar,
    h("div", { class: "browse-content-body" },
      pageFrame,
      sectionErrorEl,
      emptyNotebookEl,
    ),
  );

  const browsePane = h("div", { class: "browse-pane" },
    railEl,
    drawerBackdrop,
    navShell,
    contentCol,
  );

  container.appendChild(browsePane);

  // --- State & DOM maps ---
  let activeSection = null;
  let searchOpen = false;
  let drawerOpen = false;
  let menuOpen = false;
  let notebooksCache = null;

  const groupRefs = new Map(); // path -> { btn, childrenEl }
  const sectionBtnMap = new Map(); // rel -> btn
  let focusedTreeEl = null;
  let focusedPageEl = null;

  // --- Drawer helpers (narrow screens < 760 px) ---
  function setDrawerOpen(open) {
    drawerOpen = open;
    browsePane.classList.toggle("is-drawer-open", open);
    drawerBackdrop.hidden = !open;
    railNavBtn.setAttribute("aria-expanded", open ? "true" : "false");
  }

  function closeDrawer() {
    if (drawerOpen) {
      setDrawerOpen(false);
    }
  }

  drawerBackdrop.addEventListener("click", () => {
    closeDrawer();
    if (searchOpen) {
      setSearchOpen(false);
    }
  });

  railNavBtn.addEventListener("click", () => {
    if (searchOpen) {
      setSearchOpen(false, { keepDrawer: true });
      setDrawerOpen(true);
      return;
    }
    setDrawerOpen(!drawerOpen);
  });

  // --- Notebook switcher dropdown ---
  function renderNbMenu(notebooks) {
    clearElement(nbSwitchMenu);
    if (!notebooks || notebooks.length === 0) {
      nbSwitchMenu.appendChild(
        h("div", { class: "nb-switch-empty" }, "No notebooks found"),
      );
      return;
    }
    for (const nb of notebooks) {
      const isCurrent = nb.slug === slug;
      const item = h("a", {
        href: `#/nb/${encodeURIComponent(nb.slug)}`,
        class: `nb-switch-item${isCurrent ? " is-current" : ""}`,
        "data-testid": "nb-switch-item",
        role: "option",
        "aria-selected": isCurrent ? "true" : "false",
        onclick: (e) => {
          closeMenu();
          if (isCurrent) {
            e.preventDefault();
          }
        },
      },
        h("span", {
          class: "nb-glyph",
          "aria-hidden": "true",
          style: `--nb-hue: ${hueForName(nb.name || nb.slug)}`,
        }),
        h("span", { class: "nb-switch-item-name" }, nb.name || nb.slug),
        isCurrent ? checkIcon() : null,
      );
      nbSwitchMenu.appendChild(item);
    }
  }

  async function openMenu() {
    menuOpen = true;
    nbSwitchMenu.hidden = false;
    nbSwitchBtn.setAttribute("aria-expanded", "true");
    if (!notebooksCache) {
      clearElement(nbSwitchMenu);
      nbSwitchMenu.appendChild(h("div", { class: "nb-switch-empty" }, "Loading…"));
      const data = (await libraryPromise) || (await getLibrary().catch(() => null));
      if (!menuOpen || signal.aborted) {
        return;
      }
      notebooksCache = data?.notebooks || [];
    }
    renderNbMenu(notebooksCache);
  }

  function closeMenu() {
    if (!menuOpen) {
      return;
    }
    menuOpen = false;
    nbSwitchMenu.hidden = true;
    nbSwitchBtn.setAttribute("aria-expanded", "false");
  }

  nbSwitchBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    if (menuOpen) {
      closeMenu();
    } else {
      openMenu();
    }
  });

  nbSwitchMenu.addEventListener("keydown", (e) => {
    const items = [...nbSwitchMenu.querySelectorAll('[data-testid="nb-switch-item"]')];
    if (items.length === 0) {
      return;
    }
    const idx = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown") {
      e.preventDefault();
      items[(idx + 1) % items.length].focus();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      items[(idx - 1 + items.length) % items.length].focus();
    }
  });

  // --- Section tree rendering & helpers ---
  function setGroupCollapsed(path, collapsed, persist = true) {
    const ref = groupRefs.get(path);
    if (!ref) {
      return;
    }
    if (collapsed) {
      collapsedSet.add(path);
    } else {
      collapsedSet.delete(path);
    }
    ref.btn.setAttribute("aria-expanded", collapsed ? "false" : "true");
    ref.childrenEl.hidden = collapsed;
    if (persist) {
      saveCollapsedState(slug, collapsedSet);
    }
  }

  function setTreeFocusTarget(el) {
    if (focusedTreeEl && focusedTreeEl !== el) {
      focusedTreeEl.setAttribute("tabindex", "-1");
    }
    focusedTreeEl = el;
    if (el) {
      el.setAttribute("tabindex", "0");
    }
  }

  function renderTreeNode(node, parentEl, depth) {
    for (const item of node.items) {
      if (item.type === "group") {
        const isCollapsed = collapsedSet.has(item.path);
        const groupBtn = h("button", {
          type: "button",
          class: "tree-row tree-group",
          "data-testid": "section-group",
          "data-path": item.path,
          role: "treeitem",
          "aria-expanded": isCollapsed ? "false" : "true",
          tabindex: "-1",
          title: item.displayName,
          style: `--depth: ${depth}`,
          onclick: () => {
            setTreeFocusTarget(groupBtn);
            setGroupCollapsed(item.path, !collapsedSet.has(item.path));
          },
        },
          chevronRightIcon(),
          h("span", { class: "tree-label" }, item.displayName),
        );

        const childrenEl = h("div", {
          class: "tree-group-children",
          role: "group",
          hidden: isCollapsed,
        });

        groupRefs.set(item.path, { btn: groupBtn, childrenEl });
        renderTreeNode(item, childrenEl, depth + 1);

        const wrap = h("div", { class: "tree-group-wrap", role: "none" },
          groupBtn,
          childrenEl,
        );
        parentEl.appendChild(wrap);
      } else {
        const sec = item.section;
        const hue = hueForName(sec.name);
        const secTitle = sec.converted ? sec.name : (sec.error || "Conversion failed");
        const hasColor = typeof sec.color === "string" && sec.color.length > 0;
        const styleParts = [`--depth: ${depth}`, `--sec-hue: ${hue}`];
        if (hasColor) {
          styleParts.push(`--sec-color: ${sec.color}`);
        }

        const secBtn = h("button", {
          type: "button",
          class: `tree-row tree-section${sec.converted ? "" : " is-unconverted"}${hasColor ? " has-sec-color" : ""}`,
          "data-testid": "section-tab",
          "data-rel": sec.rel,
          role: "treeitem",
          "aria-selected": "false",
          tabindex: "-1",
          title: secTitle,
          style: styleParts.join("; "),
          onclick: () => {
            setTreeFocusTarget(secBtn);
            selectSection(sec);
          },
        },
          h("span", { class: "sec-marker", "aria-hidden": "true" }),
          h("span", { class: "tree-label" }, sec.name),
        );

        sectionBtnMap.set(sec.rel, secBtn);
        parentEl.appendChild(secBtn);
      }
    }
  }

  renderTreeNode(treeRoot, sectionTreeEl, 0);

  if (sections.length === 0) {
    sectionTreeEl.appendChild(h("div", { class: "pages-empty" }, "No sections"));
  }

  function expandAncestors(sec) {
    let changed = false;
    for (const a of ancestorPaths(sec?.group)) {
      if (collapsedSet.has(a)) {
        setGroupCollapsed(a, false, false);
        changed = true;
      }
    }
    if (changed) {
      saveCollapsedState(slug, collapsedSet);
    }
  }

  function getVisibleTreeItems() {
    return [...sectionTreeEl.querySelectorAll('[role="treeitem"]')].filter((el) => {
      let cur = el.parentElement;
      while (cur && cur !== sectionTreeEl) {
        if (cur.hasAttribute("hidden")) {
          return false;
        }
        cur = cur.parentElement;
      }
      return true;
    });
  }

  sectionTreeEl.addEventListener("keydown", (e) => {
    const visible = getVisibleTreeItems();
    if (visible.length === 0) {
      return;
    }
    const target = e.target.closest('[role="treeitem"]');
    const idx = visible.indexOf(target);

    if (e.key === "ArrowDown") {
      e.preventDefault();
      const next = visible[Math.min(visible.length - 1, Math.max(0, idx + 1))];
      setTreeFocusTarget(next);
      next.focus();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      const prev = visible[Math.max(0, idx <= 0 ? 0 : idx - 1)];
      setTreeFocusTarget(prev);
      prev.focus();
    } else if (e.key === "Home") {
      e.preventDefault();
      setTreeFocusTarget(visible[0]);
      visible[0].focus();
    } else if (e.key === "End") {
      e.preventDefault();
      const last = visible[visible.length - 1];
      setTreeFocusTarget(last);
      last.focus();
    } else if (e.key === "ArrowRight" && target?.hasAttribute("data-path")) {
      e.preventDefault();
      const path = target.getAttribute("data-path");
      if (collapsedSet.has(path)) {
        setGroupCollapsed(path, false);
      } else {
        const ref = groupRefs.get(path);
        const firstChild = ref?.childrenEl.querySelector('[role="treeitem"]');
        if (firstChild) {
          setTreeFocusTarget(firstChild);
          firstChild.focus();
        }
      }
    } else if (e.key === "ArrowLeft" && target) {
      e.preventDefault();
      const path = target.getAttribute("data-path");
      if (path && !collapsedSet.has(path)) {
        setGroupCollapsed(path, true);
      } else {
        const parentGroup = target.closest(".tree-group-children");
        const parentBtn = parentGroup?.previousElementSibling;
        if (parentBtn && parentBtn.matches('[role="treeitem"]')) {
          setTreeFocusTarget(parentBtn);
          parentBtn.focus();
        }
      }
    }
  });

  // --- Section & page selection ---
  function showSectionMessage(sec, message, isError) {
    pageTitleEl.textContent = sec ? sec.name : nbName;
    pageTitleEl.title = pageTitleEl.textContent;
    pageDatesEl.textContent = "";
    pageDatesEl.hidden = true;
    mdLinkEl.hidden = true;
    tabLinkEl.hidden = true;
    pageFrame.hidden = true;
    pageFrame.removeAttribute("src");
    emptyNotebookEl.hidden = true;
    sectionErrorEl.hidden = false;
    sectionErrorEl.classList.toggle("is-error", Boolean(isError));
    sectionErrorEl.textContent = message;
  }

  function selectPage(p, { fromUser = false } = {}) {
    for (const item of pageListEl.querySelectorAll('[data-testid="page-item"]')) {
      const isMatch = item.getAttribute("data-md") === p.md;
      item.classList.toggle("active", isMatch);
      item.setAttribute("aria-selected", isMatch ? "true" : "false");
      item.setAttribute("tabindex", isMatch ? "0" : "-1");
      if (isMatch) {
        focusedPageEl = item;
      }
    }

    const title = p.title || "Untitled";
    pageTitleEl.textContent = title;
    pageTitleEl.title = title;

    const datesText = formatPageDates(p);
    pageDatesEl.textContent = datesText;
    pageDatesEl.hidden = !datesText;

    const htmlPath = p.html.startsWith(`${slug}/`) ? p.html : `${slug}/${p.html}`;
    const mdPath = p.md.startsWith(`${slug}/`) ? p.md : `${slug}/${p.md}`;

    emptyNotebookEl.hidden = true;
    sectionErrorEl.hidden = true;
    pageFrame.hidden = false;
    mdLinkEl.hidden = false;
    tabLinkEl.hidden = false;

    pageFrame.src = `/files/${htmlPath}`;
    mdLinkEl.href = `/files/${mdPath}`;
    tabLinkEl.href = `/files/${htmlPath}`;

    const newHash = `#/nb/${encodeURIComponent(slug)}?page=${encodeURIComponent(p.md)}`;
    if (window.location.hash !== newHash) {
      history.replaceState(null, "", newHash);
    }

    if (fromUser && isNarrowViewport()) {
      closeDrawer();
    }
  }

  function renderPagesForSection(sec, preferredMd = null) {
    clearElement(pageListEl);
    focusedPageEl = null;

    pagesHeaderTitle.textContent = sec.name;
    pagesHeaderTitle.title = sec.name;

    const pages = sec.pages || [];
    if (!sec.converted) {
      pageListEl.appendChild(h("div", { class: "pages-empty", "data-testid": "tree-empty" }, "No pages"));
      showSectionMessage(sec, sec.error || "This section could not be converted.", true);
      return;
    }

    if (pages.length === 0) {
      pageListEl.appendChild(h("div", { class: "pages-empty", "data-testid": "tree-empty" }, "No pages"));
      showSectionMessage(sec, "No pages in this section.", false);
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
      const level = Math.max(1, Number(p.level) || 1);
      const title = p.title || "Untitled";
      const pageBtn = h("button", {
        type: "button",
        "data-testid": "page-item",
        "data-md": p.md,
        class: "page-item",
        role: "option",
        "aria-selected": "false",
        tabindex: "-1",
        title,
        style: {
          paddingLeft: `${12 + (level - 1) * 14}px`,
        },
        onclick: () => selectPage(p, { fromUser: true }),
      },
        h("span", { class: "page-title-text" }, title),
      );
      pageListEl.appendChild(pageBtn);
    }

    selectPage(targetPage);
  }

  function selectSection(sec, preferredMd = null) {
    activeSection = sec;
    expandAncestors(sec);

    for (const [rel, btn] of sectionBtnMap.entries()) {
      const isSelected = rel === sec.rel;
      btn.classList.toggle("active", isSelected);
      btn.setAttribute("aria-selected", isSelected ? "true" : "false");
      if (isSelected) {
        setTreeFocusTarget(btn);
      }
    }

    renderPagesForSection(sec, preferredMd);
  }

  pageListEl.addEventListener("keydown", (e) => {
    const items = [...pageListEl.querySelectorAll('[data-testid="page-item"]')];
    if (items.length === 0 || !activeSection) {
      return;
    }
    const pages = activeSection.pages || [];
    const current = e.target.closest('[data-testid="page-item"]') || focusedPageEl || items[0];
    const idx = items.indexOf(current);

    let nextIdx = -1;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      nextIdx = Math.min(items.length - 1, Math.max(0, idx + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      nextIdx = Math.max(0, idx <= 0 ? 0 : idx - 1);
    } else if (e.key === "Home") {
      e.preventDefault();
      nextIdx = 0;
    } else if (e.key === "End") {
      e.preventDefault();
      nextIdx = items.length - 1;
    } else if ((e.key === "Enter" || e.key === " ") && idx >= 0 && pages[idx]) {
      e.preventDefault();
      selectPage(pages[idx], { fromUser: true });
      return;
    }

    if (nextIdx >= 0 && pages[nextIdx]) {
      selectPage(pages[nextIdx]);
      items[nextIdx].focus();
    }
  });

  // --- Search panel ---
  let searchTimer = null;

  function setSearchOpen(open, { keepDrawer = false } = {}) {
    searchOpen = open;
    railSearchBtn.setAttribute("aria-pressed", open ? "true" : "false");
    sectionsCol.hidden = open;
    pagesCol.hidden = open;
    searchCol.hidden = !open;

    if (open) {
      if (isNarrowViewport()) {
        setDrawerOpen(true);
      }
      requestAnimationFrame(() => searchInput.focus());
    } else {
      clearTimeout(searchTimer);
      searchInput.value = "";
      clearElement(searchHitsEl);
      if (isNarrowViewport() && !keepDrawer) {
        closeDrawer();
      }
      if (activeSection) {
        expandAncestors(activeSection);
        const btn = sectionBtnMap.get(activeSection.rel);
        btn?.scrollIntoView({ block: "nearest" });
      }
    }
  }

  railSearchBtn.addEventListener("click", () => {
    setSearchOpen(!searchOpen);
  });

  function selectFromSearchHit(hit) {
    const relMd = hit.md_path.startsWith(`${slug}/`) ? hit.md_path.slice(slug.length + 1) : hit.md_path;
    const relHtml = hit.html_path.startsWith(`${slug}/`) ? hit.html_path.slice(slug.length + 1) : hit.html_path;

    let matchingSec = null;
    let matchingPage = null;
    for (const s of sections) {
      const p = (s.pages || []).find((pg) => pg.md === relMd || pg.html === relHtml);
      if (p) {
        matchingSec = s;
        matchingPage = p;
        break;
      }
    }

    if (matchingSec && matchingPage) {
      selectSection(matchingSec, matchingPage.md);
    } else {
      emptyNotebookEl.hidden = true;
      sectionErrorEl.hidden = true;
      pageFrame.hidden = false;
      mdLinkEl.hidden = false;
      tabLinkEl.hidden = false;
      pageFrame.src = `/files/${hit.html_path}`;
      pageTitleEl.textContent = hit.title || "Untitled";
      pageTitleEl.title = pageTitleEl.textContent;
      pageDatesEl.textContent = "";
      pageDatesEl.hidden = true;
      mdLinkEl.href = `/files/${hit.md_path}`;
      tabLinkEl.href = `/files/${hit.html_path}`;
    }

    if (isNarrowViewport()) {
      closeDrawer();
    }
  }

  async function performSearch() {
    const q = searchInput.value.trim();
    if (!q) {
      clearElement(searchHitsEl);
      return;
    }

    clearElement(searchHitsEl);
    searchHitsEl.appendChild(h("div", { class: "search-status" }, "Searching…"));

    try {
      const data = await searchNotes(q, slug);
      if (signal.aborted || !searchOpen || searchInput.value.trim() !== q) {
        return;
      }
      const hits = data.hits || [];
      clearElement(searchHitsEl);

      if (hits.length === 0) {
        searchHitsEl.appendChild(h("div", { class: "search-status" }, "No matching pages found"));
        return;
      }

      for (const hit of hits) {
        const hitEl = h("button", {
          type: "button",
          class: "search-hit",
          "data-testid": "search-hit",
          onclick: () => selectFromSearchHit(hit),
        },
          h("div", { class: "hit-title" }, hit.title || "Untitled"),
          h("div", { class: "hit-section mono" }, hit.section),
          h("div", { class: "hit-snippet" }, renderSnippet(hit.snippet)),
        );
        searchHitsEl.appendChild(hitEl);
      }
    } catch (err) {
      if (signal.aborted) {
        return;
      }
      clearElement(searchHitsEl);
      searchHitsEl.appendChild(h("div", { class: "error-text search-status" }, err.message || "Search failed"));
    }
  }

  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(performSearch, 200);
  });

  // --- Global view listeners (cleaned up on route change) ---
  window.addEventListener("click", (e) => {
    if (!browsePane.isConnected) {
      ac.abort();
      return;
    }
    if (menuOpen && !sectionsHeader.contains(e.target)) {
      closeMenu();
    }
  }, { signal });

  window.addEventListener("keydown", (e) => {
    if (!browsePane.isConnected) {
      ac.abort();
      return;
    }
    if (e.key === "Escape") {
      if (menuOpen) {
        e.preventDefault();
        closeMenu();
        nbSwitchBtn.focus();
      } else if (searchOpen) {
        e.preventDefault();
        setSearchOpen(false);
        railSearchBtn.focus();
      } else if (drawerOpen) {
        e.preventDefault();
        closeDrawer();
        railNavBtn.focus();
      }
      return;
    }
    if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) {
      e.preventDefault();
      if (!searchOpen) {
        setSearchOpen(true);
      } else {
        searchInput.focus();
      }
    }
  }, { signal });

  window.addEventListener("resize", () => {
    if (!browsePane.isConnected) {
      ac.abort();
      return;
    }
    if (!isNarrowViewport() && drawerOpen) {
      closeDrawer();
    }
  }, { signal });

  // --- Initial selection ---
  if (initSec) {
    selectSection(initSec, initialPageMd);
  } else {
    pagesHeaderTitle.textContent = nbName;
    pageListEl.appendChild(h("div", { class: "pages-empty" }, "No pages"));
    pageTitleEl.textContent = nbName;
    pageDatesEl.hidden = true;
    mdLinkEl.hidden = true;
    tabLinkEl.hidden = true;
    pageFrame.hidden = true;
    emptyNotebookEl.hidden = false;
  }
}
