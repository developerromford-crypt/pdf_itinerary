// Image Database: region folders (Europe, Asia, Africa...) -> countries -> pictures.
// Staff add pictures by uploading files or pasting links (Google Images links included; the server downloads and saves them).
// The same browser is used inside the PDF flow: choosing "Manually" opens it in "pick" mode.

const IMG_PAGE = 60;

function imgRegionLabel(region) {
  return typeof regionLabel === "function" ? regionLabel(region) : region;
}

async function imgErrorText(res) {
  const body = await res.json().catch(() => null);
  if (body && body.detail) return typeof body.detail === "string" ? body.detail : "That picture could not be saved.";
  if (res.status === 413) return "That picture is too large to send. Try a smaller one.";
  return `The server could not save it (error ${res.status}).`;
}

// Large phone/camera photos are shrunk in the browser first (keeps every upload small and quick).
async function shrinkForUpload(file) {
  const okType = /^image\/(jpeg|png|webp)$/.test(file.type);
  if (okType && file.size <= 1200000) return file;
  try {
    const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, 2000 / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bmp.width * scale));
    canvas.height = Math.max(1, Math.round(bmp.height * scale));
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(bmp, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.88));
    if (!blob) return file;
    return new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" });
  } catch (err) {
    return file; // e.g. a format the browser cannot draw: the server tries it as it is
  }
}

async function uploadPicture(file, country, place) {
  const small = await shrinkForUpload(file);
  if (small.size > 4200000) return { ok: false, text: "too large (over 4 MB). Please use a smaller picture." };
  const form = new FormData();
  form.append("file", small, small.name);
  form.append("country", country);
  form.append("place", place);
  try {
    const res = await fetch("/api/images/upload", { method: "POST", body: form });
    if (!res.ok) return { ok: false, text: await imgErrorText(res) };
    return { ok: true, data: await res.json() };
  } catch (err) {
    return { ok: false, text: "the connection dropped. Please try again." };
  }
}

async function addPictureLink(url, country, place) {
  try {
    const res = await fetch("/api/images/from-link", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, country, place }),
    });
    if (!res.ok) return { ok: false, text: await imgErrorText(res) };
    return { ok: true, data: await res.json() };
  } catch (err) {
    return { ok: false, text: "the connection dropped. Please try again." };
  }
}

