(function () {
  const dataEl = document.getElementById("result-data");
  const mapDiv = document.getElementById("map");
  if (!dataEl || !mapDiv) return;

  const fallback = document.getElementById("map-fallback");
  function showFallback() {
    mapDiv.style.display = "none";
    if (fallback) fallback.style.display = "block";
  }

  if (typeof L === "undefined") {
    showFallback();
    return;
  }

  const data = JSON.parse(dataEl.textContent);
  const markers = data.mapMarkers;
  if (!markers || !markers.length) {
    showFallback();
    return;
  }

  const map = L.map(mapDiv, { scrollWheelZoom: false }).setView([22.5, 79.0], 4.6);

  let tilesLoaded = false;
  const tileLayer = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    maxZoom: 12,
    subdomains: "abc",
  });
  tileLayer.on("load", () => { tilesLoaded = true; });
  tileLayer.on("tileerror", () => { if (!tilesLoaded) showFallback(); });
  tileLayer.addTo(map);

  const values = markers.map((m) => m.total_predicted_cases);
  const min = Math.min(...values);
  const max = Math.max(...values);

  function colorFor(value) {
    const t = max === min ? 0.5 : (value - min) / (max - min);
    const stops = [
      { t: 0, c: [20, 87, 201] },
      { t: 0.5, c: [15, 122, 61] },
      { t: 1, c: [201, 106, 31] },
    ];
    let a = stops[0], b = stops[stops.length - 1];
    for (let i = 0; i < stops.length - 1; i++) {
      if (t >= stops[i].t && t <= stops[i + 1].t) { a = stops[i]; b = stops[i + 1]; break; }
    }
    const span = b.t - a.t || 1;
    const localT = (t - a.t) / span;
    const rgb = a.c.map((v, i) => Math.round(v + (b.c[i] - v) * localT));
    return `rgb(${rgb.join(",")})`;
  }

  // Each entry tracks its Leaflet layer alongside the source data so the region
  // filter below can show/hide markers and refit the view to just the visible set.
  const entries = markers.map((marker) => {
    const t = max === min ? 0.5 : (marker.total_predicted_cases - min) / (max - min);
    const radius = 7 + t * 14;
    const circle = L.circleMarker([marker.lat, marker.lon], {
      radius: marker.is_selected ? radius + 4 : radius,
      fillColor: colorFor(marker.total_predicted_cases),
      color: marker.is_selected ? "#16232f" : "rgba(22,35,47,0.35)",
      weight: marker.is_selected ? 2.5 : 1,
      fillOpacity: 0.85,
      className: marker.is_hotspot ? "marker-hotspot" : "",
    }).addTo(map);

    circle.bindPopup(
      `<strong>${marker.city}</strong> · ${marker.state}<br>${Math.round(marker.total_predicted_cases).toLocaleString("en-IN")} projected cases (2026)` +
        (marker.is_hotspot ? "<br><strong>⚠ Elevated risk (Safety Score grade D/F)</strong>" : ""),
      { autoPan: false }
    );
    const el = circle.getElement();
    if (el) el.style.cursor = "pointer";

    return { marker, circle };
  });

  function applyZoneFilter(zone) {
    const visible = [];
    entries.forEach(({ marker, circle }) => {
      const matches = zone === "All" || marker.zone === zone;
      if (matches) {
        if (!map.hasLayer(circle)) circle.addTo(map);
        visible.push([marker.lat, marker.lon]);
      } else if (map.hasLayer(circle)) {
        map.removeLayer(circle);
      }
    });
    if (visible.length > 1) {
      map.fitBounds(visible, { padding: [28, 28], maxZoom: zone === "All" ? 6 : 8 });
    } else if (visible.length === 1) {
      map.setView(visible[0], 8);
    }
    const selected = entries.find(({ marker }) => marker.is_selected && (zone === "All" || marker.zone === zone));
    if (selected) selected.circle.openPopup();
  }

  applyZoneFilter("All");

  const regionButtons = document.querySelectorAll(".region-btn");
  regionButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      regionButtons.forEach((b) => b.classList.toggle("is-active", b === btn));
      applyZoneFilter(btn.dataset.zone);
    });
  });

  // The map section is part of the normal page flow (no hidden tab), but it can
  // still start below the fold, and some browsers measure a not-yet-laid-out
  // container at 0 size on the very first paint. A fixed timeout is a guess —
  // this re-measures for real the moment the map actually scrolls into view
  // (and again on resize), which is the one signal that's always correct.
  window.setTimeout(() => map.invalidateSize(), 250); // cheap first-pass correction
  if ("IntersectionObserver" in window) {
    const visibilityObserver = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) map.invalidateSize();
        });
      },
      { threshold: 0.1 }
    );
    visibilityObserver.observe(mapDiv);
  }
  window.addEventListener("resize", () => map.invalidateSize());
})();
