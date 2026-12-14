// Studio UI. Uses StorageAdapter for all database access and LambdaClient
// for execution; no URLs, HTTP methods or headers appear here.
import { StorageAdapter, ConflictError, ApiError, NetworkError, AuthRequiredError } from "./storage-adapter.js";
import { AuthAdapter, AuthError } from "./auth-adapter.js";
import { LambdaClient, matches, describeOutcome } from "./lambda-client.js";

const $ = (id) => document.getElementById(id);
const auth = new AuthAdapter();
const db = new StorageAdapter(auth);
const lambda = new LambdaClient("/rpc");

// ---------- authentication ----------
// On 401 the page keeps every unsaved edit in memory, shows a sign-in dialog,
// and retries the action once the user has signed in again.
function reauthenticate() {
  return new Promise((resolve) => {
    const dlg = $("reauth");
    $("re-user").value = auth.user ? auth.user.username : ""; $("re-pass").value = ""; $("re-msg").hidden = true;
    $("reauth-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await auth.login($("re-user").value, $("re-pass").value);
        $("who").textContent = auth.user.username; dlg.close(); resolve();
      } catch (err) { $("re-msg").textContent = err.message; $("re-msg").hidden = false; }
    };
    if (!dlg.open) dlg.showModal();
  });
}
async function withAuth(fn) {
  try { return await fn(); }
  catch (e) {
    if (!(e instanceof AuthRequiredError)) throw e;
    await reauthenticate();
    return await fn();
  }
}
$("sign-out").onclick = async () => {
  if (state.dirty && !confirm("You have unsaved changes. Sign out anyway?")) return;
  state.dirty = false;
  try { await auth.logout(); } catch (e) { /* already signed out */ }
  location.href = "/signin";
};
$("change-pw").onclick = () => { $("pw-msg").hidden = true; $("pw-form").reset(); $("pwdialog").showModal(); };
$("pw-cancel").onclick = () => $("pwdialog").close();
$("pw-form").onsubmit = async (e) => {
  e.preventDefault();
  try {
    await withAuth(() => auth.changePassword($("pw-cur").value, $("pw-new").value));
    $("pwdialog").close(); $("p-status").textContent = "Password changed; other sessions were signed out.";
  } catch (err) { $("pw-msg").textContent = err.message; $("pw-msg").hidden = false; }
};

const state = { program: null, dirty: false, collection: null, editingCase: null };

// ---------- helpers ----------
function showError(e) {
  let msg = e.message;
  if (e instanceof NetworkError) msg = `${e.message}. Is the service running?`;
  else if (e instanceof AuthError) msg = e.message;
  else if (e instanceof ApiError) msg = `${e.message} (${e.code})`;
  $("error").textContent = msg; $("error").hidden = false;
}
function clearError() { $("error").hidden = true; }
async function guard(fn) { clearError(); try { await withAuth(fn); } catch (e) { if (!(e instanceof ConflictError)) showError(e); else throw e; } }
const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const expectedText = (x) => x.kind === "value" ? `value ${x.value}` : `${x.category} error`;

// ---------- programs ----------
function setDirty(d) {
  state.dirty = d; $("p-dirty").hidden = !d;
}
function fillProgram(p) {
  state.program = p;
  $("p-name").value = p ? p.name : ""; $("p-desc").value = p ? p.description : "";
  $("p-source").value = p ? p.source : "";
  $("p-rev").textContent = p ? `revision ${p.revision} · saved ${p.updated_at}` : "not saved yet";
  $("conflict").hidden = true; setDirty(false);
}
async function refreshPrograms() {
  const items = await db.listPrograms();
  const ul = $("program-list"); ul.innerHTML = "";
  for (const p of items) {
    const li = document.createElement("li");
    li.textContent = p.name; li.dataset.id = p.id;
    if (state.program && state.program.id === p.id) li.classList.add("active");
    li.onclick = () => openProgram(p.id);
    ul.appendChild(li);
  }
}
async function openProgram(id) {
  if (state.dirty && !confirm("Discard unsaved changes?")) return;
  await guard(async () => { fillProgram(await db.getProgram(id)); await refreshPrograms(); });
}
function programFields() {
  return { name: $("p-name").value, source: $("p-source").value, description: $("p-desc").value };
}
["p-name", "p-desc", "p-source"].forEach((id) => { $(id).oninput = () => setDirty(true); });