function createImageBrowser(root, opts = {}) {
  const picking = opts.mode === "pick";
  const selection = opts.selection || null; // pick mode: { has(id), toggle(meta), order(id) }
  const st = { tree: null, region: null, country: null, q: "", items: [], total: 0, countryFilter: "" };
  const $ = (sel) => root.querySelector(sel);

  root.innerHTML = `
    ${picking ? "" : addPanelHtml()}
    <div class="imgdb-toolbar">
      <input data-q placeholder="Search pictures by place or country (e.g. Hallstatt)" />
      <button class="btn btn-primary btn-sm" data-search>Search</button>
    </div>
    <div class="lib-crumb" data-crumb></div>
    <div data-body>Loading...</div>
  `;

  function addPanelHtml() {
    return `
      <div class="card imgdb-add">
        <h3>Add pictures</h3>
        <div class="imgdb-add-grid">
          <div><label>Country (the picture is filed in its region folder)</label><select data-add-country></select></div>
          <div><label>Place name (optional, shown under the picture in the PDF)</label><input data-add-place placeholder="e.g. Hallstatt" /></div>
        </div>
        <div class="imgdb-drop" data-drop>
          ${icon("upload", 22)}
          <span>Drag pictures here, or</span>
          <button class="btn btn-accent btn-sm" data-choose>Choose pictures</button>
          <input type="file" data-files accept="image/*" multiple hidden />
        </div>
        <label style="margin-top:12px;">Or paste picture links, one per line (Google Images, websites, Google Drive)</label>
        <textarea data-links rows="3" placeholder="https://..."></textarea>
        <div class="imgdb-tip">Google Images: click the picture, right-click it, choose <strong>Copy image address</strong>, paste it here. The picture is downloaded and saved in the database automatically.</div>
        <div style="margin-top:8px;"><button class="btn btn-primary" data-add-links>Download &amp; save links</button></div>
        <div class="imgdb-log" data-log></div>
      </div>`;
  }

  // ---- data ----
  async function loadTree() {
    st.tree = (await API.get("/api/images/folders")).folders;
    fillCountrySelect();
  }

  function fillCountrySelect() {
    const select = $("[data-add-country]");
    if (!select) return;
    const keep = select.value;
    select.innerHTML =
      `<option value="">Choose a country...</option>` +
      st.tree.map((f) => `<optgroup label="${escapeHtml(imgRegionLabel(f.region))}">${f.countries
        .map((c) => `<option value="${escapeHtml(c.country)}">${escapeHtml(c.country)}${c.count ? ` (${c.count})` : ""}</option>`).join("")}</optgroup>`).join("");
    select.value = st.country || keep || "";
  }

  async function loadItems(reset) {
    if (reset) st.items = [];
    const params = new URLSearchParams({ limit: IMG_PAGE, offset: st.items.length });
    if (st.country) params.set("country", st.country);
    else if (st.region) params.set("region", st.region);
    if (st.q) params.set("q", st.q);
    const data = await API.get(`/api/images?${params}`);
    st.items = st.items.concat(data.items);
    st.total = data.total;
  }

  // ---- rendering ----
  function crumb() {
    const parts = [`<button class="lib-crumb-link" data-go-root>${icon("folder", 14)}Image Database</button>`];
    if (st.region) {
      parts.push(st.country
        ? `<button class="lib-crumb-link" data-go-region="${escapeHtml(st.region)}">${escapeHtml(imgRegionLabel(st.region))}</button>`
        : `<strong>${escapeHtml(imgRegionLabel(st.region))}</strong>`);
    }
    if (st.country) parts.push(`<strong>${escapeHtml(st.country)}</strong>`);
    if (st.q) parts.push(`<strong>Results for "${escapeHtml(st.q)}"</strong>`);
    $("[data-crumb]").innerHTML = st.region || st.q
      ? parts.join('<span class="lib-crumb-sep">›</span>')
      : "";
  }

  function renderFolders() {
    $("[data-body]").innerHTML = `
      <div class="lib-folders">
        ${st.tree.map((f) => `
          <button class="lib-folder" data-region="${escapeHtml(f.region)}">
            <span class="lib-folder-icon">${icon("folder", 22)}</span>
            <span class="lib-folder-text">
              <span class="lib-folder-name">${escapeHtml(f.region)}</span>
              <span class="lib-folder-meta">${f.count} ${f.count === 1 ? "picture" : "pictures"} · ${f.countries.length} countries</span>
            </span>
          </button>`).join("")}
      </div>`;
  }

  function renderCountries() {
    const folder = st.tree.find((f) => f.region === st.region);
    const filter = st.countryFilter.toLowerCase();
    const list = folder.countries.filter((c) => !filter || c.country.toLowerCase().includes(filter));
    $("[data-body]").innerHTML = `
      <div class="imgdb-filter"><input data-country-filter placeholder="Find a country in ${escapeHtml(imgRegionLabel(st.region))}" value="${escapeHtml(st.countryFilter)}" /></div>
      <div class="imgdb-countries">
        ${list.map((c) => `
          <button class="imgdb-country ${c.count ? "has-images" : ""}" data-country="${escapeHtml(c.country)}">
            <span class="imgdb-country-name">${escapeHtml(c.country)}</span>
            <span class="imgdb-country-count">${c.count ? `${c.count} ${c.count === 1 ? "picture" : "pictures"}` : "empty"}</span>
          </button>`).join("") || `<p class="lib-empty">No country matches.</p>`}
      </div>`;
    const input = $("[data-country-filter]");
    if (input && st.countryFilter) {
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    }
  }

  function cardHtml(img) {
    const place = img.place || "";
    if (picking) {
      return `
        <button class="imgdb-card imgdb-pick" data-pick="${img.id}" title="${escapeHtml(place || img.country)}">
          <img loading="lazy" src="${img.thumb_url}" alt="${escapeHtml(place || img.country)}" />
          <span class="imgdb-mark" data-mark="${img.id}"></span>
          <span class="imgdb-cap"><b>${escapeHtml(place || "No place name")}</b><small>${escapeHtml(img.country)}</small></span>
        </button>`;
    }
    return `
      <figure class="imgdb-card" data-id="${img.id}">
        <a href="${img.file_url}" target="_blank" rel="noopener" title="Open full size"><img loading="lazy" src="${img.thumb_url}" alt="${escapeHtml(place || img.country)}" /></a>
        <figcaption>
          <span class="imgdb-cap"><b>${escapeHtml(place || "No place name")}</b><small>${escapeHtml(img.country)} · ${img.width}×${img.height}</small></span>
          <span class="imgdb-actions">
            <button class="btn btn-outline btn-sm" data-rename="${img.id}" title="Change the place name">${icon("edit", 13)}</button>
            <button class="btn btn-outline btn-sm btn-danger-outline" data-delete="${img.id}" title="Delete this picture">${icon("trash", 13)}</button>
          </span>
        </figcaption>
      </figure>`;
  }

  function renderImages() {
    const where = st.country ? ` in ${escapeHtml(st.country)}` : "";
    const empty = st.q
      ? "No pictures match that search."
      : picking
        ? `No pictures in ${escapeHtml(st.country || "this folder")} yet. Add some in the Image Database (Itinerary Library &rsaquo; Image Database).`
        : `No pictures${where} yet. Use "Add pictures" above: upload files or paste links.`;
    $("[data-body]").innerHTML = st.items.length
      ? `<div class="imgdb-count">${st.total} ${st.total === 1 ? "picture" : "pictures"}${where}</div>
         <div class="imgdb-grid">${st.items.map(cardHtml).join("")}</div>
         ${st.items.length < st.total ? `<div class="imgdb-more"><button class="btn btn-outline" data-more>Load more</button></div>` : ""}`
      : `<p class="lib-empty">${empty}</p>`;
    marks();
  }

  function marks() {
    if (!picking) return;
    root.querySelectorAll("[data-pick]").forEach((el) => {
      const n = selection.order(Number(el.dataset.pick));
      el.classList.toggle("selected", n > 0);
      el.querySelector("[data-mark]").textContent = n > 0 ? String(n) : "";
    });
  }

  async function render() {
    crumb();
    const toolbarInput = $("[data-q]");
    if (toolbarInput !== document.activeElement) toolbarInput.value = st.q;
    try {
      if (!st.region && !st.q) return renderFolders();
      if (st.region && !st.country && !st.q) return renderCountries();
      await loadItems(true);
      renderImages();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  // ---- navigation ----
  function go(region, country) {
    st.region = region || null;
    st.country = country || null;
    st.q = "";
    st.countryFilter = "";
    const select = $("[data-add-country]");
    if (select && country) select.value = country;
    return render();
  }

  async function refresh() {
    await loadTree();
    return render();
  }

  // ---- adding pictures ----
  function log(line, cls = "") {
    const box = $("[data-log]");
    box.insertAdjacentHTML("afterbegin", `<div class="imgdb-log-line ${cls}">${line}</div>`);
  }

  function countryAndPlace() {
    const country = $("[data-add-country]").value;
    if (!country) {
      showToast("Choose the country first: the picture is filed under it.", true);
      return null;
    }
    return { country, place: $("[data-add-place]").value.trim() };
  }

  function logResult(name, r) {
    if (!r.ok) return log(`${icon("close", 13)} <b>${escapeHtml(name)}</b>: ${escapeHtml(r.text)}`, "bad");
    const img = r.data.image;
    if (r.data.duplicate) return log(`${icon("check", 13)} <b>${escapeHtml(name)}</b>: already in ${escapeHtml(img.country)}, not added twice.`, "warn");
    const small = r.data.low_resolution ? " This is a small picture and may look blurry in a PDF." : "";
    log(`${icon("check", 13)} <b>${escapeHtml(name)}</b>: saved in ${escapeHtml(img.region)} › ${escapeHtml(img.country)}.${small}`, small ? "warn" : "ok");
  }

  async function addFiles(files) {
    const target = countryAndPlace();
    if (!target || !files.length) return;
    let saved = 0;
    for (const [i, file] of [...files].entries()) {
      log(`Saving ${i + 1} of ${files.length}: ${escapeHtml(file.name)}...`);
      const r = await uploadPicture(file, target.country, target.place);
      $("[data-log]").firstElementChild.remove();
      logResult(file.name, r);
      if (r.ok && !r.data.duplicate) saved += 1;
    }
    await afterAdd(saved);
  }

  async function addLinks() {
    const target = countryAndPlace();
    if (!target) return;
    const links = $("[data-links]").value.split(/\s*\n\s*/).map((l) => l.trim()).filter(Boolean);
    if (!links.length) return showToast("Paste at least one link.", true);
    const btn = $("[data-add-links]");
    btn.disabled = true;
    let saved = 0;
    const failed = [];
    for (const [i, link] of links.entries()) {
      const label = link.length > 60 ? link.slice(0, 57) + "..." : link;
      log(`Downloading ${i + 1} of ${links.length}: ${escapeHtml(label)}...`);
      const r = await addPictureLink(link, target.country, target.place);
      $("[data-log]").firstElementChild.remove();
      logResult(label, r);
      if (r.ok && !r.data.duplicate) saved += 1;
      if (!r.ok) failed.push(link);
    }
    $("[data-links]").value = failed.join("\n"); // only the links that failed stay, to retry or fix
    btn.disabled = false;
    await afterAdd(saved);
  }

  async function afterAdd(saved) {
    $("[data-add-place]").value = ""; // the next batch is usually another place
    if (saved) showToast(`${saved} ${saved === 1 ? "picture" : "pictures"} saved.`);
    await loadTree();
    if (st.region || st.q) await render();
    else renderFolders();
  }

  // ---- events ----
  root.addEventListener("click", async (e) => {
    const t = e.target;
    if (t.closest("[data-go-root]")) return go(null, null);
    const reg = t.closest("[data-go-region]");
    if (reg) return go(reg.dataset.goRegion, null);
    const folder = t.closest("[data-region]");
    if (folder) return go(folder.dataset.region, null);
    const country = t.closest("[data-country]");
    if (country) return go(st.region, country.dataset.country);
    if (t.closest("[data-search]")) {
      st.q = $("[data-q]").value.trim();
      return render();
    }
    if (t.closest("[data-more]")) {
      try {
        await loadItems(false);
        renderImages();
      } catch (err) {
        showToast(err.message, true);
      }
      return;
    }
    const pick = t.closest("[data-pick]");
    if (pick) {
      const meta = st.items.find((i) => i.id === Number(pick.dataset.pick));
      if (meta) selection.toggle(meta);
      return marks();
    }
    if (t.closest("[data-choose]")) return $("[data-files]").click();
    if (t.closest("[data-add-links]")) return addLinks();
    const rename = t.closest("[data-rename]");
    if (rename) {
      const id = Number(rename.dataset.rename);
      const img = st.items.find((i) => i.id === id);
      const place = prompt("Place name for this picture:", img ? img.place : "");
      if (place === null) return;
      try {
        await API.patch(`/api/images/${id}`, { place });
        await render();
      } catch (err) {
        showToast(err.message, true);
      }
      return;
    }
    const del = t.closest("[data-delete]");
    if (del) {
      if (!confirm("Delete this picture from the Image Database?\n\nPDFs already made keep it, but it can no longer be chosen for new ones.")) return;
      try {
        await API.delete(`/api/images/${del.dataset.delete}`);
        showToast("Picture deleted.");
        await refresh();
      } catch (err) {
        showToast(err.message, true);
      }
    }
  });

  root.addEventListener("input", (e) => {
    if (e.target.matches("[data-country-filter]")) {
      st.countryFilter = e.target.value;
      renderCountries();
    }
  });
  root.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches("[data-q]")) {
      st.q = e.target.value.trim();
      render();
    }
  });
  root.addEventListener("change", (e) => {
    if (e.target.matches("[data-files]")) {
      addFiles(e.target.files).finally(() => (e.target.value = ""));
    }
    if (e.target.matches("[data-add-country]") && e.target.value) {
      const found = st.tree.find((f) => f.countries.some((c) => c.country === e.target.value));
      if (found && !st.q && (st.country || st.region)) go(found.region, e.target.value);
    }
  });
  const drop = $("[data-drop]");
  if (drop) {
    ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
    drop.addEventListener("drop", (e) => addFiles([...e.dataTransfer.files].filter((f) => f.type.startsWith("image/") || !f.type)));
  }

  return {
    async load() {
      try {
        await loadTree();
        await render();
      } catch (err) {
        $("[data-body]").innerHTML = "<p>Could not load the Image Database.</p>";
        showToast(err.message, true);
      }
    },
    go,
    refresh,
    marks,
  };
}

