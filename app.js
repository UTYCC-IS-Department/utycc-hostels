(() => {
  "use strict";

  const CAMPUS_COORDS = { lat: 21.8835, lng: 96.3600 };
  const DRAFTS_KEY = "utycc_hostels_drafts_v1";
  const LANG_KEY = "utycc_lang";
  const EDITOR_KEY = "utycc_editor_name";

  const COMMON_SERVICES = [
    "Wi-Fi",
    "Generator",
    "Solar",
    "Kitchen",
    "Single room",
    "Double room",
    "Private bathroom and toilet",
    "Public bathroom and toilet",
    "Motorcycle stand"
  ];

  const state = {
    lang: localStorage.getItem(LANG_KEY) === "en" ? "en" : "my",
    view: "list",
    publicHostels: [],
    drafts: loadDrafts(),
    filters: {
      search: "",
      gender: "all",
      area: ""
    },
    manageSearch: "",
    mainMap: null,
    mainTileLayer: null,
    mapLayerMode: "google_road", // google_road | google_sat | osm
    mainMarkersLayer: null,
    pickerMap: null,
    pickerMarker: null
  };

  function t(key, vars = {}) {
    const dict = window.UTYCC_I18N[state.lang] || window.UTYCC_I18N.my;
    let str = dict[key] ?? window.UTYCC_I18N.en[key] ?? key;
    for (const [k, v] of Object.entries(vars)) {
      str = str.replaceAll(`{${k}}`, String(v));
    }
    return str;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function loadDrafts() {
    try {
      const raw = localStorage.getItem(DRAFTS_KEY);
      if (!raw) return { added: [], updated: {}, deleted: [] };
      const parsed = JSON.parse(raw);
      return {
        added: Array.isArray(parsed.added) ? parsed.added : [],
        updated: parsed.updated && typeof parsed.updated === "object" ? parsed.updated : {},
        deleted: Array.isArray(parsed.deleted) ? parsed.deleted : []
      };
    } catch {
      return { added: [], updated: {}, deleted: [] };
    }
  }

  function saveDrafts() {
    localStorage.setItem(DRAFTS_KEY, JSON.stringify(state.drafts));
    updateDraftIndicators();
  }

  function haversineKm(lat1, lng1, lat2, lng2) {
    const R = 6371;
    const dLat = ((lat2 - lat1) * Math.PI) / 180;
    const dLng = ((lng2 - lng1) * Math.PI) / 180;
    const a =
      Math.sin(dLat / 2) ** 2 +
      Math.cos((lat1 * Math.PI) / 180) *
        Math.cos((lat2 * Math.PI) / 180) *
        Math.sin(dLng / 2) ** 2;
    return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  function formatPrice(mmk) {
    const n = Number(mmk) || 0;
    return n > 0 ? n.toLocaleString("en-US") : "—";
  }

  function formatShortPrice(mmk) {
    const n = Number(mmk) || 0;
    if (!n) return "?";
    return n >= 1000 ? `${Math.round(n / 1000)}k` : String(n);
  }

  function buildGoogleMapsUrl(lat, lng) {
    return `https://www.google.com/maps/search/?api=1&query=${lat},${lng}`;
  }

  async function copyToClipboard(text) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    showToast(t("toastCopied"));
  }

  function getDisplayName(h) {
    return h ? (h.name || h.name_my || "") : "";
  }

  function showToast(msg, duration = 3000) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => el.classList.add("hidden"), duration);
  }

  function getMergedHostels() {
    const deletedSet = new Set(state.drafts.deleted);
    const list = [];

    for (const h of state.publicHostels) {
      if (deletedSet.has(h.id)) continue;
      if (state.drafts.updated[h.id]) {
        list.push({ ...state.drafts.updated[h.id], _draftStatus: "edited" });
      } else {
        list.push({ ...h, _draftStatus: null });
      }
    }

    for (const added of state.drafts.added) {
      list.push({ ...added, _draftStatus: "new" });
    }
    return list;
  }

  function getFilteredHostels() {
    const { search, gender, area } = state.filters;
    const q = search.trim().toLowerCase();

    const filtered = getMergedHostels().filter((h) => {
      if (gender !== "all" && h.gender !== gender) return false;
      if (area && !(h.location || "").toLowerCase().includes(area.toLowerCase())) return false;
      if (q) {
        const hay = [h.name, h.name_my, h.phone, h.location, ...(h.room_types_and_prices || [])]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    filtered.sort((a, b) => (Number(a.price_min_mmk) || 999999) - (Number(b.price_min_mmk) || 999999));
    return filtered;
  }

  function getPendingCount() {
    return (
      state.drafts.added.length +
      Object.keys(state.drafts.updated).length +
      state.drafts.deleted.length
    );
  }

  // ---------- Language / i18n ----------
  function applyLanguage() {
    document.documentElement.lang = state.lang;
    document.getElementById("brandTitle").textContent = t("brandTitle");
    document.getElementById("brandSubtitle").textContent = t("brandSubtitle");
    document.getElementById("btnLangToggle").textContent = t("langToggleLabel");
    document.getElementById("searchInput").placeholder = t("searchPlaceholder");

    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.getAttribute("data-i18n"));
    });
    document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      el.placeholder = t(el.getAttribute("data-i18n-placeholder"));
    });

    updateDraftIndicators();
    renderAll();
  }

  function updateDraftIndicators() {
    const count = getPendingCount();
    const badge = document.getElementById("publishBadge");
    const pubBtn = document.getElementById("btnPublishOpen");
    const banner = document.getElementById("draftBanner");
    const bannerText = document.getElementById("draftBannerText");

    if (count > 0) {
      badge.textContent = count;
      badge.classList.remove("hidden");
      pubBtn.classList.add("has-changes");
      banner.classList.remove("hidden");
      bannerText.textContent = t("draftBanner", { n: count });
    } else {
      badge.classList.add("hidden");
      pubBtn.classList.remove("has-changes");
      banner.classList.add("hidden");
    }
  }

  // ---------- Viewer List (2 cards per row, NO Edit buttons) ----------
  function renderAll() {
    const hostels = getFilteredHostels();
    renderList(hostels);
    if (state.view === "map") {
      renderMapMarkers(hostels);
    }
  }

  function renderList(hostels) {
    const grid = document.getElementById("hostelGrid");
    const empty = document.getElementById("emptyState");
    const countEl = document.getElementById("resultsCount");

    countEl.textContent = t("resultsCount", { n: hostels.length });

    if (hostels.length === 0) {
      grid.innerHTML = "";
      empty.classList.remove("hidden");
      return;
    }

    empty.classList.add("hidden");
    grid.innerHTML = hostels
      .map((h) => {
        const isGirls = h.gender === "Girls";
        const genderLabel = isGirls ? t("genderGirls") : t("genderBoys");
        const imgUrl = h.thumbnail_url || h.header_image_url || (h.gallery_images && h.gallery_images[0]) || "";
        const dist = haversineKm(
          CAMPUS_COORDS.lat,
          CAMPUS_COORDS.lng,
          h.coordinates?.lat || CAMPUS_COORDS.lat,
          h.coordinates?.lng || CAMPUS_COORDS.lng
        ).toFixed(1);

        const draftBadge =
          h._draftStatus === "new"
            ? `<span class="draft-tag new">${escapeHtml(t("badgeNew"))}</span>`
            : h._draftStatus === "edited"
            ? `<span class="draft-tag">${escapeHtml(t("badgeEdited"))}</span>`
            : "";

        return `
          <article class="hostel-card" data-action="detail" data-id="${escapeHtml(h.id)}">
            <div class="card-media">
              ${
                imgUrl
                  ? `<img src="${escapeHtml(imgUrl)}" alt="${escapeHtml(h.name)}" loading="lazy" onerror="this.outerHTML='<div class=\\'card-media-fallback\\'>🏠</div>'" />`
                  : `<div class="card-media-fallback">🏠</div>`
              }
              <div class="card-badges-top">
                <span class="gender-tag ${isGirls ? "girls" : "boys"}">${escapeHtml(genderLabel)}</span>
                ${draftBadge}
              </div>
              <div class="price-overlay">${formatPrice(h.price_min_mmk)} ${escapeHtml(t("perMonth"))}</div>
            </div>

            <div class="card-body">
              <h3 class="card-title">${escapeHtml(getDisplayName(h))}</h3>
              <div class="card-phone" style="${h.phone ? "" : "color:var(--ink-muted);"}">📞 ${h.phone ? escapeHtml(h.phone) : "-"}</div>
              <div class="card-meta">
                <span>📍 ${escapeHtml(h.location || "Pyin Oo Lwin")}</span>
                <span>🎓 ${escapeHtml(t("kmFromCampus", { d: dist }))}</span>
              </div>
            </div>
          </article>
        `;
      })
      .join("");
  }

  // ---------- Reliable Map View (Google Maps + OSM Fallback) ----------
  function getTileLayer(mode) {
    if (mode === "google_sat") {
      return L.tileLayer("https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}", {
        attribution: "&copy; Google Maps",
        maxZoom: 20
      });
    }
    if (mode === "osm") {
      return L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap contributors",
        maxZoom: 19
      });
    }
    return L.tileLayer("https://mt1.google.com/vt/lyrs=m&x={x}&y={y}&z={z}", {
      attribution: "&copy; Google Maps",
      maxZoom: 20
    });
  }

  function ensureMainMap() {
    if (state.mainMap || typeof L === "undefined") return;
    state.mainMap = L.map("mainMap", { zoomControl: true }).setView(
      [CAMPUS_COORDS.lat, CAMPUS_COORDS.lng],
      14
    );
    state.mainTileLayer = getTileLayer(state.mapLayerMode).addTo(state.mainMap);
    state.mainMarkersLayer = L.layerGroup().addTo(state.mainMap);

    state.mainMap.on("click", () => {
      document.getElementById("mapPreviewCard").classList.add("hidden");
    });

    const mapEl = document.getElementById("mainMap");
    if (window.ResizeObserver) {
      new ResizeObserver(() => {
        if (state.mainMap && state.view === "map") {
          state.mainMap.invalidateSize();
        }
      }).observe(mapEl);
    }
  }

  function renderMapMarkers(hostels) {
    ensureMainMap();
    if (!state.mainMap) return;
    state.mainMarkersLayer.clearLayers();

    const campusIcon = L.divIcon({
      className: "",
      html: `<div class="price-marker campus">🎓 UTYCC</div>`,
      iconSize: [86, 28],
      iconAnchor: [43, 14]
    });
    L.marker([CAMPUS_COORDS.lat, CAMPUS_COORDS.lng], { icon: campusIcon, zIndexOffset: 500 })
      .bindTooltip(t("mapCampusName"))
      .addTo(state.mainMarkersLayer);

    const bounds = [[CAMPUS_COORDS.lat, CAMPUS_COORDS.lng]];
    for (const h of hostels) {
      const lat = h.coordinates?.lat;
      const lng = h.coordinates?.lng;
      if (!lat || !lng) continue;

      // Focus cluster near UTYCC (within ~5 km) for initial bounds
      if (haversineKm(CAMPUS_COORDS.lat, CAMPUS_COORDS.lng, lat, lng) < 5) {
        bounds.push([lat, lng]);
      }

      const isGirls = h.gender === "Girls";
      const icon = L.divIcon({
        className: "",
        html: `<div class="price-marker ${isGirls ? "girls" : "boys"}">${escapeHtml(formatShortPrice(h.price_min_mmk))}</div>`,
        iconSize: [52, 24],
        iconAnchor: [26, 12]
      });

      const marker = L.marker([lat, lng], { icon }).addTo(state.mainMarkersLayer);
      marker.on("click", (e) => {
        L.DomEvent.stopPropagation(e);
        showMapPreview(h);
      });
    }

    if (bounds.length > 1) {
      state.mainMap.fitBounds(bounds, { padding: [36, 36], maxZoom: 15 });
    }
  }

  function showMapPreview(h) {
    const card = document.getElementById("mapPreviewCard");
    const imgUrl = h.thumbnail_url || h.header_image_url || "";
    const lat = h.coordinates?.lat || CAMPUS_COORDS.lat;
    const lng = h.coordinates?.lng || CAMPUS_COORDS.lng;
    const gmapUrl = buildGoogleMapsUrl(lat, lng, h.name);

    card.innerHTML = `
      ${
        imgUrl
          ? `<img class="map-preview-img" src="${escapeHtml(imgUrl)}" alt="${escapeHtml(h.name)}" onerror="this.style.display='none'" />`
          : ""
      }
      <div class="map-preview-info">
        <h4>${escapeHtml(getDisplayName(h))}</h4>
        <div class="map-preview-sub">
          📞 ${h.phone ? escapeHtml(h.phone) : "-"} • ${formatPrice(h.price_min_mmk)} ${escapeHtml(t("perMonth"))}
        </div>
        <div class="map-preview-btns">
          ${h.phone ? `<a class="btn-call" href="tel:${escapeHtml(h.phone)}">📞 ${escapeHtml(t("btnCall"))}</a>` : ""}
          <a class="btn-secondary" href="${gmapUrl}" target="_blank" rel="noopener">🗺️ Google Map</a>
          <button class="btn-primary" type="button" data-action="detail" data-id="${escapeHtml(h.id)}">${escapeHtml(t("btnDetails"))}</button>
        </div>
      </div>
    `;
    card.classList.remove("hidden");
  }

  // ---------- Student Detail Sheet (Phone -> Location -> Price, NO Edit) ----------
  function openDetailModal(id) {
    const h = getMergedHostels().find((x) => x.id === id);
    if (!h) return;

    const isGirls = h.gender === "Girls";
    const badge = document.getElementById("detailGenderBadge");
    badge.className = `gender-tag ${isGirls ? "girls" : "boys"}`;
    badge.textContent = isGirls ? t("genderGirls") : t("genderBoys");
    document.getElementById("detailName").textContent = getDisplayName(h);

    const lat = h.coordinates?.lat || CAMPUS_COORDS.lat;
    const lng = h.coordinates?.lng || CAMPUS_COORDS.lng;
    const dist = haversineKm(CAMPUS_COORDS.lat, CAMPUS_COORDS.lng, lat, lng).toFixed(1);
    const mapsUrl = buildGoogleMapsUrl(lat, lng, h.name);

    const imgs = [...new Set([h.header_image_url, h.thumbnail_url, ...(h.gallery_images || [])].filter(Boolean))];
    const galleryHtml = imgs.length
      ? `<div class="detail-gallery">${imgs
          .map((src) => `<img src="${escapeHtml(src)}" loading="lazy" alt="${escapeHtml(h.name)}" data-zoom="${escapeHtml(src)}" onerror="this.style.display='none'" />`)
          .join("")}</div>`
      : "";

    document.getElementById("detailBody").innerHTML = `
      <div class="priority-cards">
        <!-- 1. PHONE NUMBER -->
        <div class="priority-card phone-card">
          <div>
            <div class="priority-label">📞 ${escapeHtml(t("detailPhone"))}</div>
            <div class="priority-value">${escapeHtml(h.phone || t("noPhone"))}</div>
          </div>
          ${h.phone ? `<a class="btn-primary" href="tel:${escapeHtml(h.phone)}">📞 ${escapeHtml(t("btnCall"))}</a>` : ""}
        </div>

        <!-- 2. LOCATION -->
        <div class="priority-card">
          <div class="priority-label">📍 ${escapeHtml(t("detailLocation"))}</div>
          <div class="priority-value">${escapeHtml(h.location || "Pyin Oo Lwin")} • ${escapeHtml(t("kmFromCampus", { d: dist }))}</div>
          <div class="location-actions">
            <a class="btn-primary" href="${mapsUrl}" target="_blank" rel="noopener">🗺️ ${escapeHtml(t("btnOpenMap"))}</a>
            <button class="btn-secondary" type="button" data-copy-map="${escapeHtml(mapsUrl)}">📋 ${escapeHtml(t("btnCopyMap"))}</button>
          </div>
        </div>

        <!-- 3. PRICE & ROOMS -->
        <div class="priority-card">
          <div class="priority-label">💰 ${escapeHtml(t("detailPrice"))}</div>
          <div class="priority-value">${formatPrice(h.price_min_mmk)} ${escapeHtml(t("perMonth"))}</div>
          ${
            (h.room_types_and_prices || []).length
              ? `<ul class="detail-list" style="margin-top:6px;">${h.room_types_and_prices.map((r) => `<li>${escapeHtml(r)}</li>`).join("")}</ul>`
              : ""
          }
        </div>
      </div>

      ${galleryHtml}

      ${
        (h.services || []).length
          ? `<div class="detail-section">
              <h3>✨ ${escapeHtml(t("detailServices"))}</h3>
              <div class="card-tags">${h.services.map((s) => `<span class="mini-tag">${escapeHtml(s)}</span>`).join("")}</div>
            </div>`
          : ""
      }

      ${
        (h.rules || []).length
          ? `<div class="detail-section">
              <h3>📋 ${escapeHtml(t("detailRules"))}</h3>
              <ul class="detail-list">${h.rules.map((r) => `<li>${escapeHtml(r)}</li>`).join("")}</ul>
            </div>`
          : ""
      }

      ${
        (h.notes || []).length
          ? `<div class="detail-section">
              <h3>📝 ${escapeHtml(t("detailNotes"))}</h3>
              <ul class="detail-list">${h.notes.map((n) => `<li>${escapeHtml(n)}</li>`).join("")}</ul>
            </div>`
          : ""
      }

      ${h.updated_by ? `<p class="history-meta">${escapeHtml(t("detailUpdatedBy", { who: h.updated_by }))}</p>` : ""}
    `;

    openModal("detailModal");
  }

  // ---------- Senior Flow: Rules -> Compact Manage List -> Full Form ----------
  function openManageModal() {
    state.manageSearch = "";
    document.getElementById("manageSearchInput").value = "";
    renderManageList();
    openModal("manageModal");
  }

  function renderManageList() {
    const q = state.manageSearch.trim().toLowerCase();
    const list = getMergedHostels().filter((h) => {
      if (!q) return true;
      return `${h.name} ${h.name_my || ""} ${h.phone || ""} ${h.location || ""}`.toLowerCase().includes(q);
    });

    document.getElementById("manageList").innerHTML = list
      .map((h) => {
        const imgUrl = h.thumbnail_url || h.header_image_url || "";
        return `
          <div class="manage-row">
            ${
              imgUrl
                ? `<img class="manage-thumb" src="${escapeHtml(imgUrl)}" alt="${escapeHtml(getDisplayName(h))}" onerror="this.style.display='none'" />`
                : `<div class="manage-thumb" style="display:grid;place-items:center;">🏠</div>`
            }
            <div class="manage-info">
              <div class="manage-name">${escapeHtml(getDisplayName(h))}</div>
              <div class="manage-sub">📞 ${h.phone ? escapeHtml(h.phone) : "-"} • ${formatPrice(h.price_min_mmk)} MMK</div>
            </div>
            <button class="btn-secondary" type="button" data-action="senior-edit" data-id="${escapeHtml(h.id)}">
              ✏️ ${escapeHtml(t("btnEdit"))}
            </button>
          </div>
        `;
      })
      .join("");
  }

  const MAX_GALLERY_PHOTOS = 7;
  const R2_WORKER_BASE = "https://utycc-hostels-r2.aks251102.workers.dev";
  const sessionUploads = new Map(); // url -> { key, delete_token }
  let pendingUploads = []; // [{ id, blobUrl }]
  let deferredInstallPrompt = null;

  function renderThumbPreview(url) {
    const zone = document.getElementById("thumbDropZone");
    const wrap = document.getElementById("fThumbPreviewWrap");
    const prev = document.getElementById("fThumbPreview");
    const clean = (url || "").trim();
    if (clean) {
      prev.src = clean;
      wrap.classList.remove("hidden");
      zone.classList.add("hidden");
    } else {
      prev.src = "";
      wrap.classList.add("hidden");
      zone.classList.remove("hidden");
    }
  }

  function getGalleryUrls() {
    return document
      .getElementById("fGallery")
      .value.split("\n")
      .map((s) => s.trim())
      .filter(Boolean);
  }

  function renderGalleryPreviews() {
    const urls = getGalleryUrls().slice(0, MAX_GALLERY_PHOTOS);
    const grid = document.getElementById("fGalleryPreview");
    const badge = document.getElementById("fGalleryCount");
    const fileInput = document.getElementById("fGalleryFiles");

    const total = urls.length + pendingUploads.length;
    badge.textContent = `${Math.min(total, MAX_GALLERY_PHOTOS)} / ${MAX_GALLERY_PHOTOS}`;
    const atLimit = total >= MAX_GALLERY_PHOTOS;
    fileInput.disabled = atLimit;

    const savedHtml = urls
      .map(
        (url, idx) => `
        <div class="gallery-preview-item">
          <img src="${escapeHtml(url)}" alt="Gallery ${idx + 1}" loading="lazy" />
          <button type="button" class="preview-cover-btn" data-set-cover="${idx}" title="Set as cover">${escapeHtml(t("setCoverLabel"))}</button>
          <button type="button" class="preview-remove-btn" data-remove-gallery="${idx}" title="Remove photo">&times;</button>
        </div>`
      )
      .join("");

    const pendingHtml = pendingUploads
      .map(
        (p) => `
        <div class="gallery-preview-item uploading">
          <img src="${escapeHtml(p.blobUrl)}" alt="Uploading..." />
        </div>`
      )
      .join("");

    const addTileHtml = !atLimit
      ? `<label for="fGalleryFiles" class="gallery-add-tile">
           <span style="font-size:20px;line-height:1;">+</span>
           <span>${escapeHtml(t("addMorePhotos"))}</span>
         </label>`
      : "";

    grid.innerHTML = savedHtml + pendingHtml + addTileHtml;
  }

  function deleteSessionUploadIfOwned(url) {
    const entry = sessionUploads.get(url);
    if (!entry || !entry.delete_token) return;
    sessionUploads.delete(url);
    fetch(`${R2_WORKER_BASE}/delete`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key: entry.key, delete_token: entry.delete_token })
    }).catch(() => {});
  }

  function updateCoordsUI(lat, lng, moveMap = true) {
    const fLat = Number(lat).toFixed(6);
    const fLng = Number(lng).toFixed(6);
    document.getElementById("fLat").value = fLat;
    document.getElementById("fLng").value = fLng;
    const pill = document.getElementById("coordsSummaryPill");
    if (pill) pill.textContent = `📍 ${fLat}, ${fLng}`;
    if (moveMap) initPickerMap(Number(lat), Number(lng));
  }

  function openFormModal(id = null) {
    const isEdit = Boolean(id);
    const hostel = isEdit ? getMergedHostels().find((x) => x.id === id) : null;

    document.getElementById("formModalTitle").textContent = isEdit ? t("formEditTitle") : t("formAddTitle");
    document.getElementById("formHostelId").value = hostel ? hostel.id : "";
    document.getElementById("fPhone").value = hostel ? hostel.phone || "" : "";
    document.getElementById("fName").value = hostel ? hostel.name || "" : "";
    document.getElementById("fGender").value = hostel ? hostel.gender : "Girls";
    document.getElementById("fLocation").value = hostel ? hostel.location : "Thone Taung, Pyin Oo Lwin";
    document.getElementById("fPriceMin").value = hostel ? hostel.price_min_mmk : "";
    document.getElementById("fRooms").value = hostel ? (hostel.room_types_and_prices || []).join("\n") : "";
    document.getElementById("fRules").value = hostel ? (hostel.rules || []).join("\n") : "";
    document.getElementById("fNotes").value = hostel ? (hostel.notes || []).join("\n") : "";
    document.getElementById("fThumb").value = hostel ? hostel.thumbnail_url || "" : "";
    renderThumbPreview(hostel ? hostel.thumbnail_url || "" : "");
    document.getElementById("fGallery").value = hostel ? (hostel.gallery_images || []).slice(0, 7).join("\n") : "";
    renderGalleryPreviews();
    document.getElementById("fMapLink").value = "";

    const existingServices = hostel ? hostel.services || [] : [];
    const lowerExisting = existingServices.map((s) => s.toLowerCase());
    document.getElementById("serviceToggleChips").innerHTML = COMMON_SERVICES.map((svc) => {
      const active = lowerExisting.some((e) => e.includes(svc.toLowerCase()) || svc.toLowerCase().includes(e));
      return `<button type="button" class="svc-chip ${active ? "active" : ""}" data-svc="${escapeHtml(svc)}">${escapeHtml(svc)}</button>`;
    }).join("");

    const extraServices = existingServices.filter(
      (s) => !COMMON_SERVICES.some((cs) => s.toLowerCase().includes(cs.toLowerCase()) || cs.toLowerCase().includes(s.toLowerCase()))
    );
    document.getElementById("fCustomServices").value = extraServices.join(", ");

    const lat = hostel?.coordinates?.lat ?? CAMPUS_COORDS.lat;
    const lng = hostel?.coordinates?.lng ?? CAMPUS_COORDS.lng;
    updateCoordsUI(lat, lng, false);

    document.getElementById("btnDeleteInForm").classList.toggle("hidden", !isEdit);

    openModal("formModal");
    requestAnimationFrame(() => setTimeout(() => initPickerMap(lat, lng), 120));
  }

  function initPickerMap(lat, lng) {
    if (typeof L === "undefined") return;
    if (!state.pickerMap) {
      state.pickerMap = L.map("pickerMap").setView([lat, lng], 15);
      getTileLayer("google_road").addTo(state.pickerMap);
      state.pickerMarker = L.marker([lat, lng], { draggable: true }).addTo(state.pickerMap);

      state.pickerMarker.on("dragend", () => {
        const pos = state.pickerMarker.getLatLng();
        updateCoordsUI(pos.lat, pos.lng, false);
      });

      state.pickerMap.on("click", (e) => {
        state.pickerMarker.setLatLng(e.latlng);
        updateCoordsUI(e.latlng.lat, e.latlng.lng, false);
      });
    } else {
      state.pickerMap.invalidateSize();
      state.pickerMap.setView([lat, lng], 15);
      state.pickerMarker.setLatLng([lat, lng]);
    }
  }

  function extractCoordsFromLink(url) {
    const direct = String(url || "").trim().match(/^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/);
    if (direct) return { lat: parseFloat(direct[1]), lng: parseFloat(direct[2]), exact: true };

    const exactPatterns = [
      /!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)/,
      /[?&](?:q|ll|query)=(-?\d+\.\d+),(-?\d+\.\d+)/,
      /\/place\/(-?\d+\.\d+),(-?\d+\.\d+)/
    ];
    for (const re of exactPatterns) {
      const m = url.match(re);
      if (m) return { lat: parseFloat(m[1]), lng: parseFloat(m[2]), exact: true };
    }
    const center = url.match(/@(-?\d+\.\d+),(-?\d+\.\d+)/);
    if (center) return { lat: parseFloat(center[1]), lng: parseFloat(center[2]), exact: false };
    return null;
  }

  async function resolveMapLink(rawInput) {
    const text = (rawInput || "").trim();
    if (!text) return;

    const local = extractCoordsFromLink(text);
    if (local && local.exact) {
      updateCoordsUI(local.lat, local.lng, true);
      showToast(t("toastCoordsExtracted"));
      return;
    }

    showToast(t("resolvingMap"), 3000);
    const endpoints = [
      `${R2_WORKER_BASE}/resolve-map?url=${encodeURIComponent(text)}`,
      `/api/resolve-map?url=${encodeURIComponent(text)}`
    ];
    for (const ep of endpoints) {
      try {
        const res = await fetch(ep);
        const data = await res.json();
        if (res.ok && data.ok && typeof data.lat === "number" && typeof data.lng === "number") {
          updateCoordsUI(data.lat, data.lng, true);
          showToast(t("toastCoordsExtracted"));
          return;
        }
      } catch {
        // try fallback
      }
    }

    if (local) {
      updateCoordsUI(local.lat, local.lng, true);
      showToast(t("toastCoordsExtracted"));
      return;
    }
    showToast(t("toastCoordsFailed"), 3500);
  }

  function handleFormSubmit(e) {
    e.preventDefault();
    const id = document.getElementById("formHostelId").value.trim();
    const lines = (val) => val.split("\n").map((s) => s.trim()).filter(Boolean);

    const selectedServices = [...document.querySelectorAll("#serviceToggleChips .svc-chip.active")].map((b) =>
      b.getAttribute("data-svc")
    );
    const customServices = document
      .getElementById("fCustomServices")
      .value.split(",")
      .map((s) => s.trim())
      .filter(Boolean);

    const priceMin = parseInt(document.getElementById("fPriceMin").value, 10) || 0;
    const lat = parseFloat(document.getElementById("fLat").value) || CAMPUS_COORDS.lat;
    const lng = parseFloat(document.getElementById("fLng").value) || CAMPUS_COORDS.lng;

    const name = document.getElementById("fName").value.trim();
    if (!name) {
      document.getElementById("fName").focus();
      return;
    }

    const existing = id ? getMergedHostels().find((x) => x.id === id) : null;
    const payload = {
      ...(existing || {}),
      id: id || `draft-${Date.now()}`,
      phone: document.getElementById("fPhone").value.trim(),
      name,
      name_my: "",
      gender: document.getElementById("fGender").value,
      location: document.getElementById("fLocation").value.trim(),
      price_min_mmk: priceMin,
      price_display: `${priceMin}~MMK`,
      room_types_and_prices: lines(document.getElementById("fRooms").value),
      services: [...new Set([...selectedServices, ...customServices])],
      rules: lines(document.getElementById("fRules").value),
      notes: lines(document.getElementById("fNotes").value),
      thumbnail_url: document.getElementById("fThumb").value.trim(),
      gallery_images: lines(document.getElementById("fGallery").value).slice(0, MAX_GALLERY_PHOTOS),
      coordinates: { lat, lng }
    };

    if (!id) {
      state.drafts.added.push(payload);
    } else if (state.drafts.added.some((x) => x.id === id)) {
      const idx = state.drafts.added.findIndex((x) => x.id === id);
      state.drafts.added[idx] = payload;
    } else {
      state.drafts.updated[id] = payload;
    }

    saveDrafts();
    closeModal("formModal");
    renderAll();
    showToast(t("toastDraftSaved"));
  }

  function handleDeleteCurrent() {
    const id = document.getElementById("formHostelId").value.trim();
    if (!id || !confirm(t("confirmDelete"))) return;

    const addedIdx = state.drafts.added.findIndex((x) => x.id === id);
    if (addedIdx >= 0) {
      state.drafts.added.splice(addedIdx, 1);
    } else {
      delete state.drafts.updated[id];
      if (!state.drafts.deleted.includes(id)) state.drafts.deleted.push(id);
    }

    saveDrafts();
    closeModal("formModal");
    renderAll();
    showToast(t("toastDraftSaved"));
  }

  // ---------- Single-View Publish Modal ----------
  function openPublishModal() {
    renderPublishModal();
    openModal("publishModal");
  }

  function renderPublishModal() {
    const count = getPendingCount();
    const body = document.getElementById("publishBody");

    if (count === 0) {
      body.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">✅</div>
          <h3>${escapeHtml(t("noPendingTitle"))}</h3>
          <p>${escapeHtml(t("noPendingDesc"))}</p>
          <a class="btn-secondary" href="/api/export" download="hostels.json">⬇️ ${escapeHtml(t("btnExportJson"))}</a>
        </div>
      `;
      return;
    }

    const items = [];
    for (const a of state.drafts.added) {
      items.push({ kind: "add", id: a.id, name: a.name, desc: `${a.phone || ""} • ${formatPrice(a.price_min_mmk)} MMK` });
    }
    for (const u of Object.values(state.drafts.updated)) {
      items.push({ kind: "update", id: u.id, name: u.name, desc: `${u.phone || ""} • ${formatPrice(u.price_min_mmk)} MMK` });
    }
    for (const dId of state.drafts.deleted) {
      const orig = state.publicHostels.find((x) => x.id === dId);
      items.push({ kind: "delete", id: dId, name: orig ? orig.name : dId, desc: t("actionDelete") });
    }

    const savedEditor = localStorage.getItem(EDITOR_KEY) || "";
    body.innerHTML = `
      <div class="form-group">
        <label for="editorNameInput">${escapeHtml(t("lblEditorName"))}</label>
        <input id="editorNameInput" type="text" value="${escapeHtml(savedEditor)}" placeholder="${escapeHtml(t("editorPlaceholder"))}" />
      </div>

      ${items
        .map(
          (it) => `
        <div class="diff-item">
          <div>
            <span class="diff-action ${it.kind}">${escapeHtml(
              it.kind === "add" ? t("actionAdd") : it.kind === "update" ? t("actionUpdate") : t("actionDelete")
            )}</span>
            <div><strong>${escapeHtml(it.name)}</strong></div>
            <div class="history-meta">${escapeHtml(it.desc)}</div>
          </div>
          <button class="btn-secondary" type="button" data-revert-kind="${it.kind}" data-revert-id="${escapeHtml(it.id)}">
            ↩ ${escapeHtml(t("btnRevert"))}
          </button>
        </div>
      `
        )
        .join("")}

      <div class="form-footer">
        <button id="btnDiscardAll" class="btn-danger" type="button">${escapeHtml(t("btnDiscardAll"))}</button>
        <div class="form-footer-right">
          <button id="btnConfirmPublish" class="btn-primary" type="button">🚀 ${escapeHtml(t("btnPublishNow"))}</button>
        </div>
      </div>
    `;
  }

  async function publishChangesToServer() {
    const editorInput = document.getElementById("editorNameInput");
    const editorName = (editorInput ? editorInput.value.trim() : "") || "Senior";
    localStorage.setItem(EDITOR_KEY, editorName);

    const payload = {
      editor_name: editorName,
      changes: {
        added: state.drafts.added,
        updated: Object.values(state.drafts.updated),
        deleted: state.drafts.deleted
      }
    };

    try {
      const res = await fetch("/api/hostels/publish", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || `HTTP ${res.status}`);

      state.publicHostels = data.hostels || [];
      state.drafts = { added: [], updated: {}, deleted: [] };
      saveDrafts();
      closeModal("publishModal");
      renderAll();
      showToast(t("toastPublished"));
    } catch (err) {
      showToast(t("toastPublishError") + err.message, 4500);
    }
  }

  function openModal(id) {
    document.getElementById(id).classList.remove("hidden");
  }

  function closeModal(id) {
    document.getElementById(id).classList.add("hidden");
  }

  async function loadPublicHostels() {
    try {
      const res = await fetch("/api/hostels", { cache: "no-store" });
      if (!res.ok) throw new Error("API unavailable");
      const data = await res.json();
      state.publicHostels = data.hostels || [];
    } catch {
      const res = await fetch("./hostels.json", { cache: "no-store" });
      const data = await res.json();
      state.publicHostels = (Array.isArray(data) ? data : []).map((h, i) => ({
        ...h,
        id: h.id || `static-${i}`
      }));
    }
  }

  function bindEvents() {
    document.getElementById("btnLangToggle").addEventListener("click", () => {
      state.lang = state.lang === "my" ? "en" : "my";
      localStorage.setItem(LANG_KEY, state.lang);
      applyLanguage();
    });

    // Senior Entry: Top Nav -> Community Rules -> Manage List -> Form
    document.getElementById("btnSeniorOpen").addEventListener("click", () => openModal("rulesModal"));
    document.getElementById("btnAgreeRules").addEventListener("click", () => {
      closeModal("rulesModal");
      openManageModal();
    });
    document.getElementById("btnManageAddNew").addEventListener("click", () => {
      closeModal("manageModal");
      openFormModal(null);
    });
    document.getElementById("manageSearchInput").addEventListener("input", (e) => {
      state.manageSearch = e.target.value;
      renderManageList();
    });

    document.getElementById("btnPublishOpen").addEventListener("click", openPublishModal);
    document.getElementById("btnBannerPublish").addEventListener("click", openPublishModal);

    // View switch
    document.getElementById("btnViewList").addEventListener("click", () => {
      state.view = "list";
      document.getElementById("btnViewList").classList.add("active");
      document.getElementById("btnViewMap").classList.remove("active");
      document.getElementById("listView").classList.remove("hidden");
      document.getElementById("mapView").classList.add("hidden");
    });

    document.getElementById("btnViewMap").addEventListener("click", () => {
      state.view = "map";
      document.getElementById("btnViewMap").classList.add("active");
      document.getElementById("btnViewList").classList.remove("active");
      document.getElementById("mapView").classList.remove("hidden");
      document.getElementById("listView").classList.add("hidden");
      requestAnimationFrame(() => {
        renderMapMarkers(getFilteredHostels());
        setTimeout(() => state.mainMap && state.mainMap.invalidateSize(), 120);
      });
    });

    document.getElementById("btnRecenterMap").addEventListener("click", () => {
      if (state.mainMap) state.mainMap.setView([CAMPUS_COORDS.lat, CAMPUS_COORDS.lng], 15);
    });

    document.getElementById("btnToggleMapLayer").addEventListener("click", () => {
      if (!state.mainMap) return;
      const order = ["google_road", "google_sat", "osm"];
      state.mapLayerMode = order[(order.indexOf(state.mapLayerMode) + 1) % order.length];
      if (state.mainTileLayer) state.mainMap.removeLayer(state.mainTileLayer);
      state.mainTileLayer = getTileLayer(state.mapLayerMode).addTo(state.mainMap);
    });

    // Search & Minimal Filters (Gender + Area only)
    const searchInput = document.getElementById("searchInput");
    const clearBtn = document.getElementById("btnClearSearch");
    searchInput.addEventListener("input", () => {
      state.filters.search = searchInput.value;
      clearBtn.classList.toggle("hidden", !searchInput.value);
      renderAll();
    });
    clearBtn.addEventListener("click", () => {
      searchInput.value = "";
      state.filters.search = "";
      clearBtn.classList.add("hidden");
      renderAll();
    });

    document.querySelectorAll(".pill-btn[data-gender]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".pill-btn[data-gender]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.filters.gender = btn.getAttribute("data-gender");
        renderAll();
      });
    });

    document.querySelectorAll(".filter-chip[data-area]").forEach((chip) => {
      chip.addEventListener("click", () => {
        const val = chip.getAttribute("data-area");
        const isSame = state.filters.area === val;
        document.querySelectorAll(".filter-chip[data-area]").forEach((c) => c.classList.remove("active"));
        state.filters.area = isSame ? "" : val;
        if (!isSame) chip.classList.add("active");
        renderAll();
      });
    });

    document.getElementById("btnResetFilters").addEventListener("click", () => {
      state.filters = { search: "", gender: "all", area: "" };
      searchInput.value = "";
      clearBtn.classList.add("hidden");
      document.querySelectorAll(".pill-btn[data-gender]").forEach((b) => b.classList.toggle("active", b.dataset.gender === "all"));
      document.querySelectorAll(".filter-chip[data-area]").forEach((c) => c.classList.remove("active"));
      renderAll();
    });

    // Delegated clicks
    document.addEventListener("click", (e) => {
      const closeTarget = e.target.closest("[data-close]");
      if (closeTarget) {
        closeModal(closeTarget.getAttribute("data-close"));
        return;
      }

      if (e.target.classList.contains("modal-backdrop")) {
        e.target.classList.add("hidden");
        return;
      }

      const copyBtn = e.target.closest("[data-copy-map]");
      if (copyBtn) {
        copyToClipboard(copyBtn.getAttribute("data-copy-map"));
        return;
      }

      const actionEl = e.target.closest("[data-action]");
      if (actionEl) {
        const act = actionEl.getAttribute("data-action");
        const id = actionEl.getAttribute("data-id");
        if (act === "detail") openDetailModal(id);
        else if (act === "senior-edit") {
          closeModal("manageModal");
          openFormModal(id);
        }
        return;
      }

      const zoomImg = e.target.closest("img[data-zoom]");
      if (zoomImg) {
        document.getElementById("lightboxImg").src = zoomImg.getAttribute("data-zoom");
        document.getElementById("lightbox").classList.remove("hidden");
        return;
      }

      const svcBtn = e.target.closest(".svc-chip");
      if (svcBtn) {
        svcBtn.classList.toggle("active");
        return;
      }

      const revertBtn = e.target.closest("[data-revert-id]");
      if (revertBtn) {
        const kind = revertBtn.getAttribute("data-revert-kind");
        const id = revertBtn.getAttribute("data-revert-id");
        if (kind === "add") state.drafts.added = state.drafts.added.filter((x) => x.id !== id);
        else if (kind === "update") delete state.drafts.updated[id];
        else if (kind === "delete") state.drafts.deleted = state.drafts.deleted.filter((x) => x !== id);
        saveDrafts();
        renderPublishModal();
        renderAll();
        showToast(t("toastReverted"));
        return;
      }

      if (e.target.id === "btnDiscardAll") {
        if (!confirm(t("confirmDiscard"))) return;
        state.drafts = { added: [], updated: {}, deleted: [] };
        saveDrafts();
        renderPublishModal();
        renderAll();
        return;
      }

      if (e.target.id === "btnConfirmPublish") {
        publishChangesToServer();
      }
    });

    document.getElementById("btnCloseLightbox").addEventListener("click", () => {
      document.getElementById("lightbox").classList.add("hidden");
    });

    document.getElementById("hostelForm").addEventListener("submit", handleFormSubmit);
    document.getElementById("btnDeleteInForm").addEventListener("click", handleDeleteCurrent);

    document.getElementById("btnExtractCoords").addEventListener("click", () => {
      resolveMapLink(document.getElementById("fMapLink").value);
    });

    document.getElementById("fMapLink").addEventListener("paste", (e) => {
      setTimeout(() => resolveMapLink(e.target.value), 0);
    });

    document.getElementById("btnUseGps").addEventListener("click", () => {
      if (!navigator.geolocation) {
        showToast(t("gpsDenied"), 3500);
        return;
      }
      showToast(t("gettingGps"), 3000);
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          updateCoordsUI(pos.coords.latitude, pos.coords.longitude, true);
          showToast(t("toastCoordsExtracted"));
        },
        () => showToast(t("gpsDenied"), 3500),
        { enableHighAccuracy: true, timeout: 10000 }
      );
    });

    document.getElementById("btnToggleManualCoords").addEventListener("click", () => {
      document.getElementById("manualCoordsRow").classList.toggle("hidden");
    });

    document.getElementById("btnToggleThumbUrl").addEventListener("click", () => {
      document.getElementById("fThumb").classList.toggle("hidden");
    });

    document.getElementById("btnToggleGalleryUrl").addEventListener("click", () => {
      document.getElementById("fGallery").classList.toggle("hidden");
    });

    document.getElementById("btnCopyFormCoords").addEventListener("click", () => {
      const lat = document.getElementById("fLat").value || CAMPUS_COORDS.lat;
      const lng = document.getElementById("fLng").value || CAMPUS_COORDS.lng;
      const name = document.getElementById("fName").value.trim();
      copyToClipboard(buildGoogleMapsUrl(lat, lng, name));
    });

    document.getElementById("fThumb").addEventListener("input", (e) => {
      renderThumbPreview(e.target.value);
    });

    document.getElementById("btnClearThumb").addEventListener("click", () => {
      const oldUrl = document.getElementById("fThumb").value.trim();
      deleteSessionUploadIfOwned(oldUrl);
      document.getElementById("fThumb").value = "";
      renderThumbPreview("");
    });

    document.getElementById("fThumbFile").addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      const oldUrl = document.getElementById("fThumb").value.trim();
      try {
        showToast(t("uploadingPhoto"));
        const url = await compressAndUploadImage(file);
        if (oldUrl && oldUrl !== url) deleteSessionUploadIfOwned(oldUrl);
        document.getElementById("fThumb").value = url;
        renderThumbPreview(url);
        showToast(t("toastUploadSuccess"));
      } catch (err) {
        showToast(t("toastUploadError") + err.message, 4000);
      } finally {
        e.target.value = "";
      }
    });

    document.getElementById("fGallery").addEventListener("input", () => {
      renderGalleryPreviews();
    });

    document.getElementById("fGalleryPreview").addEventListener("click", (e) => {
      const coverBtn = e.target.closest("[data-set-cover]");
      if (coverBtn) {
        const idx = Number(coverBtn.dataset.setCover);
        const urls = getGalleryUrls();
        const chosen = urls[idx];
        if (chosen) {
          document.getElementById("fThumb").value = chosen;
          renderThumbPreview(chosen);
          showToast(t("toastSetCover"));
        }
        return;
      }

      const btn = e.target.closest("[data-remove-gallery]");
      if (!btn) return;
      const idx = Number(btn.dataset.removeGallery);
      const urls = getGalleryUrls();
      const removedUrl = urls[idx];
      urls.splice(idx, 1);
      document.getElementById("fGallery").value = urls.join("\n");
      renderGalleryPreviews();
      if (removedUrl && !urls.includes(removedUrl) && document.getElementById("fThumb").value.trim() !== removedUrl) {
        deleteSessionUploadIfOwned(removedUrl);
      }
    });

    document.getElementById("fGalleryFiles").addEventListener("change", async (e) => {
      const selected = [...(e.target.files || [])];
      if (!selected.length) return;
      const existing = getGalleryUrls();
      const remaining = MAX_GALLERY_PHOTOS - existing.length - pendingUploads.length;
      if (remaining <= 0) {
        showToast(t("toastGalleryLimit"), 3500);
        e.target.value = "";
        return;
      }
      const files = selected.slice(0, remaining);
      if (selected.length > remaining) {
        showToast(t("toastGalleryLimit"), 3500);
      }

      const newPending = files.map((f, i) => ({
        id: `${Date.now()}-${i}`,
        file: f,
        blobUrl: URL.createObjectURL(f)
      }));
      pendingUploads.push(...newPending);
      renderGalleryPreviews();

      try {
        showToast(t("uploadingPhoto"));
        const uploadedUrls = [];
        for (const item of newPending) {
          try {
            const url = await compressAndUploadImage(item.file);
            uploadedUrls.push(url);
          } finally {
            URL.revokeObjectURL(item.blobUrl);
            pendingUploads = pendingUploads.filter((p) => p.id !== item.id);
            if (uploadedUrls.length) {
              const curr = getGalleryUrls();
              const next = [...curr, uploadedUrls[uploadedUrls.length - 1]].slice(0, MAX_GALLERY_PHOTOS);
              document.getElementById("fGallery").value = next.join("\n");
              uploadedUrls.length = 0;
            }
            renderGalleryPreviews();
          }
        }
        showToast(t("toastUploadSuccess"));
      } catch (err) {
        showToast(t("toastUploadError") + err.message, 4000);
      } finally {
        e.target.value = "";
      }
    });

    const installBtn = document.getElementById("btnInstallApp");
    const isStandalone = window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
    const isIos = /iphone|ipad|ipod/i.test(navigator.userAgent);

    if (!isStandalone && isIos) {
      installBtn.classList.remove("hidden");
    }

    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      deferredInstallPrompt = e;
      if (!isStandalone) installBtn.classList.remove("hidden");
    });

    window.addEventListener("appinstalled", () => {
      deferredInstallPrompt = null;
      installBtn.classList.add("hidden");
    });

    installBtn.addEventListener("click", async () => {
      if (deferredInstallPrompt) {
        deferredInstallPrompt.prompt();
        const choice = await deferredInstallPrompt.userChoice;
        if (choice.outcome === "accepted") {
          installBtn.classList.add("hidden");
        }
        deferredInstallPrompt = null;
      } else if (isIos) {
        showToast(t("iosInstallHint"), 6500);
      }
    });
  }

  async function compressAndUploadImage(file, maxDim = 1080, quality = 0.82) {
    const img = await new Promise((resolve, reject) => {
      const url = URL.createObjectURL(file);
      const image = new Image();
      image.onload = () => {
        URL.revokeObjectURL(url);
        resolve(image);
      };
      image.onerror = () => {
        URL.revokeObjectURL(url);
        reject(new Error("Invalid image"));
      };
      image.src = url;
    });

    let { width, height } = img;
    if (width > maxDim || height > maxDim) {
      if (width > height) {
        height = Math.round((height * maxDim) / width);
        width = maxDim;
      } else {
        width = Math.round((width * maxDim) / height);
        height = maxDim;
      }
    }

    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(img, 0, 0, width, height);

    let dataUrl = canvas.toDataURL("image/webp", quality);
    if (!dataUrl.startsWith("data:image/webp")) {
      dataUrl = canvas.toDataURL("image/jpeg", quality);
    }

    const res = await fetch(`${R2_WORKER_BASE}/upload`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ data_url: dataUrl, filename: file.name })
    });
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error(data.error || `HTTP ${res.status}`);
    if (data.delete_token && data.key) {
      sessionUploads.set(data.url, { key: data.key, delete_token: data.delete_token });
    }
    return data.url;
  }

  async function boot() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
    bindEvents();
    await loadPublicHostels();
    applyLanguage();
  }

  boot();
})();
