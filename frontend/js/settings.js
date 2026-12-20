async function loadAISettings() {
  try {
    const [provData, usageData] = await Promise.all([
      API.get("/api/ai/providers"),
      API.get("/api/ai/usage?limit=25"),
    ]);

    document.getElementById("ai-providers-list").innerHTML = provData.providers.map((p) => `
      <div class="day-card" data-provider="${p.provider_name}">
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
          <div>
            <strong>${escapeHtml(p.display_name)}</strong>
            ${p.is_default ? '<span class="badge badge-success">DEFAULT</span>' : ""}
            <span class="badge">${p.has_api_key ? `Key: ${escapeHtml(p.masked_api_key)}` : "No API Key"}</span>
            ${p.last_health_status ? `<span class="badge">${escapeHtml(p.last_health_status)}</span>` : ""}
          </div>
          <div style="display:flex; gap:6px;">
            <button class="btn btn-outline btn-sm" onclick="testAIProvider('${p.provider_name}')">Test Connection</button>
            <button class="btn btn-primary btn-sm" onclick="saveAIProvider('${p.provider_name}', false)">Save</button>
            ${!p.is_default ? `<button class="btn btn-accent btn-sm" onclick="saveAIProvider('${p.provider_name}', true)">Set Default</button>` : ""}
          </div>
        </div>
        <div class="grid-3" style="margin-top:10px;">
          <div>
            <label>Enabled</label>
            <select class="p-enabled">
              <option value="true" ${p.is_enabled ? "selected" : ""}>Enabled</option>
              <option value="false" ${!p.is_enabled ? "selected" : ""}>Disabled</option>
            </select>
          </div>
          <div>
            <label>Default Model</label>
            <input class="p-model" value="${escapeHtml(p.default_model)}" />
          </div>
          <div style="grid-column: span 2;">
            <label>Other models to try, in order (comma separated)</label>
            <input class="p-models" value="${escapeHtml((p.available_models || []).filter((m) => m !== p.default_model).join(", "))}" placeholder="e.g. openai/gpt-4o, gemini/gemini-2.5-flash" />
          </div>
          <div>
            <label>Fallback Priority (lower = earlier)</label>
            <input class="p-priority" type="number" value="${p.fallback_priority}" />
          </div>
          <div>
            <label>Update API Key (stored encrypted)</label>
            <input class="p-key" type="password" placeholder="Enter new key to update..." />
          </div>
          ${p.provider_name === "omniroute" ? `
            <div>
              <label>OmniRoute Base URL</label>
              <input class="p-base" value="${escapeHtml(p.api_base_url || "")}" />
            </div>
          ` : ""}
        </div>
      </div>
    `).join("");

    document.getElementById("ai-usage-logs").innerHTML = usageData.logs.length
      ? `<table>
          <thead><tr><th>Time</th><th>Provider</th><th>Model</th><th>Op</th><th>Tokens</th><th>Latency</th><th>Status</th></tr></thead>
          <tbody>
            ${usageData.logs.map((l) => `
              <tr>
                <td>${escapeHtml((l.created_at || "").slice(0, 19))}</td>
                <td>${escapeHtml(l.provider_name)} ${l.fallback_used ? '<span class="badge badge-warning">fallback</span>' : ""}</td>
                <td>${escapeHtml(l.model)}</td>
                <td>${escapeHtml(l.operation)}</td>
                <td>${l.total_tokens}</td>
                <td>${l.latency_ms ?? "-"} ms</td>
                <td><span class="badge ${l.success ? "badge-success" : "badge-danger"}">${l.success ? "OK" : escapeHtml(l.error_type || "Error")}</span></td>
              </tr>
            `).join("")}
          </tbody>
        </table>`
      : "<p>No AI requests logged yet.</p>";
  } catch (err) {
    showToast(err.message, true);
  }
}

async function saveAIProvider(providerName, makeDefault) {
  const card = document.querySelector(`.day-card[data-provider="${providerName}"]`);
  const payload = {
    is_enabled: card.querySelector(".p-enabled").value === "true",
    default_model: card.querySelector(".p-model").value.trim(),
    fallback_priority: Number(card.querySelector(".p-priority").value || 10),
  };
  // The default model is tried first; these are the backups, tried in the order typed.
  const backups = card.querySelector(".p-models").value.split(",").map((m) => m.trim()).filter(Boolean);
  payload.available_models = [...new Set([payload.default_model, ...backups])];
  if (makeDefault) payload.is_default = true;
  const keyVal = card.querySelector(".p-key").value.trim();
  if (keyVal) payload.api_key = keyVal;
  const baseEl = card.querySelector(".p-base");
  if (baseEl) payload.api_base_url = baseEl.value.trim();

  try {
    await API.put(`/api/ai/providers/${providerName}`, payload);
    showToast(`Saved ${providerName} settings!`);
    await loadAISettings();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function testAIProvider(providerName) {
  try {
    const res = await API.post(`/api/ai/providers/${providerName}/test`);
    showToast(res.message, !res.ok);
    await loadAISettings();
  } catch (err) {
    showToast(err.message, true);
  }
}
