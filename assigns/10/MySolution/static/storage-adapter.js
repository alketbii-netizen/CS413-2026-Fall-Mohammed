// Storage adapter: the ONLY module that knows REST routes, HTTP methods,
// JSON bodies and ETag/If-Match. UI code calls these methods and catches
// the typed errors below.
import { AuthRequiredError } from "./auth-adapter.js";
export { AuthRequiredError };
export class NetworkError extends Error {}
export class ApiError extends Error {
  constructor(status, code, message, details = {}) {
    super(message); this.status = status; this.code = code; this.details = details;
  }
}
export class ConflictError extends ApiError {
  constructor(message, currentRevision) {
    super(409, "revision_conflict", message, { current_revision: currentRevision });
    this.currentRevision = currentRevision;
  }
}

export class StorageAdapter {
  constructor(auth, base = "/api/v1", fetchImpl = (...a) => fetch(...a)) {
    this.auth = auth; this.base = base; this.fetch = fetchImpl;
  }
  async _send(method, path, { body, revision } = {}) {
    const headers = {};
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (revision !== undefined) headers["If-Match"] = `"${revision}"`;
    if (method !== "GET") headers["X-CSRF-Token"] = this.auth.csrfHeader();
    let res;
    try {
      res = await this.fetch(this.base + path, {
        method, headers, credentials: "same-origin",
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch (e) { throw new NetworkError("Cannot reach the database service"); }
    if (res.status === 204) return null;
    let data = null;
    try { data = await res.json(); } catch (e) { /* non-JSON */ }
    if (!res.ok) {
      const err = (data && data.error) || { code: "unknown", message: `HTTP ${res.status}` };
      if (res.status === 401) throw new AuthRequiredError(err.message);
      if (err.code === "revision_conflict") throw new ConflictError(err.message, err.current_revision);
      if (res.status === 403) throw new ApiError(403, err.code, "Request was blocked (security check). Reload the page and try again.", err);
      if (res.status === 429) throw new ApiError(429, err.code, "Too many attempts. Wait a moment and try again.", err);
      throw new ApiError(res.status, err.code, err.message, err);
    }
    return data;
  }
  async _listAll(kind) {
    const out = []; let cursor = null;
    do {
      const q = new URLSearchParams({ limit: "100" });
      if (cursor) q.set("cursor", cursor);
      const page = await this._send("GET", `/${kind}?${q}`);
      out.push(...page.items); cursor = page.next_cursor;
    } while (cursor);
    return out;
  }
  health() { return this._send("GET", "/health"); }
  // programs
  listPrograms() { return this._listAll("programs"); }
  async getProgram(id) { return (await this._send("GET", `/programs/${encodeURIComponent(id)}`)).program; }
  async createProgram(f) { return (await this._send("POST", "/programs", { body: f })).program; }
  async updateProgram(id, revision, f) {
    return (await this._send("PUT", `/programs/${encodeURIComponent(id)}`, { body: f, revision })).program;
  }
  deleteProgram(id, revision) { return this._send("DELETE", `/programs/${encodeURIComponent(id)}`, { revision }); }
  // collections
  listCollections() { return this._listAll("collections"); }
  async getCollection(id) { return (await this._send("GET", `/collections/${encodeURIComponent(id)}`)).collection; }
  async createCollection(f) { return (await this._send("POST", "/collections", { body: f })).collection; }
  async updateCollection(id, revision, f) {
    return (await this._send("PUT", `/collections/${encodeURIComponent(id)}`, { body: f, revision })).collection;
  }
  deleteCollection(id, revision) {
    return this._send("DELETE", `/collections/${encodeURIComponent(id)}`, { revision });
  }
  async addCase(cid, revision, f) {
    return (await this._send("POST", `/collections/${encodeURIComponent(cid)}/cases`, { body: f, revision })).collection;
  }
  async updateCase(cid, caseId, revision, f) {
    return (await this._send("PUT", `/collections/${encodeURIComponent(cid)}/cases/${encodeURIComponent(caseId)}`,
      { body: f, revision })).collection;
  }
  async deleteCase(cid, caseId, revision) {
    return (await this._send("DELETE", `/collections/${encodeURIComponent(cid)}/cases/${encodeURIComponent(caseId)}`,
      { revision })).collection;
  }
}
