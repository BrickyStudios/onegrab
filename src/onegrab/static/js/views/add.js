/**
 * Add notebooks view (#/add).
 */

import { postDiscover, postLogin, postSync } from "../api.js";
import { clearElement, formatBytes, h } from "../dom.js";

const STORAGE_KEY = "onegrab_last_url";

export function renderAdd(container) {
  document.title = "Add notebooks — onegrab";
  clearElement(container);

  let initialUrl = "";
  try {
    initialUrl = localStorage.getItem(STORAGE_KEY) || "";
  } catch {
    // localStorage not accessible
  }

  const header = h("div", { class: "view-header" },
    h("h1", null, "Add notebooks"),
  );

  const urlInput = h("input", {
    type: "url",
    id: "url-input",
    "data-testid": "url-input",
    placeholder: "https://contoso.sharepoint.com/sites/Class-2026",
    value: initialUrl,
    required: true,
  });

  const recycleBinToggle = h("input", {
    type: "checkbox",
    id: "recycle-bin-toggle",
    "data-testid": "recycle-bin-toggle",
  });

  const findBtn = h("button", {
    type: "submit",
    id: "find-btn",
    "data-testid": "find-btn",
    class: "btn btn-primary",
  }, "Find notebooks");

  const noticeArea = h("div", null);
  const errorArea = h("div", null);
  const resultsArea = h("div", null);

  const form = h("form", {
    class: "add-form",
    onsubmit: async (e) => {
      e.preventDefault();
      await findNotebooks();
    },
  },
    h("div", { class: "form-group" },
      h("label", { for: "url-input", class: "form-label" }, "Link to a notebook or site"),
      urlInput,
      h("p", { class: "help-text" }, "A site link finds every notebook on it. A notebook folder link finds just that one."),
    ),
    h("div", { class: "form-group" },
      h("label", { class: "checkbox-label" },
        recycleBinToggle,
        " Include the recycle bin",
      ),
    ),
    h("div", null, findBtn),
    noticeArea,
    errorArea,
  );

  const addWrap = h("div", { class: "add-container" },
    form,
    resultsArea,
  );

  container.appendChild(header);
  container.appendChild(addWrap);

  async function findNotebooks() {
    const url = urlInput.value.trim();
    if (!url) {
      return;
    }

    try {
      localStorage.setItem(STORAGE_KEY, url);
    } catch {
      // ignore
    }

    clearElement(noticeArea);
    clearElement(errorArea);
    clearElement(resultsArea);

    findBtn.disabled = true;
    findBtn.textContent = "Searching…";

    try {
      const data = await postDiscover(url, recycleBinToggle.checked);
      const notebooks = data.notebooks || [];
      renderResults(url, notebooks);
    } catch (err) {
      if (err.code === "login_required" || err.status === 401) {
        showLoginHint(url);
      } else {
        errorArea.appendChild(
          h("div", { class: "error-text", "data-testid": "add-error" }, err.message || "Failed to find notebooks")
        );
      }
    } finally {
      findBtn.disabled = false;
      findBtn.textContent = "Find notebooks";
    }
  }

  function showLoginHint(url) {
    clearElement(noticeArea);

    const statusLine = h("div", { class: "login-status" });
    const loginBtn = h("button", {
      type: "button",
      "data-testid": "login-btn",
      class: "btn btn-secondary",
      onclick: async () => {
        loginBtn.disabled = true;
        loginBtn.textContent = "Opening sign-in…";
        statusLine.textContent = "A browser window is open. Sign in there; this page continues by itself.";

        try {
          const res = await postLogin(url);
          const jobId = res.job;

          const es = new EventSource(`/api/jobs/${jobId}/events`);
          es.onmessage = (event) => {
            try {
              const data = JSON.parse(event.data);
              if (data.message) {
                statusLine.textContent = data.message;
              }
            } catch {
              // ignore
            }
          };

          es.addEventListener("progress", (event) => {
            try {
              const data = JSON.parse(event.data);
              if (data.kind === "status" && data.message) {
                statusLine.textContent = data.message;
              } else if (data.kind === "done") {
                es.close();
                if (data.ok) {
                  clearElement(noticeArea);
                  findNotebooks();
                } else {
                  loginBtn.disabled = false;
                  loginBtn.textContent = "Sign in";
                  statusLine.textContent = "Sign in was cancelled or failed. Try again.";
                }
              }
            } catch {
              // ignore
            }
          });

          es.addEventListener("end", (event) => {
            es.close();
            try {
              const jobData = JSON.parse(event.data);
              if (jobData.status === "done") {
                clearElement(noticeArea);
                findNotebooks();
              } else {
                loginBtn.disabled = false;
                loginBtn.textContent = "Sign in";
                statusLine.textContent = jobData.error || "Sign in failed";
              }
            } catch {
              // ignore
            }
          });

          es.onerror = () => {
            es.close();
            loginBtn.disabled = false;
            loginBtn.textContent = "Sign in";
          };
        } catch (loginErr) {
          loginBtn.disabled = false;
          loginBtn.textContent = "Sign in";
          statusLine.textContent = loginErr.message || "Failed to start sign in";
        }
      },
    }, "Sign in");

    const hint = h("div", {
      class: "notice notice-warning",
      "data-testid": "login-hint",
    },
      h("span", null, "You are not signed in for this site."),
      loginBtn,
      statusLine,
    );

    noticeArea.appendChild(hint);
  }

  function renderResults(url, notebooks) {
    clearElement(resultsArea);

    if (notebooks.length === 0) {
      const emptyMsg = h("div", { class: "notice notice-warning", style: { marginTop: "20px" } },
        "No notebooks found at this link. Check that the link points to the site or notebook folder, and that you can open it in your browser."
      );
      resultsArea.appendChild(emptyMsg);
      return;
    }

    const checks = [];
    const listEl = h("div", { class: "nb-list", "data-testid": "nb-list" });

    const downloadBtn = h("button", {
      type: "button",
      "data-testid": "download-btn",
      class: "btn btn-primary",
      onclick: async () => {
        const selectedNames = [];
        for (const item of checks) {
          if (item.check.checked) {
            selectedNames.push(item.name);
          }
        }
        if (selectedNames.length === 0) {
          return;
        }

        downloadBtn.disabled = true;
        downloadBtn.textContent = "Starting download…";

        try {
          const res = await postSync(
            url,
            selectedNames,
            recycleBinToggle.checked,
            true,
          );
          window.location.hash = `#/sync/${res.job}`;
        } catch (err) {
          downloadBtn.disabled = false;
          updateDownloadCount();
          errorArea.appendChild(
            h("div", { class: "error-text", "data-testid": "add-error" }, err.message || "Failed to start download")
          );
        }
      },
    });

    function updateDownloadCount() {
      const selected = checks.filter((c) => c.check.checked).length;
      downloadBtn.disabled = selected === 0;
      if (selected === 1) {
        downloadBtn.textContent = "Download 1 notebook";
      } else {
        downloadBtn.textContent = `Download ${selected} notebooks`;
      }
    }

    for (const nb of notebooks) {
      const chk = h("input", {
        type: "checkbox",
        class: "nb-check",
        "data-testid": "nb-check",
        checked: true,
        onchange: updateDownloadCount,
      });

      checks.push({ name: nb.name, check: chk });

      const item = h("div", {
        class: "nb-item",
        "data-testid": "nb-item",
        "data-name": nb.name,
      },
        h("label", { class: "nb-label" },
          chk,
          h("span", { class: "nb-name" }, nb.name),
          h("span", { class: "nb-meta mono" },
            `${nb.sections} sections, ${formatBytes(nb.size)}`,
          ),
        ),
      );

      listEl.appendChild(item);
    }

    const selectAllBtn = h("button", {
      type: "button",
      class: "btn-link",
      onclick: () => {
        for (const c of checks) {
          c.check.checked = true;
        }
        updateDownloadCount();
      },
    }, "Select all");

    const selectNoneBtn = h("button", {
      type: "button",
      class: "btn-link",
      onclick: () => {
        for (const c of checks) {
          c.check.checked = false;
        }
        updateDownloadCount();
      },
    }, "Select none");

    const controls = h("div", { class: "list-controls" },
      h("div", { class: "list-toggles" },
        selectAllBtn,
        h("span", { style: { color: "var(--muted)", alignSelf: "center" } }, "/"),
        selectNoneBtn,
      ),
      downloadBtn,
    );

    updateDownloadCount();
    listEl.appendChild(controls);
    resultsArea.appendChild(listEl);
  }
}
