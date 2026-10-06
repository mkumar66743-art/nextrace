(function () {
  const dataEl = document.getElementById("home-map-data");
  const mapDiv = document.getElementById("home-map");
  if (!dataEl || !mapDiv) return;

  const fallback = document.getElementById("home-map-fallback");
  function showFallback() {
    mapDiv.style.display = "none";
    if (fallback) fallback.style.display = "block";
  }

  if (typeof L === "undefined") {
    showFallback();
    return;
  }

  const cities = JSON.parse(dataEl.textContent);
  if (!cities.length) {
    showFallback();
    return;
  }

  const categoryDataEl = document.getElementById("home-map-category-data");
  const categoryMap = categoryDataEl ? JSON.parse(categoryDataEl.textContent) : {};
  const categorySelect = document.getElementById("crime-category-select");
  const heroTitle = document.getElementById("map-hero-title");
  const heroSub = document.getElementById("map-hero-sub");

  // zoomSnap: 0.1 lets fitBounds land on a precise fractional zoom instead of
  // snapping to the nearest whole number — without it, a small change in
  // container size/padding can jump a whole zoom level wider or tighter than
  // what's actually needed to frame India.
  const map = L.map(mapDiv, { scrollWheelZoom: false, zoomSnap: 0.1 }).setView([22.5, 79.0], 4.4);

  let tilesLoaded = false;
  const streetLayer = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    maxZoom: 12,
    subdomains: "abc",
  });
  streetLayer.on("load", () => { tilesLoaded = true; });
  streetLayer.on("tileerror", () => { if (!tilesLoaded) showFallback(); });
  streetLayer.addTo(map);

  const satelliteLayer = L.tileLayer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    {
      attribution: "Tiles &copy; Esri — Esri, Maxar, Earthstar Geographics, and the GIS User Community",
      maxZoom: 12,
    }
  );

  L.control.layers({ "Street": streetLayer, "Satellite": satelliteLayer }, null, { position: "topright" }).addTo(map);

  // One circle marker per city, kept by name so a category switch can restyle
  // them in place instead of tearing down and rebuilding 19 markers each time.
  const markers = {};
  // India's actual geographic extent (mainland + islands), not just the bounding
  // box of the 19 tracked cities — those cluster away from the Northeast, Kashmir,
  // and other states with no tracked metro, so fitting to city points alone used
  // to crop those states out of the default view entirely.
  const INDIA_BOUNDS = [[6.5, 68.0], [35.7, 97.5]];
  cities.forEach((c) => {
    const radius = 9 + (c.score / 100) * 9; // higher score -> slightly larger marker too
    const circle = L.circleMarker([c.lat, c.lon], {
      radius,
      fillColor: c.color,
      color: "#ffffff",
      weight: 2,
      fillOpacity: 0.92,
      className: c.is_hotspot ? "marker-hotspot" : "",
    }).addTo(map);

    circle.bindTooltip(tooltipHtml(c, null), { direction: "top", offset: [0, -4] });
    circle.on("click", () => {
      window.location.href = `/city/${encodeURIComponent(c.city)}`;
    });
    // addTo(map) above already fired Leaflet's "add" event synchronously, so a
    // listener for it here would never run — set the cursor directly instead.
    const el = circle.getElement();
    if (el) el.style.cursor = "pointer";

    markers[c.city] = circle;
  });

  map.fitBounds(INDIA_BOUNDS, { padding: [4, 4] });

  function tooltipHtml(overallCity, categoryRow) {
    if (!categoryRow) {
      return (
        `<strong>${overallCity.city}</strong> · ${overallCity.state}<br>Safety Score: ${overallCity.score}/100 (${overallCity.grade})` +
        (overallCity.is_hotspot ? "<br><strong>⚠ Elevated risk</strong>" : "")
      );
    }
    return (
      `<strong>${categoryRow.city}</strong> · ${categoryRow.state}<br>` +
      `${categoryRow.rate_per_lakh}/lakh · rank #${categoryRow.rank} of 19` +
      (categoryRow.is_hotspot ? "<br><strong>⚠ Elevated for this category</strong>" : "")
    );
  }

  // "Different crimes, click to change": real NCRB-derived per-category rates,
  // already computed server-side the same way the city report's category
  // breakdown is — this just recolors the existing markers, never re-fetches
  // or invents anything.
  if (categorySelect) {
    categorySelect.addEventListener("change", () => {
      const selected = categorySelect.value;
      const rows = selected === "__overall__" ? cities : categoryMap[selected];
      if (!rows) return;

      rows.forEach((row) => {
        const circle = markers[row.city];
        if (!circle) return;
        const radius = 9 + (row.score / 100) * 9;
        circle.setStyle({ radius, fillColor: row.color });
        const el = circle.getElement();
        if (el) el.classList.toggle("marker-hotspot", !!row.is_hotspot);
        circle.unbindTooltip();
        circle.bindTooltip(
          tooltipHtml(row, selected === "__overall__" ? null : row),
          { direction: "top", offset: [0, -4] }
        );
      });

      if (heroTitle && heroSub) {
        if (selected === "__overall__") {
          heroTitle.textContent = "India, by relative Safety Score";
          heroSub.innerHTML = 'Click any city to open its full 2026 report. Color and size reflect ' +
            'the Safety Score (0–100) — a comparison across these 19 cities only, not an absolute safety rating. ' +
            '<a href="/methodology">How it’s calculated →</a>';
        } else {
          heroTitle.textContent = `India, by relative ${selected} rate`;
          heroSub.innerHTML = `Click any city to open its full report. Color and size reflect each city's projected ` +
            `${selected} rate per lakh people for 2026 — relative to these 19 cities only. ` +
            '<a href="/methodology">How it’s calculated →</a>';
        }
      }
    });
  }

  // ---- Live location control: plot the visitor's actual position on the
  // map itself (a "you are here" dot), distinct from the homepage form's
  // "Use my location" button, which instead jumps straight to a city page.
  // Here the point is to see where you are relative to all 19 cities at once.
  function haversineKm(lat1, lon1, lat2, lon2) {
    const R = 6371;
    const toRad = (d) => (d * Math.PI) / 180;
    const dLat = toRad(lat2 - lat1);
    const dLon = toRad(lon2 - lon1);
    const a =
      Math.sin(dLat / 2) ** 2 +
      Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
    return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  function nearestCity(lat, lon) {
    let best = null;
    let bestDist = Infinity;
    cities.forEach((c) => {
      const d = haversineKm(lat, lon, c.lat, c.lon);
      if (d < bestDist) {
        bestDist = d;
        best = c;
      }
    });
    return best ? { city: best, distanceKm: Math.round(bestDist) } : null;
  }

  const LocateControl = L.Control.extend({
    options: { position: "topleft" },
    onAdd: function () {
      const container = L.DomUtil.create("div", "leaflet-bar locate-control");
      const btn = L.DomUtil.create("a", "locate-control-btn", container);
      btn.href = "#";
      btn.title = "Show my live location on this map";
      btn.setAttribute("aria-label", "Show my live location on this map");
      btn.innerHTML =
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/></svg>';

      L.DomEvent.disableClickPropagation(container);
      L.DomEvent.on(btn, "click", (e) => {
        L.DomEvent.preventDefault(e);
        if (btn.classList.contains("is-loading")) return;

        if (!("geolocation" in navigator)) {
          btn.title = "Your browser doesn't support location detection.";
          return;
        }

        btn.classList.add("is-loading");
        navigator.geolocation.getCurrentPosition(
          (position) => {
            btn.classList.remove("is-loading");
            const { latitude, longitude } = position.coords;
            plotLiveLocation(latitude, longitude);
          },
          () => {
            btn.classList.remove("is-loading");
            btn.title = "Couldn't get your location — check browser permissions.";
          },
          { timeout: 10000 }
        );
      });

      return container;
    },
  });
  map.addControl(new LocateControl());

  let liveMarker = null;
  function plotLiveLocation(lat, lon) {
    if (liveMarker) map.removeLayer(liveMarker);

    const icon = L.divIcon({
      className: "",
      html: '<span class="live-location-dot"><span class="live-location-pulse"></span></span>',
      iconSize: [18, 18],
      iconAnchor: [9, 9],
    });
    liveMarker = L.marker([lat, lon], { icon, zIndexOffset: 1000, interactive: true }).addTo(map);

    const match = nearestCity(lat, lon);
    const popupHtml = match
      ? `<strong>You are here</strong><br>Nearest tracked city: ${match.city.city}, about ${match.distanceKm} km away.` +
        `<br><a href="/city/${encodeURIComponent(match.city.city)}">Open ${match.city.city}'s report →</a>`
      : "<strong>You are here</strong>";
    liveMarker.bindPopup(popupHtml, { autoPan: false }).openPopup();

    map.flyTo([lat, lon], Math.max(map.getZoom(), 9), { duration: 0.8 });
  }

  window.setTimeout(() => map.invalidateSize(), 200);
  window.addEventListener("resize", () => map.invalidateSize());
})();