$("new-program").onclick = () => {
  if (state.dirty && !confirm("Discard unsaved changes?")) return;
  fillProgram(null); setDirty(true); $("p-name").focus();
};
$("save-program").onclick = async () => {
  clearError();
  try {
    // programFields() is read inside the retried call, so edits survive a re-login.
    const p = await withAuth(() => state.program
      ? db.updateProgram(state.program.id, state.program.revision, programFields())
      : db.createProgram(programFields()));
    fillProgram(p); $("p-status").textContent = "Saved."; await refreshPrograms();
  } catch (e) {
    if (e instanceof ConflictError) {
      $("conflict-msg").textContent =
        `Not saved: the server copy changed (now revision ${e.currentRevision}). Your edits are still here.`;
      $("conflict").hidden = false;
    } else showError(e);
  }
};
async function reloadServerCopy() {
  if (!state.program) return;
  await guard(async () => { fillProgram(await db.getProgram(state.program.id)); $("p-status").textContent = "Reloaded server copy."; });
}
$("reload-server").onclick = reloadServerCopy;
$("reload-program").onclick = () => {
  if (state.dirty && !confirm("Discard unsaved changes?")) return;
  reloadServerCopy();
};
$("delete-program").onclick = async () => {
  if (!state.program || !confirm(`Delete "${state.program.name}"?`)) return;
  try { await withAuth(() => db.deleteProgram(state.program.id, state.program.revision)); fillProgram(null); await refreshPrograms(); }
  catch (e) {
    if (e instanceof ConflictError) { $("conflict-msg").textContent = `Not deleted: server copy is at revision ${e.currentRevision}.`; $("conflict").hidden = false; }
    else showError(e);
  }
};
$("run-program").onclick = async () => {
  const o = await lambda.interpret($("p-source").value);
  $("p-output").textContent = o.status === "value" ? `${o.value} : ${o.type}` : `${describeOutcome(o)}${o.detail ? " — " + o.detail : ""}`;
};
window.addEventListener("beforeunload", (e) => { if (state.dirty) { e.preventDefault(); e.returnValue = ""; } });

