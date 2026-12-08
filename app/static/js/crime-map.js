// Crime map page: filters, incident markers, hotspot circles, side panel and 15 s polling.
// Every value from the API is written with textContent, never as HTML.
(function () {
  "use strict";

  const root = document.getElementById("crime-map-app");
  if (!root) return;

  const POLL_MS = 15000;
  const INDIA = { lat: 22.5, lng: 79.0, zoom: 5 };
  const PAGE_SIZE = 100;
  const MARKER_SIZE = 28;
  const STATUSES = ["RED", "YELLOW", "GREEN"];

  const byId = (id) => document.getElementById(id);
  const googleKey = root.dataset.googleKey;
  const apiUrl = root.dataset.api;
  const glyphs = JSON.parse(byId("crime-map-glyphs").textContent);

  const form = byId("map-filters");
  const mapEl = byId("crime-map");
  const mapError = byId("map-error");
  const loadError = byId("load-error");
  const emptyMessage = byId("map-empty");
  const summary = byId("map-summary");
  const updated = byId("map-updated");
  const sideTitle = byId("side-title");
  const sideNote = byId("side-note");
  const list = byId("side-list");
  const moreButton = byId("side-more");
  const viewButtons = Array.from(root.querySelectorAll("[data-view]"));

  const state = {
    data: null,
    signature: "", // query + response body currently on screen
    request: 0,
    needsFit: true, // move the view on first load and after a filter change, never on a poll
    view: "areas",
    limit: PAGE_SIZE,
    offsets: new Map(),
    groups: new Map(), // area key -> incidents
    open: null, // { kind, key, box, opener, snapshot }
  };
  const markers = new Map(); // incident id -> { button, handle, place }
  let map = null;

  // ---- small helpers -------------------------------------------------------

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
  const areaKey = (item) => `${item.city}|${item.area.toLowerCase()}`;
  const glyphFor = (type) => glyphs[type] || type.charAt(0);
  const searchTerm = () => form.elements.q.value.trim();

  function statusBadge(status) {
    if (!STATUSES.includes(status)) return el("span", "nx-status", "n/a");
    return el("span", `nx-status nx-status-${status.toLowerCase()}`, status);
  }

  function severityDot(severity) {
    const dot = el("span", "nx-dot");
    dot.dataset.severity = severity.toLowerCase();
    dot.setAttribute("aria-hidden", "true");
    return dot;
  }

  function showMapError(message) {
    mapError.textContent = `${message} The area statistics and incident list still work.`;
    mapError.hidden = false;
  }

  // ---- popup content -------------------------------------------------------

  function addFact(listEl, label, ...value) {
    const detail = el("dd");
    detail.append(...value);
    listEl.append(el("dt", "", label), detail);
  }

  function incidentContent(item) {
    const nodes = [];
    if (item.sample) nodes.push(el("span", "nx-tag nx-tag-sample", "Sample"));
    nodes.push(el("h3", "", item.type), el("p", "nx-popup-place", `${item.area}, ${item.city}`));
    const facts = el("dl", "nx-facts");
    addFact(facts, "Date and time", item.when);
    addFact(facts, "Severity", severityDot(item.severity), item.severity);
    addFact(facts, "Alert status", statusBadge(item.status));
    nodes.push(facts, el("p", "nx-popup-desc", item.description));
    if (item.approximate) {
      nodes.push(el("p", "nx-popup-approx", "Approximate location: shown within about 1 km to protect those involved."));
    }
    return nodes;
  }

  function areaContent(area, incidents) {
    const nodes = [];
    if (area.hotspot) nodes.push(el("span", "nx-tag nx-tag-hot", "Crime-prone area"));
    nodes.push(el("h3", "", area.area), el("p", "nx-popup-place", area.city));
    const facts = el("dl", "nx-facts");
    addFact(facts, "Incidents", String(area.count));
    addFact(facts, "High severity", String(area.high));
    addFact(facts, "Most common", area.top_type);
    addFact(facts, "Alert status", statusBadge(area.status));
    const items = el("ul", "nx-popup-list");
    incidents.forEach((item) => {
      const button = el("button", "nx-link-button", `${item.type}, ${item.when}`);
      button.type = "button";
      button.addEventListener("click", () => showIncident(item.id, { move: true }));
      const row = el("li");
      row.append(button);
      items.append(row);
    });
    nodes.push(facts, items);
    return nodes;
  }

  function lookup(kind, key) {
    if (kind === "incident") {
      const item = state.data.incidents.find((i) => i.id === key);
      return item ? { item } : null;
    }
    const area = state.data.areas.find((a) => areaKey(a) === key);
    return area ? { area, incidents: state.groups.get(key) || [] } : null;
  }

  // Updates the open popup in place, so a poll never closes it or pans the map.
  function fillPopup() {
    const open = state.open;
    if (!open) return;
    const found = lookup(open.kind, open.key);
    const snapshot = found ? JSON.stringify(found) : "gone";
    if (snapshot === open.snapshot) return;
    open.snapshot = snapshot;
    const hadFocus = open.box.contains(document.activeElement);
    let nodes;
    if (!found) nodes = [el("p", "", "This entry is no longer on the map.")];
    else if (open.kind === "incident") nodes = incidentContent(found.item);
    else nodes = areaContent(found.area, found.incidents);
    open.box.replaceChildren(...nodes);
    if (hadFocus) open.box.focus({ preventScroll: true });
  }

  function present(kind, key, point, offset, opener) {
    if (!map) return;
    const previous = state.open;
    const box = el("div", "nx-popup");
    box.tabIndex = -1;
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", kind === "incident" ? "Incident details" : "Area details");
    box.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      map.closePopup();
    });
    // Opened from inside another popup: keep the original opener for focus return.
    state.open = { kind, key, box, opener: opener || (previous && previous.opener), snapshot: "" };
    fillPopup();
    map.openPopup(point.lat, point.lng, box, offset[0], offset[1]);
    window.setTimeout(() => {
      if (box.isConnected) box.focus({ preventScroll: true });
    }, 150);
  }

  function onPopupClosed() {
    const open = state.open;
    if (!open) return;
    state.open = null;
    const active = document.activeElement;
    const focusWasInPopup = !active || active === document.body || active.closest(".leaflet-popup, .gm-style-iw-c");
    if (focusWasInPopup && open.opener && open.opener.isConnected) open.opener.focus({ preventScroll: true });
  }

  function revealMap() {
    const box = mapEl.getBoundingClientRect();
    if (box.top >= 0 && box.bottom <= window.innerHeight) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    mapEl.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "center" });
  }

  function showIncident(id, { move, opener }) {
    const found = lookup("incident", id);
    if (!found || !map) return;
    if (move) {
      map.focus(found.item.lat, found.item.lng, 15);
      revealMap();
    }
    present("incident", id, found.item, state.offsets.get(id) || [0, 0], opener);
  }

  function showArea(key, opener) {
    const found = lookup("area", key);
    if (!found || !map) return;
    map.fit(found.incidents.map((i) => [i.lat, i.lng]), 15);
    revealMap();
    present("area", key, found.area, [0, 0], opener);
  }

  // ---- map adapters --------------------------------------------------------

  function leafletAdapter() {
    const leaflet = L.map(mapEl, { scrollWheelZoom: false }).setView([INDIA.lat, INDIA.lng], INDIA.zoom);
    const tiles = NxMaps.osmLayer();
    let tilesLoaded = false;
    tiles.on("tileload", () => {
      if (!tilesLoaded) mapError.hidden = true;
      tilesLoaded = true;
    });
    tiles.on("tileerror", () => {
      if (!tilesLoaded) showMapError("Map tiles could not be loaded.");
    });
    tiles.addTo(leaflet);

    const popup = L.popup({ maxWidth: 300, autoPanPadding: [24, 24] });
    const circles = L.layerGroup().addTo(leaflet);
    leaflet.on("popupclose", (event) => {
      if (event.popup === popup) onPopupClosed();
    });

    return {
      addMarker(lat, lng, element, dx, dy) {
        const icon = L.divIcon({
          className: "nx-marker-wrap",
          html: element,
          iconSize: [MARKER_SIZE, MARKER_SIZE],
          iconAnchor: [MARKER_SIZE / 2 - dx, MARKER_SIZE / 2 - dy],
        });
        const marker = L.marker([lat, lng], { icon, keyboard: false }).addTo(leaflet);
        return { remove: () => marker.remove() };
      },
      setCircles(specs, color) {
        circles.clearLayers();
        specs.forEach((spec) => {
          L.circle([spec.lat, spec.lng], {
            radius: spec.radius,
            color,
            weight: 2,
            dashArray: "6 5",
            fillColor: color,
            fillOpacity: 0.1,
          })
            .on("click", spec.onClick)
            .addTo(circles);
        });
      },
      openPopup(lat, lng, content, dx, dy) {
        popup.options.offset = L.point(dx, dy - MARKER_SIZE / 2);
        popup.setLatLng([lat, lng]).setContent(content).openOn(leaflet);
      },
      closePopup: () => leaflet.closePopup(popup),
      focus(lat, lng, zoom) {
        leaflet.setView([lat, lng], zoom, { animate: false });
      },
      fit(points, maxZoom) {
        leaflet.fitBounds(L.latLngBounds(points), { maxZoom, padding: [40, 40], animate: false });
      },
    };
  }

  function googleAdapter() {
    const gmap = new google.maps.Map(mapEl, {
      center: { lat: INDIA.lat, lng: INDIA.lng },
      zoom: INDIA.zoom,
      streetViewControl: false,
      clickableIcons: false,
    });
    const info = new google.maps.InfoWindow({ maxWidth: 320 });
    info.addListener("closeclick", onPopupClosed);
    info.addListener("close", onPopupClosed);
    let circles = [];

    function focus(lat, lng, zoom) {
      gmap.setCenter({ lat, lng });
      gmap.setZoom(zoom);
    }

    return {
      addMarker: (lat, lng, element, dx, dy) => NxMaps.googleMarker(gmap, lat, lng, element, dx, dy),
      setCircles(specs, color) {
        circles.forEach((circle) => circle.setMap(null));
        circles = specs.map((spec) => {
          const circle = new google.maps.Circle({
            map: gmap,
            center: { lat: spec.lat, lng: spec.lng },
            radius: spec.radius,
            strokeColor: color,
            strokeWeight: 2,
            fillColor: color,
            fillOpacity: 0.1,
          });
          circle.addListener("click", spec.onClick);
          return circle;
        });
      },
      openPopup(lat, lng, content, dx, dy) {
        info.setOptions({ pixelOffset: new google.maps.Size(dx, dy - MARKER_SIZE / 2) });
        info.setContent(content);
        info.setPosition({ lat, lng });
        info.open({ map: gmap, shouldFocus: false });
      },
      closePopup() {
        info.close();
        onPopupClosed();
      },
      focus,
      fit(points, maxZoom) {
        const bounds = new google.maps.LatLngBounds();
        points.forEach(([lat, lng]) => bounds.extend({ lat, lng }));
        const span = bounds.toSpan();
        // fitBounds has no zoom ceiling, so a tight cluster is centred at maxZoom instead.
        if (span.lat() < 0.01 && span.lng() < 0.01) {
          focus(bounds.getCenter().lat(), bounds.getCenter().lng(), maxZoom);
        } else {
          gmap.fitBounds(bounds, 40);
        }
      },
    };
  }

  // ---- rendering -----------------------------------------------------------

  // Display-only: incidents sharing one coordinate are fanned out by a few pixels so each
  // stays clickable. The oldest keeps the true spot, so new reports never shift older ones.
  function pixelOffsets(incidents) {
    const seen = new Map();
    const offsets = new Map();
    [...incidents]
      .sort((a, b) => a.id - b.id)
      .forEach((item) => {
        const spot = `${item.lat.toFixed(5)},${item.lng.toFixed(5)}`;
        const n = seen.get(spot) || 0;
        seen.set(spot, n + 1);
        const radius = 20 * Math.sqrt(n);
        const angle = n * 2.39996; // golden angle
        offsets.set(item.id, [Math.round(radius * Math.cos(angle)), Math.round(radius * Math.sin(angle))]);
      });
    return offsets;
  }

  function renderMarkers(incidents) {
    const live = new Set();
    incidents.forEach((item) => {
      live.add(item.id);
      let entry = markers.get(item.id);
      if (!entry) {
        const button = el("button", "nx-marker");
        button.type = "button";
        button.addEventListener("click", (event) => {
          event.stopPropagation();
          showIncident(item.id, { move: false, opener: button });
        });
        entry = { button, handle: null, place: "" };
        markers.set(item.id, entry);
      }
      const label =
        `${item.type}, ${item.severity} severity, ${item.area}, ${item.city}, ${item.when}` +
        (item.sample ? ", sample" : "");
      entry.button.textContent = glyphFor(item.type);
      entry.button.dataset.severity = item.severity.toLowerCase();
      entry.button.title = label;
      entry.button.setAttribute("aria-label", label);

      const [dx, dy] = state.offsets.get(item.id);
      const place = [item.lat, item.lng, dx, dy].join();
      if (place !== entry.place) {
        if (entry.handle) entry.handle.remove();
        entry.handle = map.addMarker(item.lat, item.lng, entry.button, dx, dy);
        entry.place = place;
      }
    });
    markers.forEach((entry, id) => {
      if (live.has(id)) return;
      entry.handle.remove();
      markers.delete(id);
    });
  }

  function metresBetween(a, b) {
    const north = (b.lat - a.lat) * 111320;
    const east = (b.lng - a.lng) * 111320 * Math.cos((a.lat * Math.PI) / 180);
    return Math.hypot(north, east);
  }

  function hotspotCircles() {
    return state.data.areas
      .filter((area) => area.hotspot)
      .map((area) => {
        const key = areaKey(area);
        const spread = Math.max(0, ...(state.groups.get(key) || []).map((i) => metresBetween(area, i)));
        return { lat: area.lat, lng: area.lng, radius: Math.max(600, spread + 300), onClick: () => showArea(key) };
      });
  }

  function areaRow(area) {
    const key = areaKey(area);
    const button = el("button", "nx-item" + (area.hotspot ? " is-hotspot" : ""));
    button.type = "button";
    button.dataset.key = `area:${key}`;
    const head = el("span", "nx-item-head");
    head.append(el("strong", "", area.area));
    if (area.hotspot) head.append(el("span", "nx-tag nx-tag-hot", "Crime-prone"));
    const foot = el("span", "nx-item-head muted-sm", "Alert status");
    foot.append(statusBadge(area.status));
    button.append(
      head,
      el("span", "muted-sm", `${area.city} · ${plural(area.count, "incident")} · ${area.high} high`),
      el("span", "muted-sm", `Most common: ${area.top_type}`),
      foot
    );
    button.addEventListener("click", () => showArea(key, button));
    return button;
  }

  function incidentRow(item) {
    const button = el("button", "nx-item nx-item-incident");
    button.type = "button";
    button.dataset.key = `incident:${item.id}`;
    const glyph = el("span", "nx-glyph", glyphFor(item.type));
    glyph.dataset.severity = item.severity.toLowerCase();
    glyph.setAttribute("aria-hidden", "true");
    const body = el("span", "nx-item-body");
    const head = el("span", "nx-item-head");
    head.append(el("strong", "", item.type));
    if (item.sample) head.append(el("span", "nx-tag nx-tag-sample", "Sample"));
    body.append(
      head,
      el("span", "", `${item.area}, ${item.city}`),
      el("span", "muted-sm", `${item.when} · ${item.severity} severity`)
    );
    button.append(glyph, body);
    button.addEventListener("click", () => showIncident(item.id, { move: true, opener: button }));
    return button;
  }

  function renderList() {
    const data = state.data;
    if (!data) return;
    const focusedKey = list.contains(document.activeElement) ? document.activeElement.dataset.key : null;
    const areasView = state.view === "areas";
    const term = searchTerm();

    if (areasView) {
      sideTitle.textContent = "Area statistics";
      sideNote.textContent = "Areas with 3 or more matching incidents are marked crime-prone.";
    } else {
      sideTitle.textContent = term ? `Matches for “${term}”` : "Incidents";
      sideNote.textContent = "Newest first. Select one to see it on the map.";
    }

    const rows = areasView ? data.areas.map(areaRow) : data.incidents.slice(0, state.limit).map(incidentRow);
    list.replaceChildren(
      ...rows.map((row) => {
        const item = el("li");
        item.append(row);
        return item;
      })
    );
    if (!rows.length) list.append(el("li", "muted-sm", "Nothing to list."));
    moreButton.hidden = areasView || data.incidents.length <= state.limit;

    if (focusedKey) {
      const again = Array.from(list.querySelectorAll("[data-key]")).find((node) => node.dataset.key === focusedKey);
      if (again) again.focus({ preventScroll: true });
    }
  }

  function renderSummary() {
    const data = state.data;
    const total = data.incidents.length;
    byId("total-high").textContent = data.by_severity.High;
    byId("total-medium").textContent = data.by_severity.Medium;
    byId("total-low").textContent = data.by_severity.Low;
    byId("total-all").textContent = total;

    summary.textContent =
      `${plural(total, "incident")} in ${plural(data.areas.length, "area")}.` +
      (data.truncated ? " Only the newest are shown; narrow the filters to see the rest." : "");

    emptyMessage.hidden = total > 0;
    if (total === 0) {
      const filtered = Array.from(new FormData(form).values()).some((value) => value.trim());
      const term = searchTerm();
      if (term) emptyMessage.textContent = `No incidents found for “${term}”. Check the spelling or reset the filters.`;
      else if (filtered) emptyMessage.textContent = "No incidents match these filters. Try a wider date range or reset.";
      else emptyMessage.textContent = "No verified incidents have been published yet.";
    }
  }

  function render() {
    const data = state.data;
    if (!data) return;
    state.offsets = pixelOffsets(data.incidents);
    state.groups = new Map();
    data.incidents.forEach((item) => {
      const key = areaKey(item);
      if (!state.groups.has(key)) state.groups.set(key, []);
      state.groups.get(key).push(item);
    });
    if (data.incidents.some((item) => item.sample)) byId("sample-banner").hidden = false;

    renderSummary();
    renderList();
    if (map) {
      renderMarkers(data.incidents);
      const color = getComputedStyle(document.documentElement).getPropertyValue("--danger").trim();
      map.setCircles(hotspotCircles(), color);
      if (state.needsFit) {
        if (data.incidents.length) map.fit(data.incidents.map((i) => [i.lat, i.lng]), searchTerm() ? 15 : 12);
        state.needsFit = false;
      }
    }
    fillPopup();
  }

  // ---- data ----------------------------------------------------------------

  function load() {
    const params = new URLSearchParams();
    new FormData(form).forEach((value, name) => {
      if (value.trim()) params.set(name, value.trim());
    });
    const query = params.toString();
    const request = ++state.request;

    fetch(query ? `${apiUrl}?${query}` : apiUrl, { headers: { Accept: "application/json" }, cache: "no-store" })
      .then((response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.text();
      })
      .then(
        (body) => {
          if (request !== state.request) return;
          loadError.hidden = true;
          updated.textContent = `Last checked ${new Date().toLocaleTimeString("en-IN")} · refreshes every 15 s`;
          const signature = `${query}\n${body}`;
          if (signature === state.signature) return;
          state.signature = signature;
          state.data = JSON.parse(body);
          render();
        },
        () => {
          if (request !== state.request || !loadError.hidden) return;
          loadError.textContent = state.data
            ? "Could not refresh. The results below may be out of date; retrying every 15 seconds."
            : "Could not load incidents. Retrying every 15 seconds.";
          loadError.hidden = false;
          if (!state.data) summary.textContent = "Incidents not loaded.";
        }
      );
  }

  // ---- controls ------------------------------------------------------------

  function setView(view) {
    state.view = view;
    viewButtons.forEach((button) => {
      const active = button.dataset.view === view;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    renderList();
  }

  function applyFilters() {
    if (state.open && map) {
      state.open = null;
      map.closePopup();
    }
    state.needsFit = true;
    state.limit = PAGE_SIZE;
    state.signature = ""; // re-render even if a poll already fetched the same result
    load();
  }

  let debounce = null;
  function schedule(delay) {
    window.clearTimeout(debounce);
    debounce = window.setTimeout(applyFilters, delay);
  }

  form.addEventListener("input", (event) => {
    if (event.target.name !== "q") return;
    if (searchTerm()) setView("incidents");
    schedule(400);
  });
  form.addEventListener("change", (event) => {
    if (event.target.name !== "q") schedule(event.target.type === "date" ? 400 : 0);
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (searchTerm()) setView("incidents");
    schedule(0);
  });
  byId("map-reset").addEventListener("click", () => {
    form.reset();
    setView("areas");
    schedule(0);
  });
  viewButtons.forEach((button) => button.addEventListener("click", () => setView(button.dataset.view)));
  moreButton.addEventListener("click", () => {
    state.limit += PAGE_SIZE;
    renderList();
  });

  // ---- start ---------------------------------------------------------------

  if (googleKey) {
    NxMaps.loadGoogle(
      googleKey,
      () => {
        map = googleAdapter();
        render();
      },
      showMapError
    );
  } else if (window.L) {
    map = leafletAdapter();
  } else {
    showMapError("The map library could not be loaded. Check your connection and reload the page.");
  }

  load();
  window.setInterval(() => {
    if (!document.hidden) load();
  }, POLL_MS);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) load();
  });
})();