// ---- the Image Database screen (Itinerary Library > Image Database) ----
let IMAGE_DB = null;

function loadImageDatabase() {
  if (!IMAGE_DB) IMAGE_DB = createImageBrowser(document.getElementById("imgdb-root"), { mode: "manage" });
  return IMAGE_DB.load();
}

// ---- PDF photo choice: 1. Automatic (AI)  2. Manually, from the Image Database ----
function modalShell(inner, wide = false) {
  const el = document.createElement("div");
  el.className = "modal-backdrop";
  el.innerHTML = `<div class="modal ${wide ? "modal-wide" : ""}" role="dialog" aria-modal="true">${inner}</div>`;
  document.body.appendChild(el);
  return el;
}

/** Ask how the PDF photos should be chosen. Resolves {mode:"auto"} | {mode:"manual", imageIds:[...]} | null (cancelled). */
function askPhotoSource({ destination = "", days = 0 } = {}) {
  return new Promise((resolve) => {
    const el = modalShell(`
      <h3 style="margin-top:0;">How should the PDF photos be chosen?</h3>
      <div class="photo-options">
        <button class="photo-option" data-choice="auto">
          <span class="photo-option-icon">${icon("refresh", 22)}</span>
          <b>1. Automatic photos (AI)</b>
          <span>The system finds photos of the places in this itinerary by itself.</span>
        </button>
        <button class="photo-option" data-choice="manual">
          <span class="photo-option-icon">${icon("image", 22)}</span>
          <b>2. Manually</b>
          <span>You pick the pictures from the Image Database (Europe, Asia, Africa...). Only the pictures you choose go in the PDF.</span>
        </button>
      </div>
      <div style="text-align:right; margin-top:12px;"><button class="btn btn-outline btn-sm" data-cancel>Cancel</button></div>`);
    const close = (value) => { el.remove(); resolve(value); };
    el.addEventListener("click", async (e) => {
      if (e.target.closest("[data-cancel]")) return close(null);
      const choice = e.target.closest("[data-choice]");
      if (!choice) return;
      if (choice.dataset.choice === "auto") return close({ mode: "auto" });
      el.remove();
      resolve(await pickImagesForPdf(destination, days));
    });
  });
}

