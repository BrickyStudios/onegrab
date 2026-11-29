/**
 * Section tree construction and collapsed-state persistence for browse view.
 */

const RECYCLE_BIN_GROUP = "OneNote_RecycleBin";

function moveRecycleBinLast(node) {
  const normal = [];
  const bins = [];
  for (const item of node.items) {
    if (item.type === "group") {
      moveRecycleBinLast(item);
      if (item.name === RECYCLE_BIN_GROUP) {
        bins.push(item);
        continue;
      }
    }
    normal.push(item);
  }
  node.items = [...normal, ...bins];
}

export function buildSectionTree(sections) {
  const root = {
    type: "group",
    name: "",
    displayName: "",
    path: "",
    groupMap: new Map(),
    items: [],
  };

  for (const sec of sections || []) {
    const parts = (sec.group || "").split("/").filter(Boolean);
    let node = root;
    let curPath = "";

    for (const part of parts) {
      curPath = curPath ? `${curPath}/${part}` : part;
      if (!node.groupMap.has(part)) {
        const groupNode = {
          type: "group",
          name: part,
          displayName: part === RECYCLE_BIN_GROUP ? "Recycle bin" : part,
          path: curPath,
          groupMap: new Map(),
          items: [],
        };
        node.groupMap.set(part, groupNode);
        node.items.push(groupNode);
      }
      node = node.groupMap.get(part);
    }

    node.items.push({ type: "section", section: sec });
  }

  moveRecycleBinLast(root);
  return root;
}

export function firstSectionInTree(node) {
  for (const item of node.items) {
    if (item.type === "section") {
      return item.section;
    }
    const found = firstSectionInTree(item);
    if (found) {
      return found;
    }
  }
  return null;
}

export function collectGroupPaths(node, out = []) {
  for (const item of node.items) {
    if (item.type === "group") {
      out.push(item.path);
      collectGroupPaths(item, out);
    }
  }
  return out;
}

export function ancestorPaths(groupStr) {
  const parts = (groupStr || "").split("/").filter(Boolean);
  const paths = [];
  let cur = "";
  for (const part of parts) {
    cur = cur ? `${cur}/${part}` : part;
    paths.push(cur);
  }
  return paths;
}

function storageKey(slug) {
  return `onegrab.collapsed.${slug}`;
}

export function loadCollapsedState(slug, allGroupPaths, initialSection) {
  const ancestors = new Set(ancestorPaths(initialSection?.group));
  let stored = null;
  try {
    const raw = localStorage.getItem(storageKey(slug));
    if (raw !== null) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        stored = parsed.filter((p) => typeof p === "string");
      }
    }
  } catch {
    stored = null;
  }

  let collapsed;
  if (stored === null) {
    collapsed = new Set(allGroupPaths.filter((p) => !ancestors.has(p)));
  } else {
    collapsed = new Set(stored);
    for (const a of ancestors) {
      collapsed.delete(a);
    }
  }
  return collapsed;
}

export function saveCollapsedState(slug, collapsedSet) {
  try {
    localStorage.setItem(storageKey(slug), JSON.stringify([...collapsedSet]));
  } catch {
    // Ignore storage quota or private-mode failures
  }
}
