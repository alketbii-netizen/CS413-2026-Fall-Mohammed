// Authentication adapter: owns sign-in state and the CSRF token.
// The session itself is an HttpOnly cookie that this code can never read;
// the CSRF token lives only in this object's memory (never in storage/URLs).
export class AuthRequiredError extends Error {}
export class AuthError extends Error {
  constructor(status, code, message, details = {}) { super(message); this.status = status; this.code = code; this.details = details; }
}

export class AuthAdapter {
  constructor(base = "/api/v1", fetchImpl = (...a) => fetch(...a)) {
    this.base = base; this.fetch = fetchImpl; this.token = null; this.user = null;
  }
  async _call(method, path, body) {
    const headers = {};
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (method !== "GET") headers["X-CSRF-Token"] = this.token || "";
    let res;
    try {
      res = await this.fetch(this.base + path, {
        method, headers, credentials: "same-origin",
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch (e) { throw new AuthError(0, "network", "Cannot reach the server. Check your connection."); }
    let data = null;
    try { data = await res.json(); } catch (e) { /* empty */ }
    if (!res.ok) {
      const err = (data && data.error) || { code: "unknown", message: `HTTP ${res.status}` };
      if (res.status === 401 && err.code === "authentication_required") throw new AuthRequiredError(err.message);
      const e = new AuthError(res.status, err.code, err.message, err);
      if (res.status === 429) e.message = `${err.message} (about ${err.retry_after || "a few"} seconds)`;
      throw e;
    }
    return data;
  }
  async refreshCsrf() {
    const d = await this._call("GET", "/auth/csrf");
    this.token = d.csrf_token; return d.authenticated;
  }
  csrfHeader() { return this.token || ""; }
  async me() {
    try { this.user = (await this._call("GET", "/auth/me")).user; }
    catch (e) { if (e instanceof AuthRequiredError) this.user = null; else throw e; }
    return this.user;
  }
  async register(username, password) {
    await this.refreshCsrf();
    return this._call("POST", "/auth/register", { username, password });
  }
  async login(username, password) {
    await this.refreshCsrf();
    const d = await this._call("POST", "/auth/login", { username, password });
    this.token = d.csrf_token; this.user = d.user; return d.user;
  }
  async logout() {
    try { await this._call("POST", "/auth/logout"); } finally { this.user = null; this.token = null; }
  }
  async changePassword(current_password, new_password) {
    const d = await this._call("PUT", "/auth/password", { current_password, new_password });
    this.token = d.csrf_token; return d;
  }
}
