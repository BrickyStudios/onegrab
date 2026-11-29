/**
 * API client for onegrab.
 */

export class ApiError extends Error {
  constructor(status, code, message) {
    super(message || "API request failed");
    this.name = "ApiError";
    this.status = status;
    this.code = code || "internal";
  }
}

async function request(url, options = {}) {
  const headers = {
    Accept: "application/json",
    ...options.headers,
  };

  if (options.body && typeof options.body === "object" && !(options.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(options.body);
  }

  const res = await fetch(url, { ...options, headers });

  if (!res.ok) {
    let errData = null;
    try {
      errData = await res.json();
    } catch {
      errData = { error: "internal", message: res.statusText || "Request failed" };
    }
    throw new ApiError(res.status, errData.error, errData.message);
  }

  return res.json();
}

export function getState() {
  return request("/api/state");
}

export function getLibrary() {
  return request("/api/library");
}

export function getManifest(slug) {
  return request(`/api/notebooks/${encodeURIComponent(slug)}/manifest`);
}

export function searchNotes(q, slug = null, limit = 30) {
  const params = new URLSearchParams({ q: q || "", limit: String(limit) });
  if (slug) {
    params.set("slug", slug);
  }
  return request(`/api/search?${params.toString()}`);
}

export function postDiscover(url, recycleBin = false) {
  return request("/api/discover", {
    method: "POST",
    body: { url, recycle_bin: recycleBin },
  });
}

export function postLogin(url) {
  return request("/api/login", {
    method: "POST",
    body: { url },
  });
}

export function postSync(url, names = null, recycleBin = false, convert = true) {
  return request("/api/sync", {
    method: "POST",
    body: {
      url,
      names: names && names.length > 0 ? names : null,
      recycle_bin: recycleBin,
      convert,
    },
  });
}

export function getJob(jobId) {
  return request(`/api/jobs/${encodeURIComponent(jobId)}`);
}

export function cancelJob(jobId) {
  return request(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: "POST",
  });
}

export function getDates(slug) {
  return request(`/api/notebooks/${encodeURIComponent(slug)}/dates`);
}

export function putDates(slug, exams) {
  return request(`/api/notebooks/${encodeURIComponent(slug)}/dates`, {
    method: "PUT",
    body: { exams },
  });
}

export function postExport(slug, sections, target, formats = ["html", "md"]) {
  return request(`/api/notebooks/${encodeURIComponent(slug)}/export`, {
    method: "POST",
    body: { sections, target, formats },
  });
}

export function postOpenPath(path) {
  return request("/api/open-path", {
    method: "POST",
    body: { path },
  });
}

export function postPickFolder(start = null) {
  return request("/api/pick-folder", {
    method: "POST",
    body: { start },
  });
}
