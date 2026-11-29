/**
 * Export notebook sections view (#/nb/<slug>/export).
 */

import {
  getDates,
  getManifest,
  getState,
  postExport,
  postOpenPath,
  postPickFolder,
  putDates,
} from "../api.js";
import { clearElement, formatBytes, h } from "../dom.js";

function formatDisplayDate(isoStr) {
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

function localTodayIso() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function sectionDateSpan(sec) {
  const pages = sec.pages || [];
  const createds = pages.map((p) => p.created).filter(Boolean);
  const updateds = pages.map((p) => p.updated).filter(Boolean);
  const allDates = [...createds, ...updateds];
  if (allDates.length === 0) {
    return "";
  }
  const minCreated = createds.length > 0 ? createds.reduce((a, b) => (a < b ? a : b)) : allDates.reduce((a, b) => (a < b ? a : b));
  const maxUpdated = updateds.length > 0 ? updateds.reduce((a, b) => (a > b ? a : b)) : allDates.reduce((a, b) => (a > b ? a : b));
  return `${formatDisplayDate(minCreated)} – ${formatDisplayDate(maxUpdated)}`;
}

function pageInDateRange(page, fromIso, toIso) {
  for (const key of ["created", "updated"]) {
    const val = page[key];
    if (!val) {
      continue;
    }
    if ((!fromIso || val >= fromIso) && (!toIso || val < toIso)) {
      return true;
    }
  }
  return false;
}

function buildGroupTree(sections) {
  const root = { name: "", path: "", children: new Map(), sections: [] };
  for (const sec of sections) {
    const groupParts = (sec.group || "").split("/").filter(Boolean);
    let node = root;
    let curPath = "";
    for (const part of groupParts) {
      curPath = curPath ? `${curPath}/${part}` : part;
      if (!node.children.has(part)) {
        node.children.set(part, {
          name: part,
          path: curPath,
          children: new Map(),
          sections: [],
        });
      }
      node = node.children.get(part);
    }
    node.sections.push(sec);
  }
  return root;
}

function sortedChildNodes(node, isRoot) {
  const arr = Array.from(node.children.values());
  if (isRoot) {
    arr.sort((a, b) => {
      const aBin = a.name === "OneNote_RecycleBin" ? 1 : 0;
      const bBin = b.name === "OneNote_RecycleBin" ? 1 : 0;
      return aBin - bBin;
    });
  }
  return arr;
}

export async function renderExport(container, slug) {
  clearElement(container);
  container.appendChild(h("div", { class: "loading-text" }, "Loading…"));

  let manifest;
  let datesData;
  let appState;
  try {
    [manifest, datesData, appState] = await Promise.all([
      getManifest(slug),
      getDates(slug),
      getState(),
    ]);
  } catch (err) {
    clearElement(container);
    container.appendChild(
      h("div", { class: "error-container" },
        h("div", { class: "error-text" }, err.message || "Failed to load export view"),
        h("a", {
          href: `#/nb/${encodeURIComponent(slug)}`,
          class: "btn btn-secondary",
          style: { marginTop: "12px" },
        }, "← Back to notebook"),
      ),
    );
    return;
  }

  const nbName = manifest.name || slug;
  document.title = `Export — ${nbName} — onegrab`;
  clearElement(container);

  const header = h("div", { class: "export-header" },
    h("a", {
      href: `#/nb/${encodeURIComponent(slug)}`,
      class: "back-link",
    }, "← Back to notebook"),
    h("h1", null, `Export — ${nbName}`),
  );

  // Tree state
  const sectionItems = []; // { sec, checkbox }
  const groupNodes = []; // { checkbox, descendantItems }

  const summaryEl = h("span", {
    class: "export-summary text-13 tabular-nums",
    "data-testid": "export-summary",
  });

  const exportRunBtn = h("button", {
    type: "button",
    class: "btn btn-primary export-run-btn",
    "data-testid": "export-run",
    disabled: true,
  }, "Export 0 sections");

  function syncSelectionState() {
    let selSections = 0;
    let selPages = 0;
    for (const item of sectionItems) {
      if (item.checkbox.checked) {
        selSections += 1;
        selPages += (item.sec.pages || []).length;
      }
    }

    for (const g of groupNodes) {
      const enabled = g.descendantItems.filter((it) => !it.checkbox.disabled);
      if (enabled.length === 0) {
        g.checkbox.checked = false;
        g.checkbox.indeterminate = false;
        g.checkbox.disabled = true;
      } else {
        const checkedCount = enabled.filter((it) => it.checkbox.checked).length;
        g.checkbox.disabled = false;
        g.checkbox.checked = checkedCount === enabled.length;
        g.checkbox.indeterminate = checkedCount > 0 && checkedCount < enabled.length;
      }
    }

    const secWord = selSections === 1 ? "section" : "sections";
    const pageWord = selPages === 1 ? "page" : "pages";
    summaryEl.textContent = `${selSections} ${secWord} · ${selPages} ${pageWord} selected`;
    exportRunBtn.textContent = `Export ${selSections} ${secWord}`;
    exportRunBtn.disabled = selSections === 0;
  }

  // Tree toolbar
  const tickAllBtn = h("button", {
    type: "button",
    class: "btn-link",
    onclick: () => {
      for (const item of sectionItems) {
        if (!item.checkbox.disabled) {
          item.checkbox.checked = true;
        }
      }
      syncSelectionState();
    },
  }, "Tick all");

  const clearBtn = h("button", {
    type: "button",
    class: "btn-link",
    onclick: () => {
      for (const item of sectionItems) {
        item.checkbox.checked = false;
      }
      syncSelectionState();
    },
  }, "Clear");

  const treeToolbar = h("div", { class: "export-tree-toolbar" },
    h("div", { class: "export-tree-actions" },
      tickAllBtn,
      h("span", { class: "toolbar-sep" }, "/"),
      clearBtn,
    ),
    summaryEl,
  );

  const treeBody = h("div", {
    class: "export-tree",
    "data-testid": "export-tree",
  });

  function renderSectionRow(sec) {
    const isConverted = Boolean(sec.converted);
    const pages = sec.pages || [];
    const span = sectionDateSpan(sec);

    const chk = h("input", {
      type: "checkbox",
      class: "export-check",
      disabled: !isConverted,
      title: !isConverted && sec.error ? sec.error : null,
      onchange: syncSelectionState,
    });

    const pagesListEl = h("div", {
      class: "export-pages-list",
      style: { display: "none" },
    });

    for (const p of pages) {
      const pCreated = p.created ? formatDisplayDate(p.created) : "—";
      const pUpdated = p.updated ? formatDisplayDate(p.updated) : "—";
      pagesListEl.appendChild(
        h("div", { class: "export-page-row" },
          h("span", { class: "export-page-title" }, p.title || "Untitled"),
          h("span", { class: "export-page-dates text-13 tabular-nums" },
            `${pCreated} / ${pUpdated}`,
          ),
        ),
      );
    }

    let pagesExpanded = false;
    const pagesToggleBtn = pages.length > 0
      ? h("button", {
          type: "button",
          class: "export-pages-toggle",
          "aria-expanded": "false",
          onclick: () => {
            pagesExpanded = !pagesExpanded;
            pagesToggleBtn.setAttribute("aria-expanded", String(pagesExpanded));
            pagesToggleBtn.textContent = pagesExpanded ? "▾ Pages" : "▸ Pages";
            pagesListEl.style.display = pagesExpanded ? "flex" : "none";
          },
        }, "▸ Pages")
      : null;

    const metaParts = [
      h("span", { class: "export-sec-count tabular-nums" },
        `${pages.length} ${pages.length === 1 ? "page" : "pages"}`,
      ),
    ];
    if (span) {
      metaParts.push(h("span", { class: "export-sec-dates tabular-nums" }, span));
    }
    if (!isConverted) {
      metaParts.push(
        h("span", {
          class: "export-failed-tag",
          title: sec.error || "Conversion failed",
        }, "failed"),
      );
    }

    const rowMain = h("div", { class: "export-sec-main" },
      h("label", {
        class: `export-sec-label ${isConverted ? "" : "is-failed"}`,
        title: !isConverted && sec.error ? sec.error : null,
      },
        chk,
        h("span", { class: "export-sec-name" }, sec.name),
      ),
      h("div", { class: "export-sec-meta text-13" },
        ...metaParts,
        pagesToggleBtn,
      ),
    );

    const rowWrap = h("div", {
      class: "export-sec-row",
      "data-testid": "export-section",
      "data-rel": sec.rel,
    },
      rowMain,
      pagesListEl,
    );

    const item = { sec, checkbox: chk };
    sectionItems.push(item);
    return { el: rowWrap, item };
  }

  function countNodeSections(node) {
    let total = node.sections.length;
    for (const child of node.children.values()) {
      total += countNodeSections(child);
    }
    return total;
  }

  function renderGroupNode(node, isRoot = false) {
    const fragment = document.createDocumentFragment();
    const descendantItems = [];

    for (const sec of node.sections) {
      const rendered = renderSectionRow(sec);
      descendantItems.push(rendered.item);
      fragment.appendChild(rendered.el);
    }

    for (const child of sortedChildNodes(node, isRoot)) {
      const childBody = h("div", { class: "export-group-children" });
      const childContent = renderGroupNode(child, false);
      childBody.appendChild(childContent.fragment);
      descendantItems.push(...childContent.descendantItems);

      const startCollapsed = child.name === "OneNote_RecycleBin";
      let expanded = !startCollapsed;
      childBody.style.display = expanded ? "block" : "none";

      const groupChk = h("input", {
        type: "checkbox",
        class: "export-check",
        onchange: () => {
          const targetChecked = groupChk.checked;
          for (const it of childContent.descendantItems) {
            if (!it.checkbox.disabled) {
              it.checkbox.checked = targetChecked;
            }
          }
          syncSelectionState();
        },
      });

      const disclosureBtn = h("button", {
        type: "button",
        class: "export-group-toggle",
        "aria-expanded": String(expanded),
        onclick: () => {
          expanded = !expanded;
          disclosureBtn.setAttribute("aria-expanded", String(expanded));
          disclosureBtn.textContent = expanded ? "▾" : "▸";
          childBody.style.display = expanded ? "block" : "none";
        },
      }, expanded ? "▾" : "▸");

      const secCount = countNodeSections(child);
      const groupHeader = h("div", { class: "export-group-row" },
        disclosureBtn,
        groupChk,
        h("span", { class: "export-group-name" }, child.name),
        h("span", { class: "export-group-count text-13" },
          `(${secCount} ${secCount === 1 ? "section" : "sections"})`,
        ),
      );

      groupNodes.push({
        checkbox: groupChk,
        descendantItems: childContent.descendantItems,
      });

      const groupWrap = h("div", { class: "export-group" },
        groupHeader,
        childBody,
      );
      fragment.appendChild(groupWrap);
    }

    return { fragment, descendantItems };
  }

  const rootTree = buildGroupTree(manifest.sections || []);
  const renderedTree = renderGroupNode(rootTree, true);
  if (sectionItems.length === 0) {
    treeBody.appendChild(
      h("div", { class: "tree-empty" }, "This notebook has no sections yet."),
    );
  } else {
    treeBody.appendChild(renderedTree.fragment);
  }

  const treePanel = h("div", { class: "export-tree-card" },
    treeToolbar,
    treeBody,
  );

  // --- Right options panel ---

  // a. Exams card
  let exams = datesData.exams || [];
  let currentWindow = datesData.window || { from: null, until: null };

  const examsListEl = h("div", { class: "exams-list" });
  const examWindowEl = h("div", { class: "help-text" });
  const examErrorEl = h("div", { class: "error-text", style: { display: "none" } });

  const examDateInput = h("input", {
    type: "date",
    "data-testid": "exam-date",
    class: "exam-date-input",
  });
  const examLabelInput = h("input", {
    type: "text",
    "data-testid": "exam-label",
    placeholder: "Label",
    maxlength: "60",
    class: "exam-label-input",
  });
  const examAddBtn = h("button", {
    type: "button",
    class: "btn btn-secondary",
    "data-testid": "exam-add",
  }, "Add");

  const rangeFromInput = h("input", {
    type: "date",
    "data-testid": "range-from",
    class: "range-date-input",
  });
  const rangeToInput = h("input", {
    type: "date",
    "data-testid": "range-to",
    class: "range-date-input",
  });
  const rangeLastExamBtn = h("button", {
    type: "button",
    class: "btn btn-secondary",
    "data-testid": "range-last-exam",
    onclick: () => {
      if (!currentWindow.from) {
        return;
      }
      rangeFromInput.value = currentWindow.from;
      rangeToInput.value = currentWindow.until || "";
    },
  }, "Since last exam");

  async function persistExams(nextExams) {
    examErrorEl.style.display = "none";
    examAddBtn.disabled = true;
    try {
      const updated = await putDates(slug, nextExams);
      exams = updated.exams || [];
      currentWindow = updated.window || { from: null, until: null };
      renderExams();
    } catch (err) {
      examErrorEl.textContent = err.message || "Failed to save exam dates";
      examErrorEl.style.display = "block";
    } finally {
      examAddBtn.disabled = false;
    }
  }

  function renderExams() {
    clearElement(examsListEl);
    for (const ex of exams) {
      const row = h("div", { class: "exam-row" },
        h("span", { class: "exam-date mono tabular-nums" }, formatDisplayDate(ex.date)),
        h("span", { class: "exam-label" }, ex.label || "—"),
        h("button", {
          type: "button",
          class: "exam-remove-btn",
          "data-testid": "exam-remove",
          title: "Remove exam",
          "aria-label": `Remove exam ${ex.date}`,
          onclick: () => {
            const next = exams.filter((item) => item.date !== ex.date);
            persistExams(next);
          },
        }, "✕"),
      );
      examsListEl.appendChild(row);
    }

    if (exams.length === 0) {
      examWindowEl.textContent =
        "No exams yet — add the dates of your exams to tick everything since the last one.";
    } else if (currentWindow.from && currentWindow.until) {
      examWindowEl.textContent =
        `Last exam ${formatDisplayDate(currentWindow.from)} · next exam ${formatDisplayDate(currentWindow.until)}`;
    } else if (currentWindow.from) {
      examWindowEl.textContent =
        `Last exam ${formatDisplayDate(currentWindow.from)} · no upcoming exam`;
    } else if (currentWindow.until) {
      examWindowEl.textContent =
        `No past exam · next exam ${formatDisplayDate(currentWindow.until)}`;
    }

    rangeLastExamBtn.disabled = !currentWindow.from;
  }

  examAddBtn.onclick = () => {
    const dateVal = examDateInput.value.trim();
    if (!dateVal) {
      examDateInput.focus();
      return;
    }
    const labelVal = examLabelInput.value.trim().slice(0, 60);
    const next = exams.filter((e) => e.date !== dateVal);
    next.push({ date: dateVal, label: labelVal });
    examDateInput.value = "";
    examLabelInput.value = "";
    persistExams(next);
  };

  const examsCard = h("section", {
    class: "export-card",
    "data-testid": "exams-card",
  },
    h("h2", null, "Exams"),
    examsListEl,
    h("div", { class: "exam-add-row" },
      examDateInput,
      examLabelInput,
      examAddBtn,
    ),
    examWindowEl,
    examErrorEl,
  );

  // b. Date range card
  const rangeTickBtn = h("button", {
    type: "button",
    class: "btn btn-outline-primary",
    "data-testid": "range-tick",
    onclick: () => {
      const fromIso = rangeFromInput.value.trim() || null;
      const toIso = rangeToInput.value.trim() || null;
      if (!fromIso && !toIso) {
        return;
      }
      for (const item of sectionItems) {
        if (item.checkbox.disabled) {
          continue;
        }
        const pages = item.sec.pages || [];
        if (pages.some((p) => pageInDateRange(p, fromIso, toIso))) {
          item.checkbox.checked = true;
        }
      }
      syncSelectionState();
    },
  }, "Tick sections in range");

  const rangeCard = h("section", { class: "export-card" },
    h("h2", null, "Date range"),
    h("div", { class: "range-inputs-grid" },
      h("label", { class: "range-field" },
        h("span", { class: "text-13" }, "From"),
        rangeFromInput,
      ),
      h("label", { class: "range-field" },
        h("span", { class: "text-13" }, "To"),
        rangeToInput,
      ),
    ),
    h("div", { class: "range-buttons" },
      rangeLastExamBtn,
      rangeTickBtn,
    ),
    h("p", { class: "help-text" },
      "Uses the dates OneNote stores for each page. Pages made earlier but taught later are not caught — check the ticks.",
    ),
  );

  // c. Export to card
  const defaultBaseDir = (appState.export_dir || "").replace(/\/+$/, "");
  const defaultTarget = defaultBaseDir
    ? `${defaultBaseDir}/${slug}-${localTodayIso()}`
    : `${slug}-${localTodayIso()}`;

  const targetInput = h("input", {
    type: "text",
    "data-testid": "export-target",
    value: defaultTarget,
  });

  const pickFolderBtn = h("button", {
    type: "button",
    class: "btn btn-secondary",
    "data-testid": "pick-folder",
    style: { display: appState.folder_picker ? "inline-flex" : "none" },
    onclick: async () => {
      pickFolderBtn.disabled = true;
      try {
        const res = await postPickFolder(targetInput.value.trim() || null);
        if (res && res.path) {
          targetInput.value = res.path;
        }
      } catch {
        // Ignore cancel/picker error
      } finally {
        pickFolderBtn.disabled = false;
      }
    },
  }, "Choose…");

  const formatRadios = [
    { value: "both", label: "HTML + Markdown", checked: true },
    { value: "html", label: "HTML", checked: false },
    { value: "md", label: "Markdown", checked: false },
  ];

  const formatGroup = h("div", { class: "export-format-group" },
    ...formatRadios.map((opt) =>
      h("label", { class: "radio-label" },
        h("input", {
          type: "radio",
          name: "export-format",
          value: opt.value,
          checked: opt.checked,
        }),
        opt.label,
      ),
    ),
  );

  const resultEl = h("div", {
    class: "export-result",
    "data-testid": "export-result",
    style: { display: "none" },
  });

  exportRunBtn.onclick = async () => {
    const selectedRels = sectionItems
      .filter((it) => it.checkbox.checked)
      .map((it) => it.sec.rel);
    if (selectedRels.length === 0) {
      return;
    }

    const target = targetInput.value.trim();
    if (!target) {
      targetInput.focus();
      return;
    }

    const checkedRadio = formatGroup.querySelector('input[name="export-format"]:checked');
    const fmtVal = checkedRadio ? checkedRadio.value : "both";
    const formats = fmtVal === "both" ? ["html", "md"] : [fmtVal];

    exportRunBtn.disabled = true;
    clearElement(resultEl);
    resultEl.style.display = "none";

    try {
      const res = await postExport(slug, selectedRels, target, formats);
      const mb = (res.bytes / (1024 * 1024)).toFixed(1);
      const secWord = res.sections === 1 ? "section" : "sections";
      const pageWord = res.pages === 1 ? "page" : "pages";

      resultEl.className = "export-result is-ok";
      resultEl.appendChild(
        h("div", { class: "export-result-text" },
          `Exported ${res.sections} ${secWord} (${res.pages} ${pageWord}, ${mb} MB) to ${res.target}`,
        ),
      );
      resultEl.appendChild(
        h("button", {
          type: "button",
          class: "btn btn-secondary",
          "data-testid": "open-folder",
          onclick: async () => {
            try {
              await postOpenPath(res.target);
            } catch {
              // ignore if opener unavailable
            }
          },
        }, "Open folder"),
      );
      resultEl.style.display = "flex";
    } catch (err) {
      resultEl.className = "export-result is-error";
      resultEl.appendChild(
        h("div", { class: "error-text" }, err.message || "Export failed"),
      );
      resultEl.style.display = "flex";
    } finally {
      syncSelectionState();
    }
  };

  const exportCard = h("section", { class: "export-card" },
    h("h2", null, "Export to"),
    h("div", { class: "export-target-row" },
      targetInput,
      pickFolderBtn,
    ),
    formatGroup,
    exportRunBtn,
    resultEl,
  );

  const optionsPanel = h("div", { class: "export-options" },
    examsCard,
    rangeCard,
    exportCard,
  );

  const layout = h("div", { class: "export-layout" },
    treePanel,
    optionsPanel,
  );

  container.appendChild(header);
  container.appendChild(layout);

  renderExams();
  syncSelectionState();
}
