"use strict";

const el = id => document.getElementById(id);
const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
let claim = null;
let busy = false;
let origin = "typed";
let recognizer = null;

function say(message) { el("message").textContent = message; }
function node(tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  return element;
}
function resetDraft() {
  recognizer?.abort();
  recognizer = null;
  el("turn").value = "";
  el("note").value = "";
  el("owner").selectedIndex = 0;
  el("file").value = "";
  origin = "typed";
}

function render() {
  el("workspace").hidden = !claim;
  if (!claim) return;
  el("claim").textContent = claim.claim_id;
  el("start").hidden = Boolean(claim.active_call);
  el("during").hidden = !claim.active_call;
  const history = claim.call_history;
  const superseded = new Set(history.map(e => e.replaces));
  el("timeline").replaceChildren();
  el("replace").replaceChildren(new Option("New statement", ""));
  for (const e of history) {
    let summary = "Call opened";
    if (e.kind === "turn") {
      summary = "Caller (" + e.origin + "): " + e.text;
      if (superseded.has(e.event_id)) summary += " [superseded]";
      else if (e.call_id === claim.active_call) {
        el("replace").add(new Option("Correct: " + e.text, e.event_id));
      }
    }
    if (e.kind === "end") summary = "Handoff to " + e.owner + ": " + e.text;
    const item = node("li", summary);
    item.append(node("small", e.recorded_at + " UTC"));
    el("timeline").append(item);
  }
  if (!history.length) el("timeline").append(node("li", "No prior calls."));
  const latest = claim.estimate_request_history.at(-1);
  el("request").textContent = latest ? latest.status + " · " + latest.reason : "No outstanding request.";
  el("asked").hidden = latest?.status !== "needed";
  el("upload").hidden = !["requested", "needed"].includes(latest?.status) ||
                        !claim.intake_issues.includes("No supported text estimate");
  el("issues").replaceChildren(...claim.intake_issues.map(issue => node("li", issue)));
  el("question").replaceChildren();
  if (claim.suggestion) {
    el("question").append(node("strong", "Suggested question"), node("p", claim.suggestion.text));
    for (const id of claim.suggestion.citations) {
      const link = node("a", id + " "); link.href = "#" + id; el("question").append(link);
    }
  }
  el("facts").replaceChildren();
  for (const f of claim.evidences) {
    const title = node("dt", f.attributes.field.replaceAll("_", " "));
    title.id = f.evidence_id;
    const value = f.attributes.currency === "EUR" ? (f.attributes.value / 100).toLocaleString("en", {style:"currency",currency:"EUR"}) : String(f.attributes.value);
    const detail = node("dd", value);
    detail.append(node("small", f.source_ref));
    const inspect = node("button", "View source");
    inspect.type = "button";
    const panel = node("pre", "");
    panel.hidden = true;
    const query = new URLSearchParams({id:claim.claim_id, evidence:f.evidence_id, revision:claim.snapshot_hash});
    inspect.onclick = async () => {
      if (!panel.hidden) { panel.hidden = true; inspect.textContent = "View source"; return; }
      inspect.disabled = true;
      try {
        const response = await fetch("/api/source?" + query);
        const result = await response.json();
        if (!response.ok) throw Error(result.error || "Source unavailable");
        panel.textContent = result.excerpt;
        panel.hidden = false;
        inspect.textContent = "Hide source";
      } catch (err) { say(err.message); }
      finally { inspect.disabled = false; }
    };
    detail.append(inspect, panel);
    el("facts").append(title, detail);
  }
}

async function request(id, action) {
  if (busy) return false;
  busy = true; el("workspace").inert = true; el("lookup").inert = true; say("");
  try {
    const options = action ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(action)} : {};
    const response = await fetch("/api/claim?id=" + encodeURIComponent(id), options);
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "Request failed");
    claim = result; render();
    return true;
  } catch (e) { say(e.message); return false; }
  finally { busy = false; el("workspace").inert = false; el("lookup").inert = false; }
}
el("lookup").onsubmit = async e => {
  e.preventDefault();
  if (busy) return;
  if ((el("turn").value || el("note").value) && !confirm("Discard unsaved draft?")) return;
  resetDraft(); claim = null; render();
  await request(el("reference").value.trim());
};
el("start").onclick = () => {
  const id = crypto.randomUUID();
  return request(claim.claim_id, {kind:"start", event_id:id, call_id:id});
};
el("asked").onclick = () => request(claim.claim_id, {kind:"requested"});
el("turn").oninput = () => { if (origin !== "dictated") origin = "typed"; };
el("demo").onclick = () => {
  el("turn").value = claim.claim_id === "CLM-SYN-002" ? "The garage says it sent the estimate yesterday." : "The repair estimate is EUR 9800.";
  origin = "demo";
};
el("statement").onsubmit = async e => {
  e.preventDefault();
  if (recognizer) { say("Finish dictation before confirming."); return; }
  const saved = await request(claim.claim_id, {kind:"turn",event_id:crypto.randomUUID(),call_id:claim.active_call,
    text:el("turn").value.trim(),origin,replaces:el("replace").value});
  if (saved) { el("turn").value = ""; origin = "typed"; }
};
el("handoff").onsubmit = async e => {
  e.preventDefault();
  if (el("turn").value.trim() || recognizer) { say("Confirm or clear the statement before closing this call."); return; }
  if (await request(claim.claim_id, {kind:"end",event_id:crypto.randomUUID(),call_id:claim.active_call,
    text:el("note").value.trim(),owner:el("owner").value})) resetDraft();
};
el("upload").onsubmit = async e => {
  e.preventDefault();
  if (busy || !claim) return;
  const selected = claim.claim_id;
  const file = el("file").files[0];
  if (!file || file.size > 2**21) { say("Choose a file up to 2 MiB."); return; }
  try {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = "";
    for (const byte of bytes) binary += String.fromCharCode(byte);
    if (claim?.claim_id === selected) await request(selected, {kind:"upload", name:file.name, content:btoa(binary)});
  } catch (err) { say(err.message); }
};
el("mic").disabled = !Speech;
el("mic").title = Speech ? "Use browser speech recognition for a synthetic call" : "Dictation is unavailable in this browser. Type or load a sample.";
el("mic").onclick = () => {
  if (recognizer) { recognizer.stop(); return; }
  const session = new Speech();
  recognizer = session;
  session.lang = "en-US";
  session.onresult = e => {
    if (recognizer !== session) return;
    el("turn").value = [el("turn").value, e.results[0][0].transcript].filter(Boolean).join(" ");
    origin = "dictated";
  };
  session.onerror = e => say("Dictation: " + e.error + ". Type or load a sample statement.");
  session.onend = () => {
    if (recognizer === session) recognizer = null;
    el("mic").textContent = "Dictate";
  };
  try { session.start(); el("mic").textContent = "Finish dictation"; }
  catch (e) { recognizer = null; say(e.message); }
};
request(el("reference").value);