// ---------- collections ----------
async function refreshCollections() {
  const items = await db.listCollections();
  const ul = $("collection-list"); ul.innerHTML = "";
  for (const c of items) {
    const li = document.createElement("li");
    li.textContent = `${c.name} (${c.cases.length})`; li.dataset.id = c.id;
    if (state.collection && state.collection.id === c.id) li.classList.add("active");
    li.onclick = () => openCollection(c.id);
    ul.appendChild(li);
  }
}
function renderCollection(c) {
  state.collection = c;
  const on = !!c;
  $("c-title").textContent = c ? c.name : "No collection open";
  $("c-rev").textContent = c ? `revision ${c.revision}` : "";
  ["reload-collection", "run-collection", "k-submit"].forEach((id) => { $(id).disabled = !on; });
  const tb = $("case-rows"); tb.innerHTML = "";
  (c ? c.cases : []).forEach((k, i) => {
    const tr = document.createElement("tr"); tr.dataset.caseId = k.id;
    tr.innerHTML = `<td>${i + 1}</td><td>${esc(k.name)}</td><td>${esc(expectedText(k.expected))}</td>
      <td><code>${esc(k.source)}</code></td>
      <td><button data-act="edit">Edit</button> <button data-act="del">Delete</button></td>`;
    tr.querySelector('[data-act="edit"]').onclick = () => editCase(k);
    tr.querySelector('[data-act="del"]').onclick = () => deleteCase(k);
    tb.appendChild(tr);
  });
}
async function collectionOp(fn) {
  clearError();
  try { renderCollection(await withAuth(fn)); await withAuth(refreshCollections); }
  catch (e) {
    if (e instanceof ConflictError) showError(new Error(
      `Collection changed on the server (now revision ${e.currentRevision}). Press Reload, then retry.`));
    else showError(e);
  }
}
async function openCollection(id) { await collectionOp(() => db.getCollection(id)); }
$("reload-collection").onclick = () => state.collection && openCollection(state.collection.id);
$("new-collection").onclick = () => collectionOp(async () => {
  const c = await db.createCollection({ name: $("c-new-name").value });
  $("c-new-name").value = ""; return c;
});
function caseFields() {
  const kind = $("k-kind").value;
  const expected = kind === "value" ? { kind: "value", value: $("k-value").value } : { kind: "error", category: kind };
  return { name: $("k-name").value, source: $("k-source").value, expected, description: $("k-desc").value };
}
function resetCaseForm() {
  state.editingCase = null; $("case-form").reset(); $("k-value").disabled = false;
  $("case-form-title").textContent = "Add case"; $("k-submit").textContent = "Add case"; $("k-cancel").hidden = true;
}
function editCase(k) {
  state.editingCase = k.id;
  $("k-name").value = k.name; $("k-source").value = k.source; $("k-desc").value = k.description;
  $("k-kind").value = k.expected.kind === "value" ? "value" : k.expected.category;
  $("k-value").value = k.expected.kind === "value" ? k.expected.value : ""; $("k-value").disabled = k.expected.kind !== "value";
  $("case-form-title").textContent = `Edit case "${k.name}"`; $("k-submit").textContent = "Save case"; $("k-cancel").hidden = false;
}
$("k-kind").onchange = () => { $("k-value").disabled = $("k-kind").value !== "value"; };
$("k-cancel").onclick = resetCaseForm;
$("case-form").onsubmit = (e) => {
  e.preventDefault();
  const c = state.collection; if (!c) return;
  const f = caseFields();
  collectionOp(async () => {
    const r = state.editingCase ? await db.updateCase(c.id, state.editingCase, c.revision, f)
                                : await db.addCase(c.id, c.revision, f);
    resetCaseForm(); return r;
  });
};
function deleteCase(k) {
  const c = state.collection;
  if (!confirm(`Delete case "${k.name}"?`)) return;
  collectionOp(() => db.deleteCase(c.id, k.id, c.revision));
}

// Run: snapshot (id, name, source, expected) first, so edits made while the
// run is in progress cannot change or mislabel any result.
$("run-collection").onclick = async () => {
  const c = state.collection; if (!c) return;
  const snapshot = c.cases.map((k) => ({ id: k.id, name: k.name, source: k.source, expected: { ...k.expected } }));
  const rows = $("result-rows"); rows.innerHTML = ""; $("results").hidden = false;
  let pass = 0;
  for (const k of snapshot) {
    let outcome;
    try { outcome = await lambda.interpret(k.source); }        // one failure never stops the run
    catch (e) { outcome = { status: "other", detail: String(e) }; }
    const ok = matches(k.expected, outcome); if (ok) pass++;
    const tr = document.createElement("tr"); tr.dataset.caseId = k.id;
    tr.title = `case ${k.id}\nsource: ${k.source}`;
    tr.innerHTML = `<td>${esc(k.name)}</td><td>${esc(expectedText(k.expected))}</td>
      <td>${esc(describeOutcome(outcome))}</td><td class="${ok ? "pass" : "fail"}">${ok ? "PASS" : "FAIL"}</td>`;
    rows.appendChild(tr);
  }
  const s = $("run-summary"); s.hidden = false;
  s.textContent = `${pass} / ${snapshot.length} passed${snapshot.length - pass ? `, ${snapshot.length - pass} failed` : ""}`;
  s.classList.toggle("has-fail", pass !== snapshot.length);
};

// ---------- start ----------
fillProgram(null);
(async () => {
  try {
    await auth.refreshCsrf();
    const user = await auth.me();
    if (!user) { location.href = "/signin"; return; }
    await auth.refreshCsrf();                    // session-bound CSRF token
    $("who").textContent = user.username;
    await guard(async () => { await refreshPrograms(); await refreshCollections(); });
  } catch (e) { showError(e); }
})();
window.__studio = { state, db, lambda, auth };
