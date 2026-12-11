"use strict";

const el = id => document.getElementById(id);
let claim = null;
let busy = false;
let origin = "typed";
let recording = null;

function say(message) {
  const status = document.querySelector("dialog[open] .dialog-message") || el("message");
  status.textContent = message;
}
for (const dialog of document.querySelectorAll("dialog")) {
  const status = node("p", "");
  status.className = "dialog-message";
  status.setAttribute("role", "status");
  dialog.querySelector(".dialog-head").after(status);
  dialog.querySelector("[data-close]").onclick = () => dialog.close();
  dialog.addEventListener("close", () => { status.textContent = ""; });
}
for (const button of document.querySelectorAll("[data-open]")) {
  button.onclick = () => {
    if (button.id === "end" && (el("turn").value.trim() || recording)) {
      say("Confirm or clear the statement before closing this call.");
      el("turn").focus();
      return;
    }
    el(button.dataset.open).showModal();
  };
}
function node(tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  return element;
}
function resetDraft() {
  stopMicCheck();
  cancelRecording();
  micStatus(micReady());
  el("mic").textContent = "Dictate";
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
  el("idle").hidden = Boolean(claim.active_call);
  el("options").hidden = !claim.active_call;
  el("end").hidden = !claim.active_call;
  el("call-state").textContent = claim.active_call ? "On call" : "Off call";
  el("call-state").classList.toggle("active", Boolean(claim.active_call));
  const attribute = field => claim.evidences.find(e => e.attributes.field === field)?.attributes.value;
  el("incident").textContent = [attribute("incident_date"), attribute("description")].filter(Boolean).join(" · ");
  const history = claim.call_history;
  const superseded = new Set(history.map(e => e.replaces));
  el("timeline").replaceChildren();
  const revision = el("replace").value;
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
  if ([...el("replace").options].some(option => option.value === revision)) el("replace").value = revision;
  el("revision-status").hidden = !el("replace").value;
  el("history-count").textContent = history.length;
  el("fact-count").textContent = claim.evidences.length;
  const handoff = history.filter(event => event.kind === "end").at(-1);
  el("last-handoff").hidden = !handoff;
  if (handoff) el("last-handoff").textContent = "Last handoff · " + handoff.owner + ": " + handoff.text;
  if (!history.length) el("timeline").append(node("li", "No prior calls."));
  const latest = claim.estimate_request_history.at(-1);
  el("request").textContent = latest ? latest.status[0].toUpperCase() + latest.status.slice(1) : "None outstanding";
  el("request-detail").textContent = latest ? "Estimate " + latest.status + " · " + latest.reason : "";
  el("asked").hidden = latest?.status !== "needed";
  el("upload").hidden = !["requested", "needed"].includes(latest?.status) ||
                        !claim.intake_issues.includes("No supported text estimate");
  el("issues").replaceChildren(...claim.intake_issues.map(issue => node("li", issue)));
  if (!claim.intake_issues.length) el("issues").append(node("li", "No open intake issues."));
  el("question").textContent = claim.suggestion?.text || "No follow-up question suggested.";
  el("citations").replaceChildren();
  for (const id of claim.suggestion?.citations || []) {
    const field = claim.evidences.find(e => e.evidence_id === id)?.attributes.field;
    const button = node("button", field ? field.replaceAll("_", " ") : id);
    button.setAttribute("aria-label", "View evidence: " + button.textContent);
    button.onclick = () => {
      el("evidence-dialog").showModal();
      el(id)?.focus();
    };
    el("citations").append(button);
  }
  el("facts").replaceChildren();
  for (const f of claim.evidences) {
    const title = node("dt", f.attributes.field.replaceAll("_", " "));
    title.id = f.evidence_id;
    title.tabIndex = -1;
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
el("lookup").onsubmit = e => {
  if (busy || ((el("turn").value || el("note").value || recording) &&
      !confirm("Discard the current statement or handoff draft?"))) {
    e.preventDefault();
    return;
  }
  el("reference").value = el("reference").value.trim();
};
el("start").onclick = () => {
  const id = crypto.randomUUID();
  return request(claim.claim_id, {kind:"start", event_id:id, call_id:id});
};
el("asked").onclick = () => request(claim.claim_id, {kind:"requested"});
el("turn").oninput = () => { if (origin !== "dictated") origin = "typed"; };
el("replace").onchange = () => {
  el("revision-status").hidden = !el("replace").value;
  el("options-dialog").close();
  el("turn").focus();
};
el("demo").onclick = () => {
  el("options-dialog").close();
  el("turn").value = claim.claim_id === "CLM-SYN-002" ? "The garage says it sent the estimate yesterday." : "The repair estimate is EUR 9800.";
  origin = "demo";
};
el("statement").onsubmit = async e => {
  e.preventDefault();
  if (recording) { say("Finish dictation before confirming."); return; }
  const saved = await request(claim.claim_id, {kind:"turn",event_id:crypto.randomUUID(),call_id:claim.active_call,
    text:el("turn").value.trim(),origin,replaces:el("replace").value});
  if (saved) { el("turn").value = ""; origin = "typed"; }
};
el("handoff").onsubmit = async e => {
  e.preventDefault();
  if (el("turn").value.trim() || recording) { say("Confirm or clear the statement before closing this call."); return; }
  if (await request(claim.claim_id, {kind:"end",event_id:crypto.randomUUID(),call_id:claim.active_call,
    text:el("note").value.trim(),owner:el("owner").value})) {
    el("end-dialog").close();
    resetDraft();
    el("start").focus();
  }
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
    if (claim?.claim_id === selected && await request(selected, {kind:"upload", name:file.name, content:btoa(binary)})) {
      el("file").value = "";
      say("Estimate attached. Review the updated intake issues.");
    }
  } catch (err) { say(err.message); }
};
const micStatus = message => { el("mic-status").textContent = message; };
const micReady = () => "For dictation, wait for “Speak now”.";
const permissionError = "Microphone access was denied. Allow it in this site's permissions and try again.";
let check = null;
function stopMicCheck() {
  if (check) {
    clearTimeout(check.timer);
    cancelAnimationFrame(check.frame);
    check.stream?.getTracks().forEach(track => track.stop());
    if (check.context) check.context.close().catch(() => {});
    check = null;
  }
  el("level").value = 0;
  el("mic-check").hidden = true;
  el("check-mic").textContent = "Check microphone";
}
el("check-mic").onclick = async () => {
  el("options-dialog").close();
  if (check) { stopMicCheck(); micStatus(micReady()); return; }
  if (recording) { micStatus("Finish dictation before checking the input."); return; }
  if (!navigator.mediaDevices?.getUserMedia || !window.AudioContext) {
    micStatus("Open the desk on localhost or HTTPS in a browser with microphone access."); return;
  }
  const state = {};
  check = state;
  el("check-mic").textContent = "Stop check";
  micStatus("Waiting for microphone access…");
  try {
    state.context = new AudioContext();
    await state.context.resume();
    if (check !== state) return;
    const stream = await navigator.mediaDevices.getUserMedia({audio:true});
    if (check !== state) { stream.getTracks().forEach(t => t.stop()); return; }
    state.stream = stream;
    const analyser = state.context.createAnalyser();
    state.context.createMediaStreamSource(stream).connect(analyser);
    const samples = new Float32Array(analyser.fftSize);
    let heard = false;
    el("mic-check").hidden = false;
    micStatus("Speak for five seconds. Checking " + (stream.getAudioTracks()[0].label || "default input") + "…");
    function measure() {
      if (check !== state) return;
      analyser.getFloatTimeDomainData(samples);
      const rms = Math.sqrt(samples.reduce((sum, x) => sum + x * x, 0) / samples.length);
      el("level").value = Math.min(1, rms * 6);
      heard ||= rms > 0.005;
      state.frame = requestAnimationFrame(measure);
    }
    measure();
    state.timer = setTimeout(() => {
      stopMicCheck();
      micStatus(heard ? "Microphone signal detected. You can now try Dictate." :
        "Microphone opened, but input stayed very quiet. Check your system input device, volume and mute switch.");
    }, 5000);
  } catch (e) {
    if (check !== state) return;
    stopMicCheck();
    micStatus(e.name === "NotAllowedError" ? permissionError :
      "Could not open the microphone (" + e.name + "). Check your system input device.");
  }
};
function releaseMicrophone(session) {
  session.stream?.getTracks().forEach(track => track.stop());
  if (session.context && session.context.state !== "closed") {
    session.context.close().catch(() => {});
  }
  session.context = null;
}
function cancelRecording() {
  if (recording) {
    releaseMicrophone(recording);
    recording.controller.abort();
    recording = null;
  }
  el("speech-language").disabled = false;
  el("mic").disabled = false;
  el("mic").setAttribute("aria-pressed", "false");
  el("mic").textContent = "Dictate";
}
async function finishClip(session, samples) {
  if (recording !== session) return;
  releaseMicrophone(session);
  el("mic").disabled = true;
  micStatus("Transcribing on the local desk…");
  try {
    const response = await fetch("/api/transcribe?" + new URLSearchParams({language: session.language}), {
      method: "POST", headers: {"Content-Type": "application/octet-stream"},
      body: samples, signal: session.controller.signal
    });
    const result = await response.json();
    if (recording !== session) return;
    if (!response.ok) throw Error(result.error || "Transcription failed.");
    el("turn").value = [el("turn").value, result.text].filter(Boolean).join(" ");
    origin = "dictated";
    micStatus("Review the words, especially names and amounts, then confirm.");
  } catch (e) {
    if (recording === session) micStatus(e.message);
  } finally {
    if (recording === session) cancelRecording();
  }
}
micStatus(micReady());
el("mic").onclick = async () => {
  if (recording) {
    el("mic").disabled = true;
    recording.processor.port.postMessage("finish");
    return;
  }
  stopMicCheck();
  if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) {
    micStatus("Open the desk on localhost or HTTPS in a browser with microphone recording support.");
    return;
  }
  const session = {controller: new AbortController(), language: el("speech-language").value};
  el("speech-language").disabled = true;
  recording = session;
  el("mic").disabled = true;
  micStatus("Opening microphone. Allow access if prompted.");
  try {
    session.context = new AudioContext({sampleRate: 16000});
    await session.context.resume();
    if (recording !== session) return;
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {echoCancellation: false, noiseSuppression: false, autoGainControl: false}
    });
    if (recording !== session) { stream.getTracks().forEach(t => t.stop()); return; }
    session.stream = stream;
    await session.context.audioWorklet.addModule("/recorder.js");
    if (recording !== session) return;
    const processor = new AudioWorkletNode(session.context, "statement-recorder", {
      channelCount: 1, channelCountMode: "explicit"
    });
    session.processor = processor;
    processor.port.onmessage = e => finishClip(session, e.data);
    const fail = () => {
      if (recording !== session) return;
      cancelRecording();
      micStatus("Microphone recording was interrupted. Check the input device and try again.");
    };
    processor.onprocessorerror = fail;
    stream.getAudioTracks()[0].onended = fail;
    session.context.createMediaStreamSource(stream).connect(processor);
    processor.connect(session.context.destination);
    el("mic").setAttribute("aria-pressed", "true");
    el("mic").textContent = "Finish dictation";
    el("mic").disabled = false;
    micStatus("Speak now. Click Finish dictation when done (30 seconds maximum).");
  } catch (e) {
    if (recording !== session) return;
    cancelRecording();
    micStatus(e.name === "NotAllowedError" ? permissionError :
      "Could not start recording (" + e.message + "). Try Check microphone.");
  }
};
window.addEventListener("pagehide", () => { stopMicCheck(); cancelRecording(); });
const params = new URLSearchParams(location.search);
const initialClaim = (params.get("claim") ?? params.get("id") ?? "CLM-SYN-001").trim();
el("reference").value = initialClaim;
request(initialClaim);
