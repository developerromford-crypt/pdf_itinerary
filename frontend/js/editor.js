let CURRENT_ITINERARY = null;

async function openItineraryInEditor(itineraryId, versionNum = null) {
  try {
    const url = versionNum
      ? `/api/itineraries/${itineraryId}?version=${versionNum}`
      : `/api/itineraries/${itineraryId}`;
    const data = await API.get(url);
    CURRENT_ITINERARY = data;
    window.APP_STATE.activeItineraryId = data.id;
    switchView("editor");
    renderEditor();
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderEditor() {
  if (!CURRENT_ITINERARY) return;
  document.getElementById("editor-empty").style.display = "none";
  document.getElementById("editor-workspace").style.display = "block";

  const it = CURRENT_ITINERARY;
  const ver = it.active_version;

  document.getElementById("ed-header-title").textContent = it.title;
  document.getElementById("ed-status-badge").textContent = it.status;
  document.getElementById("ed-region-badge").textContent = it.region;

  const verSelect = document.getElementById("ed-version-select");
  verSelect.innerHTML = it.versions_summary
    .map((v) => `<option value="${v.version_number}" ${v.version_number === ver.version_number ? "selected" : ""}>v${v.version_number} – ${escapeHtml(v.change_summary)}${v.is_approved ? " (Approved)" : ""}</option>`)
    .join("");

  const warnings = ver.validation_warnings || [];
  document.getElementById("ed-warnings-box").innerHTML = warnings.length
    ? warnings.map((w) => `<div class="badge badge-warning" style="display:block; margin-bottom:4px; border-radius:6px; padding:6px 10px;">[${escapeHtml(w.code)}] ${escapeHtml(w.message)}</div>`).join("")
    : `<span class="badge badge-success">Validation Passed – No Consistency Warnings</span>`;

  document.getElementById("ed-title").value = it.title || "";
  document.getElementById("ed-country").value = it.destination_country || "";
  document.getElementById("ed-cities").value = it.destination_cities || "";
  document.getElementById("ed-days-count").value = it.num_days || 1;
  document.getElementById("ed-nights-count").value = it.num_nights || 0;
  document.getElementById("ed-inclusions").value = (ver.inclusions || []).join("\n");
  document.getElementById("ed-exclusions").value = (ver.exclusions || []).join("\n");
  document.getElementById("ed-important-info").value = ver.important_info || "";
  document.getElementById("ed-internal-notes").value = ver.internal_notes || "";

  renderDaysEditor(ver.days || []);
}

function renderDaysEditor(days) {
  const container = document.getElementById("ed-days-container");
  container.innerHTML = days.map((d, idx) => `
    <div class="day-card" data-day-idx="${idx}">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
        <strong>Day ${idx + 1}</strong>
        <div style="display:flex; gap:6px; flex-wrap:wrap;">
          <button type="button" class="btn btn-outline btn-sm" onclick="moveDay(${idx}, -1)">↑</button>
          <button type="button" class="btn btn-outline btn-sm" onclick="moveDay(${idx}, 1)">↓</button>
          <button type="button" class="btn btn-accent btn-sm" onclick="aiRegenerateDay(${idx + 1})">AI Regenerate Day</button>
          <button type="button" class="btn btn-danger btn-sm" onclick="removeDay(${idx})">Remove</button>
        </div>
      </div>
      <div class="grid-3">
        <div><label>Day Title</label><input class="d-title" value="${escapeHtml(d.title)}" /></div>
        <div><label>Route Summary</label><input class="d-route" value="${escapeHtml(d.route_summary || "")}" /></div>
        <div><label>Driving Hours</label><input class="d-drive" type="number" step="0.5" value="${d.driving_hours ?? ""}" /></div>
        <div><label>Hotel Name</label><input class="d-hotel" value="${escapeHtml(d.hotel_name || "To be confirmed.")}" /></div>
        <div><label>Meals</label><input class="d-meals" value="${escapeHtml(d.meals || "")}" /></div>
        <div><label>Transport Mode</label><input class="d-transport" value="${escapeHtml(d.transport_mode || "")}" /></div>
      </div>
      <div style="margin-top:8px;">
        <label>Day Summary</label>
        <textarea class="d-summary">${escapeHtml(d.summary || "")}</textarea>
      </div>
      <div style="margin-top:8px;">
        <label>Activities (one per line: Time | Title | Description)</label>
        <textarea class="d-activities">${(d.activities || []).map((a) => `${a.time_of_day || "Morning"} | ${a.title} | ${a.description || ""}`).join("\n")}</textarea>
      </div>
    </div>
  `).join("");
}

function collectEditorPayload() {
  const ver = CURRENT_ITINERARY.active_version;
  const dayCards = Array.from(document.querySelectorAll("#ed-days-container .day-card"));
  const days = dayCards.map((card, idx) => {
    const actLines = card.querySelector(".d-activities").value.split("\n").map((l) => l.trim()).filter(Boolean);
    const activities = actLines.map((line, aIdx) => {
      const parts = line.split("|").map((p) => p.trim());
      return {
        sort_order: aIdx + 1,
        time_of_day: parts[0] || "Morning",
        title: parts[1] || parts[0] || "Sightseeing",
        description: parts[2] || "",
        booking_status: "To be confirmed.",
      };
    });
    const driveVal = card.querySelector(".d-drive").value;
    return {
      day_number: idx + 1,
      title: card.querySelector(".d-title").value,
      route_summary: card.querySelector(".d-route").value,
      driving_hours: driveVal !== "" ? Number(driveVal) : null,
      hotel_name: card.querySelector(".d-hotel").value || "To be confirmed.",
      meals: card.querySelector(".d-meals").value,
      transport_mode: card.querySelector(".d-transport").value,
      summary: card.querySelector(".d-summary").value,
      activities,
    };
  });

  return {
    change_summary: document.getElementById("ed-change-summary").value || "Manual edit",
    created_by: "staff",
    title: document.getElementById("ed-title").value,
    destination_country: document.getElementById("ed-country").value,
    destination_cities: document.getElementById("ed-cities").value,
    num_days: Number(document.getElementById("ed-days-count").value || days.length),
    num_nights: Number(document.getElementById("ed-nights-count").value || Math.max(0, days.length - 1)),
    inclusions: document.getElementById("ed-inclusions").value.split("\n").map((s) => s.trim()).filter(Boolean),
    exclusions: document.getElementById("ed-exclusions").value.split("\n").map((s) => s.trim()).filter(Boolean),
    important_info: document.getElementById("ed-important-info").value,
    internal_notes: document.getElementById("ed-internal-notes").value,
    days,
    accommodations: ver.accommodations || [],
    transportations: ver.transportations || [],
  };
}

function moveDay(idx, delta) {
  const payload = collectEditorPayload();
  const target = idx + delta;
  if (target < 0 || target >= payload.days.length) return;
  const [moved] = payload.days.splice(idx, 1);
  payload.days.splice(target, 0, moved);
  renderDaysEditor(payload.days);
}

function removeDay(idx) {
  const payload = collectEditorPayload();
  payload.days.splice(idx, 1);
  renderDaysEditor(payload.days);
}

async function aiRegenerateDay(dayNumber) {
  const instructions = prompt(`Instructions for regenerating Day ${dayNumber}:`);
  if (!instructions) return;
  try {
    const updated = await API.post(`/api/itineraries/${CURRENT_ITINERARY.id}/regenerate-day`, {
      day_number: dayNumber,
      instructions,
    });
    CURRENT_ITINERARY = updated;
    renderEditor();
    showToast(`Day ${dayNumber} regenerated as a new version!`);
  } catch (err) {
    showToast(err.message, true);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("ed-version-select").addEventListener("change", (e) => {
    if (CURRENT_ITINERARY) openItineraryInEditor(CURRENT_ITINERARY.id, Number(e.target.value));
  });

  document.getElementById("ed-add-day-btn").addEventListener("click", () => {
    if (!CURRENT_ITINERARY) return;
    const payload = collectEditorPayload();
    payload.days.push({
      day_number: payload.days.length + 1,
      title: `Day ${payload.days.length + 1}`,
      hotel_name: "To be confirmed.",
      meals: "Breakfast",
      summary: "",
      activities: [],
    });
    renderDaysEditor(payload.days);
  });

  document.getElementById("ed-save-version-btn").addEventListener("click", async () => {
    if (!CURRENT_ITINERARY) return;
    try {
      const payload = collectEditorPayload();
      const updated = await API.post(`/api/itineraries/${CURRENT_ITINERARY.id}/versions`, payload);
      CURRENT_ITINERARY = updated;
      renderEditor();
      showToast(`Saved as version v${updated.current_version_number}!`);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  document.getElementById("ed-approve-btn").addEventListener("click", async () => {
    if (!CURRENT_ITINERARY) return;
    try {
      const updated = await API.post(`/api/itineraries/${CURRENT_ITINERARY.id}/approve`);
      CURRENT_ITINERARY = updated;
      renderEditor();
      showToast("Itinerary approved for PDF generation!");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  document.getElementById("ed-open-chat-btn").addEventListener("click", () => {
    if (CURRENT_ITINERARY) openItineraryInChatbot(CURRENT_ITINERARY.id);
  });

  document.getElementById("ed-generate-pdf-btn").addEventListener("click", async () => {
    if (!CURRENT_ITINERARY) return;
    const tpl = document.getElementById("ed-pdf-template").value || null;
    const choice = await askPhotoSource({ destination: CURRENT_ITINERARY.destination_country || "", days: CURRENT_ITINERARY.num_days || 0 });
    if (!choice) return;
    try {
      const res = await API.post(`/api/itineraries/${CURRENT_ITINERARY.id}/pdf`, {
        version_number: CURRENT_ITINERARY.active_version.version_number,
        template_override: tpl,
        ...photoChoiceBody(choice),
      });
      document.getElementById("ed-pdf-links").innerHTML = `
        <a class="btn btn-outline btn-sm" href="${res.preview_url}" target="_blank">Preview PDF</a>
        <a class="btn btn-accent btn-sm" href="${res.download_url}">Download (${escapeHtml(res.filename)})</a>
      `;
      showToast("PDF generated!");
    } catch (err) {
      showToast(err.message, true);
    }
  });
});
