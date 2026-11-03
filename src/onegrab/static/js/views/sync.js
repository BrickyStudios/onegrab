/**
 * Sync progress view (#/sync/<job>).
 */

import { cancelJob, getJob } from "../api.js";
import { clearElement, h } from "../dom.js";

export async function renderSync(container, jobId) {
  document.title = "Downloading — onegrab";
  clearElement(container);

  const heading = h("h1", null, "Downloading");
  const totalCounter = h("div", {
    class: "sync-total tabular-nums",
    "data-testid": "sync-total",
  }, "0 / 0");

  const totalLabel = h("div", { class: "sync-total-label" }, "files");

  const progressBar = h("div", {
    class: "progress-bar",
    role: "progressbar",
    "aria-valuenow": "0",
    "aria-valuemin": "0",
    "aria-valuemax": "100",
    style: { width: "0%" },
  });

  const progressBarWrap = h("div", { class: "progress-bar-wrap" }, progressBar);

  const statusLine = h("div", {
    class: "sync-status",
    "data-testid": "sync-status",
    "data-state": "pending",
  }, "Starting…");

  const rowsList = h("div", { class: "sync-rows" });
  const showAllBtn = h("button", {
    type: "button",
    class: "btn-link",
    style: { display: "none", alignSelf: "center" },
  });

  const rowsContainer = h("div", { class: "sync-rows-container" },
    rowsList,
    showAllBtn,
  );

  const errorsList = h("div", {
    class: "sync-errors",
    "data-testid": "sync-errors",
    style: { display: "none" },
  });

  const noticeArea = h("div", null);
  const actionsArea = h("div", { class: "sync-actions" });

  const cancelBtn = h("button", {
    type: "button",
    class: "btn btn-secondary",
    "data-testid": "cancel-btn",
    onclick: async () => {
      cancelBtn.disabled = true;
      cancelBtn.textContent = "Stopping…";
      try {
        await cancelJob(jobId);
      } catch (err) {
        cancelBtn.disabled = false;
        cancelBtn.textContent = "Stop";
      }
    },
  }, "Stop");

  actionsArea.appendChild(cancelBtn);

  const syncCard = h("div", { class: "sync-card" },
    h("div", { class: "sync-counter-wrap" },
      totalCounter,
      totalLabel,
      progressBarWrap,
    ),
    statusLine,
    noticeArea,
    rowsContainer,
    errorsList,
    actionsArea,
  );

  const wrap = h("div", { class: "sync-container" },
    h("div", { class: "view-header" }, heading),
    syncCard,
  );

  container.appendChild(wrap);

  // State
  let doneCount = 0;
  let totalCount = 0;
  let showAllRows = false;
  const rowElements = new Map(); // section -> { el, statusEl, state }
  const rowKeys = [];

  function updateCounter(done, total) {
    if (total > totalCount) {
      totalCount = total;
    }
    if (done > doneCount) {
      doneCount = done;
    }
    totalCounter.textContent = `${doneCount} / ${totalCount}`;
    const pct = totalCount > 0 ? Math.min(100, Math.round((doneCount / totalCount) * 100)) : 0;
    progressBar.style.width = `${pct}%`;
    progressBar.setAttribute("aria-valuenow", String(pct));
  }

  function getOrCreateRow(section) {
    if (rowElements.has(section)) {
      return rowElements.get(section);
    }

    const stateSpan = h("span", { class: "text-13" }, "pending");
    const rowEl = h("div", {
      class: "sync-row",
      "data-testid": "sync-row",
      "data-section": section,
      "data-state": "pending",
    },
      h("span", null, section),
      stateSpan,
    );

    const item = { el: rowEl, statusEl: stateSpan, state: "pending" };
    rowElements.set(section, item);
    rowKeys.push(section);
    rowsList.appendChild(rowEl);
    updateRowVisibility();
    return item;
  }

  function setRowState(section, state, label = null) {
    const item = getOrCreateRow(section);

    // If changing from active, remove active attribute
    if (item.state === "active" && state !== "active") {
      item.el.removeAttribute("data-state");
    }

    item.state = state;
    item.el.setAttribute("data-state", state);
    item.statusEl.textContent = label || state;
  }

  function updateRowVisibility() {
    const total = rowKeys.length;
    if (total <= 50 || showAllRows) {
      showAllBtn.style.display = "none";
      for (const key of rowKeys) {
        rowElements.get(key).el.style.display = "";
      }
    } else {
      showAllBtn.style.display = "block";
      showAllBtn.textContent = `Show all ${total} files`;
      const threshold = total - 12;
      for (let i = 0; i < total; i++) {
        const key = rowKeys[i];
        rowElements.get(key).el.style.display = i >= threshold ? "" : "none";
      }
    }
  }

  showAllBtn.onclick = () => {
    showAllRows = true;
    updateRowVisibility();
  };

  function addError(msg, file = "") {
    errorsList.style.display = "flex";
    const errRow = h("div", { class: "sync-error-item" });
    if (file) {
      errRow.appendChild(h("span", { class: "mono" }, file));
      errRow.appendChild(document.createTextNode(": "));
    }
    errRow.appendChild(document.createTextNode(msg));
    errorsList.appendChild(errRow);
  }

  function finishJob(job) {
    if (actionsArea.contains(cancelBtn)) {
      actionsArea.removeChild(cancelBtn);
    }

    const results = job.results || [];
    const slugs = [];
    for (const r of results) {
      if (r.slug && !slugs.includes(r.slug)) {
        slugs.push(r.slug);
      }
      if (r.errors) {
        for (const e of r.errors) {
          addError(e, r.notebook);
        }
      }
      if (r.login_expired) {
        showLoginExpired();
      }
    }

    if (job.status === "done") {
      heading.textContent = "Done";
      document.title = "Done — onegrab";
      statusLine.setAttribute("data-state", "done");
      statusLine.textContent = "Download complete";
      updateCounter(totalCount, totalCount);

      // Open notebook button(s)
      for (const slug of slugs) {
        const openBtn = h("a", {
          href: `#/nb/${slug}`,
          class: "btn btn-primary",
          "data-testid": "open-notebook-btn",
        }, "Open notebook");
        actionsArea.appendChild(openBtn);
      }
    } else if (job.status === "cancelled") {
      heading.textContent = "Stopped";
      document.title = "Stopped — onegrab";
      statusLine.setAttribute("data-state", "cancelled");
      statusLine.textContent = "Download stopped";
    } else {
      heading.textContent = "Failed";
      document.title = "Failed — onegrab";
      statusLine.setAttribute("data-state", "failed");
      statusLine.textContent = job.error || "Download failed";
    }

    const backBtn = h("a", {
      href: "#/",
      class: "btn btn-secondary",
    }, "Back to library");
    actionsArea.appendChild(backBtn);
  }

  function showLoginExpired() {
    clearElement(noticeArea);
    const notice = h("div", {
      class: "notice notice-warning",
    }, "Your sign-in expired. Sign in again on the Add notebooks page, then retry.");
    noticeArea.appendChild(notice);
  }

  // Connect to SSE
  const es = new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/events`);

  es.addEventListener("progress", (e) => {
    try {
      const ev = JSON.parse(e.data);
      if (ev.total) {
        updateCounter(ev.done || doneCount, ev.total);
      }

      if (ev.kind === "plan") {
        if (ev.total) {
          updateCounter(0, ev.total);
        }
      } else if (ev.kind === "download") {
        if (ev.section) {
          setRowState(ev.section, "active", "downloading");
          statusLine.textContent = `Downloading ${ev.section}`;
          statusLine.setAttribute("data-state", "active");
        }
        if (ev.done && ev.total) {
          updateCounter(ev.done, ev.total);
        }
      } else if (ev.kind === "convert") {
        if (ev.section) {
          setRowState(ev.section, "active", "converting");
          statusLine.textContent = `Converting ${ev.section}`;
          statusLine.setAttribute("data-state", "active");
        }
      } else if (ev.kind === "index") {
        statusLine.textContent = "Building the search index";
      } else if (ev.kind === "error") {
        if (ev.section) {
          setRowState(ev.section, "error", "error");
        }
        addError(ev.message || "Error occurred", ev.section);
      }
    } catch {
      // ignore JSON parse error
    }
  });

  es.addEventListener("end", (e) => {
    es.close();
    try {
      const jobData = JSON.parse(e.data);
      // Mark all pending/active rows as done if overall job is done
      if (jobData.status === "done") {
        for (const key of rowKeys) {
          const item = rowElements.get(key);
          if (item.state !== "error") {
            setRowState(key, "done", "done");
          }
        }
      }
      finishJob(jobData);
    } catch {
      // fallback to poll
      getJob(jobId).then(finishJob).catch(() => {});
    }
  });

  es.onerror = async () => {
    // If EventSource errors out, check if job already completed
    try {
      const job = await getJob(jobId);
      if (job.status !== "running") {
        es.close();
        finishJob(job);
      }
    } catch {
      // ignore
    }
  };
}
