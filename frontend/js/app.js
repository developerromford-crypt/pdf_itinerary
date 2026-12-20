window.APP_STATE = {
  activeItineraryId: null,
  activeThreadId: null,
};

function switchView(viewName) {
  document.querySelectorAll(".view-section").forEach((s) => s.classList.remove("active"));
  document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
  const target = document.getElementById(`view-${viewName}`);
  const btn = document.querySelector(`.nav-btn[data-view="${viewName}"]`);
  if (target) target.classList.add("active");
  if (btn) btn.classList.add("active");

  if (viewName === "dashboard") loadDashboard();
  if (viewName === "library") loadLibrary();
  if (viewName === "images") loadImageDatabase();
  if (viewName === "ai-settings") loadAISettings();
  if (viewName === "chatbot") loadChatThreads();
}

async function loadDashboard() {
  try {
    const [itinData, aiData, dbData] = await Promise.all([
      API.get("/api/itineraries"),
      API.get("/api/ai/providers"),
      API.get("/api/status/database"),
    ]);

    const def = aiData.providers.find((p) => p.is_default) || aiData.providers[0];
    document.getElementById("dash-ai-status").innerHTML = def
      ? `<strong>${escapeHtml(def.display_name)}</strong> (${escapeHtml(def.default_model)})<br/><span class="badge ${def.has_api_key ? "badge-success" : "badge-warning"}">${def.has_api_key ? "API key saved" : "No API key"}</span>`
      : "No providers configured";

    document.getElementById("dash-db-status").innerHTML = `
      <strong>Neon PostgreSQL</strong>
      <br/><span class="badge ${dbData.connected ? "badge-success" : "badge-danger"}">${dbData.connected ? "Connected" : "Not connected"}</span>
      <div style="margin-top:6px; font-size:0.85rem; color:var(--muted);">${escapeHtml(dbData.host || "")}</div>
    `;

    const recent = itinData.items.slice(0, 8);
    if (!recent.length) {
      document.getElementById("dash-recent-list").innerHTML = "<p>No itineraries yet. Create one with the AI Chatbot.</p>";
      return;
    }
    document.getElementById("dash-recent-list").innerHTML = `
      <table>
        <thead><tr><th>Title</th><th>Destination</th><th>Duration</th><th>Status</th><th>Version</th><th>Action</th></tr></thead>
        <tbody>
          ${recent.map((r) => `
            <tr>
              <td>${escapeHtml(r.title)}</td>
              <td>${escapeHtml(r.destination_country)} <span class="badge">${escapeHtml(r.region)}</span></td>
              <td>${r.num_days}D / ${r.num_nights}N</td>
              <td><span class="badge">${escapeHtml(r.status)}</span></td>
              <td>v${r.current_version_number}</td>
              <td><button class="btn btn-outline btn-sm" onclick="openItineraryInEditor(${r.id})">Open</button></td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    `;
  } catch (err) {
    showToast(err.message, true);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  loadDashboard();
});
