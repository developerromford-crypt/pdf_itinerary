// Itinerary Library: region folders (Africa, Asia, Central Asia, Europe, Far East, Other).
// Every itinerary is filed automatically by its destination when it is saved (e.g. a Swiss trip goes to Europe).
const LIBRARY = { region: null };

function regionLabel(region) {
  return String(region || "OTHER")
    .toLowerCase()
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function shortDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

function libraryFilters() {
  const params = new URLSearchParams();
  const q = document.getElementById("lib-q").value.trim();
  const country = document.getElementById("lib-country").value.trim();
  const travelDate = document.getElementById("lib-travel-date").value;
  const days = document.getElementById("lib-days").value;
  if (q) params.set("q", q);
  if (country) params.set("country", country);
  if (travelDate) params.set("travel_date", travelDate);
  if (days) params.set("num_days", days);
  return params;
}

function renderBreadcrumb(text) {
  const crumb = document.getElementById("lib-crumb");
  if (!LIBRARY.region && !text) {
    crumb.innerHTML = "";
    return;
  }
  crumb.innerHTML = `
    <button class="lib-crumb-link" data-lib-home>${icon("library", 14)}Library</button>
    <span class="lib-crumb-sep">›</span>
    <strong>${escapeHtml(text || regionLabel(LIBRARY.region))}</strong>
  `;
}

async function loadLibrary() {
  const params = libraryFilters();
  const searching = [...params.keys()].length > 0;
  if (LIBRARY.region) return loadFolder(LIBRARY.region);
  if (searching) return loadItineraryList(params, "Search results (all folders)");
  return loadFolders();
}

async function loadFolders() {
  const container = document.getElementById("lib-results");
  renderBreadcrumb("");
  try {
    const data = await API.get("/api/itineraries/folders");
    container.innerHTML = `
      <div class="lib-folders">
        ${data.folders.map((f) => `
          <button class="lib-folder" data-region="${escapeHtml(f.region)}">
            <span class="lib-folder-icon">${icon("folder", 22)}</span>
            <span class="lib-folder-text">
              <span class="lib-folder-name">${escapeHtml(f.region)}</span>
              <span class="lib-folder-meta">${f.count} ${f.count === 1 ? "itinerary" : "itineraries"}${f.updated_at ? ` · Modified ${escapeHtml(shortDate(f.updated_at))}` : ""}</span>
            </span>
          </button>
        `).join("")}
      </div>
    `;
  } catch (err) {
    container.innerHTML = "<p>Could not load the library.</p>";
    showToast(err.message, true);
  }
}

async function loadFolder(region) {
  const params = libraryFilters();
  params.set("region", region);
  return loadItineraryList(params, regionLabel(region));
}

async function loadItineraryList(params, heading) {
  const container = document.getElementById("lib-results");
  renderBreadcrumb(heading);
  try {
    const data = await API.get(`/api/itineraries?${params.toString()}`);
    if (!data.items.length) {
      container.innerHTML = `<p class="lib-empty">${LIBRARY.region
        ? `No itineraries in ${escapeHtml(regionLabel(LIBRARY.region))} yet${[...params.keys()].length > 1 ? " that match the search" : ""}. Itineraries are filed here automatically when a ${escapeHtml(regionLabel(LIBRARY.region))} trip is saved.`
        : "No matching itineraries found."}</p>`;
      return;
    }
    container.innerHTML = `
      <table>
        <thead>
          <tr><th>Title</th><th>Destination</th><th>Dates</th><th>Duration</th><th>Status</th><th>Actions</th></tr>
        </thead>
        <tbody>
          ${data.items.map((r) => `
            <tr>
              <td><strong>${escapeHtml(r.title)}</strong><br/><small>v${r.current_version_number} · Modified ${escapeHtml(shortDate(r.updated_at))}</small></td>
              <td>${escapeHtml(r.destination_country)}${LIBRARY.region ? "" : ` <span class="badge">${escapeHtml(r.region)}</span>`}</td>
              <td>${escapeHtml(r.arrival_date || "Flexible")}</td>
              <td>${r.num_days}D / ${r.num_nights}N</td>
              <td><span class="badge">${escapeHtml(r.status)}</span></td>
              <td>
                <button class="btn btn-primary btn-sm" onclick="openItineraryInEditor(${r.id})">Edit / PDF</button>
                <button class="btn btn-outline btn-sm" onclick="openItineraryInChatbot(${r.id})">Chat</button>
                <button class="btn btn-outline btn-sm btn-danger-outline" data-delete-id="${r.id}" data-title="${escapeHtml(r.title)}" title="Delete this itinerary">${icon("trash", 14)}Delete</button>
              </td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    `;
  } catch (err) {
    showToast(err.message, true);
  }
}

function openFolder(region) {
  LIBRARY.region = region;
  loadFolder(region);
}

function libraryHome() {
  LIBRARY.region = null;
  ["lib-q", "lib-country", "lib-travel-date", "lib-days"].forEach((id) => {
    document.getElementById(id).value = "";
  });
  loadFolders();
}

async function deleteItinerary(id, title) {
  const ok = confirm(
    `Delete "${title}" permanently?\n\nAll its versions and saved PDFs are removed and this cannot be undone.\n` +
    "Chats made from it are kept, so you can still make a new PDF from the chat."
  );
  if (!ok) return;
  try {
    await API.delete(`/api/itineraries/${id}`);
    showToast("Itinerary deleted.");
    if (window.APP_STATE.activeItineraryId === id) {
      window.APP_STATE.activeItineraryId = null;
      document.getElementById("editor-workspace").style.display = "none";
      document.getElementById("editor-empty").style.display = "block";
    }
    await loadLibrary();
  } catch (err) {
    showToast(err.message, true);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("lib-search-btn").addEventListener("click", loadLibrary);
  ["lib-q", "lib-country"].forEach((id) =>
    document.getElementById(id).addEventListener("keydown", (e) => {
      if (e.key === "Enter") loadLibrary();
    })
  );
  document.getElementById("lib-crumb").addEventListener("click", (e) => {
    if (e.target.closest("[data-lib-home]")) libraryHome();
  });
  document.getElementById("lib-results").addEventListener("click", (e) => {
    const folder = e.target.closest("[data-region]");
    if (folder) return openFolder(folder.dataset.region);
    const btn = e.target.closest("[data-delete-id]");
    if (btn) deleteItinerary(Number(btn.dataset.deleteId), btn.dataset.title);
  });
});
