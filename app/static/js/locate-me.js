(function () {
  const btn = document.getElementById("locate-btn");
  const label = document.getElementById("locate-btn-label");
  const status = document.getElementById("locate-status");
  const dataEl = document.getElementById("city-coords-data");
  if (!btn || !dataEl) return;

  const cityCoords = JSON.parse(dataEl.textContent); // { "Mumbai": [19.07, 72.87], ... }
  const originalLabel = label.textContent;

  // Past this distance, the "nearest tracked city" is honestly not where the
  // visitor actually is (e.g. they're in an untracked city, or outside India) —
  // ask before redirecting instead of silently guessing.
  const CONFIRM_THRESHOLD_KM = 80;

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
    // city can only stay null if cityCoords were ever empty — guaranteed not to
    // be today (19 tracked cities), but the caller still checks for it rather
    // than trust that assumption silently.
    let best = null;
    let bestDist = Infinity;
    for (const city in cityCoords) {
      const [cLat, cLon] = cityCoords[city];
      const d = haversineKm(lat, lon, cLat, cLon);
      if (d < bestDist) {
        bestDist = d;
        best = city;
      }
    }
    return best === null ? null : { city: best, distanceKm: Math.round(bestDist) };
  }

  function showStatus(text) {
    status.hidden = false;
    status.textContent = text;
  }

  function goToCity(city) {
    window.location.href = `/city/${encodeURIComponent(city)}`;
  }

  function reset() {
    btn.disabled = false;
    label.textContent = originalLabel;
  }

  btn.addEventListener("click", () => {
    if (!("geolocation" in navigator)) {
      showStatus("Your browser doesn't support location detection — pick a city manually below.");
      return;
    }

    btn.disabled = true;
    label.textContent = "Finding your location…";
    status.hidden = true;

    navigator.geolocation.getCurrentPosition(
      (position) => {
        const { latitude, longitude } = position.coords;
        const match = nearestCity(latitude, longitude);
        reset();

        if (!match) {
          showStatus("Couldn't match your location to a tracked city — pick one manually below.");
          return;
        }
        const { city, distanceKm } = match;

        if (distanceKm <= CONFIRM_THRESHOLD_KM) {
          showStatus(`Detected near ${city} — opening its report…`);
          window.setTimeout(() => goToCity(city), 500);
          return;
        }

        // Too far to just guess — ask first, honestly, with the real distance.
        status.hidden = false;
        status.innerHTML = "";
        const msg = document.createElement("span");
        msg.textContent = `Your nearest tracked city is ${city}, about ${distanceKm} km away — that's probably not where you are. `;
        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "btn-secondary";
        openBtn.style.cssText = "padding:4px 10px; font-size:0.78rem; margin-right:6px;";
        openBtn.textContent = `Open ${city} anyway →`;
        openBtn.addEventListener("click", () => goToCity(city));
        status.appendChild(msg);
        status.appendChild(openBtn);
      },
      (error) => {
        reset();
        const reasons = {
          1: "Location permission was denied — pick a city manually below.",
          2: "Your location isn't available right now — pick a city manually below.",
          3: "Location detection timed out — pick a city manually below.",
        };
        showStatus(reasons[error.code] || "Couldn't detect your location — pick a city manually below.");
      },
      { timeout: 10000 }
    );
  });
})();
