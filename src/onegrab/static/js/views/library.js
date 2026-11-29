/**
 * Library view (#/).
 */

import { getLibrary, postSync } from "../api.js";
import { clearElement, formatBytes, formatRelativeTime, h, hueForName } from "../dom.js";

export async function renderLibrary(container) {
  document.title = "Library — onegrab";
  clearElement(container);

  const header = h("div", { class: "view-header" },
    h("h1", null, "Library"),
  );
  const content = h("div", null,
    h("div", { class: "loading-text" }, "Loading…"),
  );

  container.appendChild(header);
  container.appendChild(content);

  async function loadData() {
    clearElement(content);
    content.appendChild(h("div", { class: "loading-text" }, "Loading…"));

    try {
      const data = await getLibrary();
      const notebooks = data.notebooks || [];
      clearElement(content);

      if (notebooks.length === 0) {
        const empty = h("div", {
          class: "library-empty",
          "data-testid": "library-empty",
        },
          h("h2", null, "No notebooks yet"),
          h("p", null, "Paste a SharePoint or OneDrive link and onegrab downloads every section, page, image and attachment."),
          h("a", { href: "#/add", class: "btn btn-primary" }, "Add notebooks"),
        );
        content.appendChild(empty);
        return;
      }

      const grid = h("div", { class: "library-grid" });

      for (const nb of notebooks) {
        const hue = hueForName(nb.name);
        const spine = h("div", {
          class: "card-spine",
          style: { backgroundColor: `oklch(0.74 0.13 ${hue})` },
        },
          h("div", { class: "spine-notch" }),
          h("div", { class: "spine-notch" }),
          h("div", { class: "spine-notch" }),
        );

        const card = h("div", {
          class: "nb-card",
          "data-testid": "nb-card",
          "data-slug": nb.slug,
          style: { "--tab": `oklch(0.74 0.13 ${hue})` },
        },
          spine,
          h("div", { class: "card-title" }, nb.name),
          h("div", { class: "card-meta" },
            h("span", { class: "mono tabular-nums" }, String(nb.sections)),
            " sections, ",
            h("span", { class: "mono tabular-nums" }, String(nb.pages)),
            " pages, ",
            h("span", { class: "mono tabular-nums" }, formatBytes(nb.size)),
          ),
          h("div", {
            class: "card-synced",
            title: nb.last_sync || "never",
          }, `Last synced ${formatRelativeTime(nb.last_sync)}`),
          h("div", { class: "card-actions" },
            h("a", { href: `#/nb/${nb.slug}`, class: "btn btn-primary" }, "Open"),
            h("a", {
              href: `#/nb/${nb.slug}/export`,
              class: "btn btn-secondary",
              "data-testid": "card-export-btn",
            }, "Export"),
            h("button", {
              type: "button",
              class: "btn btn-secondary",
              "data-testid": "sync-now-btn",
              onclick: async (e) => {
                const btn = e.currentTarget;
                btn.disabled = true;
                btn.textContent = "Starting…";
                try {
                  const res = await postSync(nb.url, [nb.name], false, true);
                  window.location.hash = `#/sync/${res.job}`;
                } catch (err) {
                  btn.disabled = false;
                  btn.textContent = "Sync now";
                  alert(err.message || "Failed to start sync");
                }
              },
            }, "Sync now"),
          ),
        );

        grid.appendChild(card);
      }

      content.appendChild(grid);
    } catch (err) {
      clearElement(content);
      const errBox = h("div", { class: "error-container" },
        h("div", { class: "error-text" }, err.message || "Failed to load library"),
        h("button", {
          type: "button",
          class: "btn btn-secondary",
          style: { marginTop: "12px" },
          onclick: loadData,
        }, "Try again"),
      );
      content.appendChild(errBox);
    }
  }

  await loadData();
}
