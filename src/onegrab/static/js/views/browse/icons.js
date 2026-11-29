/**
 * Inline SVG icons for the notebook browse pane.
 */

const SVG_NS = "http://www.w3.org/2000/svg";

function svgEl(tag, attrs = null, ...children) {
  const el = document.createElementNS(SVG_NS, tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v !== null && v !== undefined) {
        el.setAttribute(k, String(v));
      }
    }
  }
  for (const child of children) {
    if (child) {
      el.appendChild(child);
    }
  }
  return el;
}

function railSvg(...children) {
  return svgEl("svg", {
    width: 20,
    height: 20,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "1.75",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": "true",
    focusable: "false",
  }, ...children);
}

export function booksIcon() {
  return railSvg(
    svgEl("rect", { x: 3.5, y: 5, width: 4, height: 14, rx: "0.75" }),
    svgEl("rect", { x: 9.5, y: 4, width: 4, height: 15, rx: "0.75" }),
    svgEl("path", { d: "M15.5 5.8l3.6-.8 2.4 13.2-3.6.8z" }),
  );
}

export function searchIcon() {
  return railSvg(
    svgEl("circle", { cx: 10.5, cy: 10.5, r: 6.25 }),
    svgEl("path", { d: "M15.2 15.2L20 20" }),
  );
}

export function exportIcon() {
  return railSvg(
    svgEl("path", { d: "M12 4v11" }),
    svgEl("path", { d: "M7.5 11.25L12 15.75l4.5-4.5" }),
    svgEl("path", { d: "M5 19.5h14" }),
  );
}

export function pagesNavIcon() {
  return railSvg(
    svgEl("path", { d: "M8 6h12M8 12h12M8 18h12" }),
    svgEl("path", { d: "M4.5 6h.01M4.5 12h.01M4.5 18h.01" }),
  );
}

export function chevronRightIcon() {
  return svgEl("svg", {
    class: "tree-chevron",
    width: 12,
    height: 12,
    viewBox: "0 0 12 12",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "1.6",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": "true",
    focusable: "false",
  }, svgEl("path", { d: "M4.25 2.5L7.75 6l-3.5 3.5" }));
}

export function chevronDownIcon() {
  return svgEl("svg", {
    class: "nb-switch-chevron",
    width: 12,
    height: 12,
    viewBox: "0 0 12 12",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "1.6",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": "true",
    focusable: "false",
  }, svgEl("path", { d: "M2.5 4.25L6 7.75l3.5-3.5" }));
}

export function checkIcon() {
  return svgEl("svg", {
    class: "nb-switch-check",
    width: 14,
    height: 14,
    viewBox: "0 0 16 16",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "2",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": "true",
    focusable: "false",
  }, svgEl("path", { d: "M3.5 8.5l3 3 6-6.5" }));
}