/** Full-screen picker: choose pictures across several countries, then approve. Resolves {mode:"manual", imageIds} or null. */
function pickImagesForPdf(destination, days = 0) {
  return new Promise((resolve) => {
    const chosen = []; // metadata, in the order selected
    const selection = {
      has: (id) => chosen.some((c) => c.id === id),
      order: (id) => chosen.findIndex((c) => c.id === id) + 1,
      toggle(meta) {
        const at = chosen.findIndex((c) => c.id === meta.id);
        if (at >= 0) chosen.splice(at, 1);
        else chosen.push(meta);
        renderTray();
      },
    };
    const el = modalShell(`
      <div class="pick-head">
        <div>
          <h3 style="margin:0;">Choose the pictures for this PDF</h3>
          <div class="pick-hint">Open a country, click pictures to select them, then open another country (e.g. Austria, then Germany) and select more.
          The first picture becomes the cover; pictures are placed on the days by their place name, the others follow the order you chose.</div>
        </div>
      </div>
      <div class="pick-chips" data-chips></div>
      <div class="pick-browser" data-browser></div>
      <div class="pick-tray">
        <div class="pick-tray-title"><b data-count>No pictures selected</b></div>
        <div class="pick-tray-items" data-tray></div>
      </div>
      <div class="pick-foot">
        <button class="btn btn-outline" data-cancel>Cancel</button>
        <button class="btn btn-accent" data-approve disabled>${icon("pdf", 16)}<span>Approve &amp; make PDF</span></button>
      </div>`, true);

    const browser = createImageBrowser(el.querySelector("[data-browser]"), { mode: "pick", selection });
    browser.load().then(async () => {
      if (!destination) return;
      try {
        const found = (await API.get(`/api/images/match?text=${encodeURIComponent(destination)}`)).countries;
        el.querySelector("[data-chips]").innerHTML = found.length
          ? `<span>Trip countries:</span> ${found.map((c) => `<button class="pick-chip" data-goto="${escapeHtml(c.region)}|${escapeHtml(c.country)}">${escapeHtml(c.country)}</button>`).join("")}`
          : "";
        if (found.length) browser.go(found[0].region, found[0].country);
      } catch (err) { /* chips are only a shortcut */ }
    });

    function renderTray() {
      const need = days ? ` · this trip has ${days} days: choose ${days} or more so every day has a picture` : "";
      el.querySelector("[data-count]").textContent = chosen.length
        ? `${chosen.length} ${chosen.length === 1 ? "picture" : "pictures"} selected${need}`
        : `No pictures selected${need}`;
      el.querySelector("[data-tray]").innerHTML = chosen.map((c, i) => `
        <div class="pick-tray-item" title="${escapeHtml(c.place || c.country)}">
          <img src="${c.thumb_url}" alt="" /><span class="pick-n">${i + 1}</span>
          <span class="pick-tray-name">${escapeHtml(c.place || c.country)}</span>
          <span class="pick-tray-btns">
            <button data-move="-1|${c.id}" title="Move earlier"${i === 0 ? " disabled" : ""}>◀</button>
            <button data-move="1|${c.id}" title="Move later"${i === chosen.length - 1 ? " disabled" : ""}>▶</button>
            <button data-remove="${c.id}" title="Remove">×</button>
          </span>
        </div>`).join("");
      el.querySelector("[data-approve]").disabled = !chosen.length;
      browser.marks();
    }

    el.addEventListener("click", (e) => {
      const t = e.target;
      const goto = t.closest("[data-goto]");
      if (goto) { const [region, country] = goto.dataset.goto.split("|"); return browser.go(region, country); }
      const mv = t.closest("[data-move]");
      if (mv) {
        const [dir, id] = mv.dataset.move.split("|").map(Number);
        const at = chosen.findIndex((c) => c.id === id);
        const to = at + dir;
        if (at >= 0 && to >= 0 && to < chosen.length) { [chosen[at], chosen[to]] = [chosen[to], chosen[at]]; renderTray(); }
        return;
      }
      const rm = t.closest("[data-remove]");
      if (rm) { const at = chosen.findIndex((c) => c.id === Number(rm.dataset.remove)); if (at >= 0) chosen.splice(at, 1); return renderTray(); }
      if (t.closest("[data-cancel]")) {
        if (chosen.length && !confirm("Discard the pictures you selected?")) return;
        el.remove();
        return resolve(null);
      }
      if (t.closest("[data-approve]") && chosen.length) {
        el.remove();
        resolve({ mode: "manual", imageIds: chosen.map((c) => c.id) });
      }
    });
    renderTray();
  });
}

/** Body fields for POST /api/itineraries/{id}/pdf from the staff's choice. */
function photoChoiceBody(choice) {
  return choice.mode === "manual" ? { photo_mode: "manual", image_ids: choice.imageIds } : { photo_mode: "auto" };
}
