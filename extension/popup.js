const API = "http://127.0.0.1:8000";
const form = document.querySelector("#research-form");
const ticker = document.querySelector("#ticker");
const submit = document.querySelector("#submit");
const status = document.querySelector("#status");
const trace = document.querySelector("#trace");
const report = document.querySelector("#report");
const reportSection = document.querySelector("#report-section");

function safeText(value) { return document.createTextNode(value ?? ""); }
function eventCard(item) {
  const card = document.createElement("article");
  card.className = `event ${item.kind === "tool_call" ? "call" : item.kind === "tool_result" ? "result" : item.kind.includes("error") ? "error" : ""}`;
  const title = document.createElement("strong");
  const messages = { status: "Start", model_response: `Model response (full history carried: ${item.history_messages} messages)`, agent_update: "Agent update", tool_call: `Tool call: ${item.name}`, tool_result: `Tool result: ${item.name}`, tool_error: `Tool error: ${item.name}`, error: "Error" };
  title.textContent = messages[item.kind] || item.kind;
  card.append(title);
  if (item.message) card.append(safeText(item.message));
  if (item.arguments || item.result) {
    const details = document.createElement("pre");
    details.textContent = JSON.stringify(item.arguments || item.result, null, 2);
    card.append(details);
  }
  return card;
}

function linkifyReport(text) {
  report.replaceChildren();
  const urlPattern = /(https?:\/\/[^\s)\]]+)/g;
  text.split(urlPattern).forEach((part) => {
    if (part.match(/^https?:\/\//)) {
      const a = document.createElement("a"); a.href = part; a.target = "_blank"; a.rel = "noreferrer"; a.textContent = part;
      report.append(a);
    } else report.append(safeText(part));
  });
}

async function checkHealth() {
  try { const response = await fetch(`${API}/health`); if (!response.ok) throw new Error(); status.textContent = "Python server: ready"; }
  catch { status.textContent = "Python server: not running (start uvicorn on port 8000)"; status.classList.add("error"); }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const symbol = ticker.value.trim().toUpperCase();
  if (!symbol) return;
  submit.disabled = true; reportSection.hidden = true; trace.replaceChildren();
  status.classList.remove("error"); status.textContent = `Researching ${symbol}; this can take up to a minute…`;
  try {
    const response = await fetch(`${API}/research`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ticker: symbol }) });
    const data = await response.json();
    (data.trace || []).forEach((item) => { if (item.kind !== "final") trace.append(eventCard(item)); });
    if (data.answer) { linkifyReport(data.answer); reportSection.hidden = false; status.textContent = "Research complete."; }
    else { status.textContent = "Research stopped — inspect the trace for the helpful error."; status.classList.add("error"); }
  } catch (error) {
    status.textContent = "Could not reach the Python server. Start it, then try again."; status.classList.add("error");
  } finally { submit.disabled = false; }
});

checkHealth();
