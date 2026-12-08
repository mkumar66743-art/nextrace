// Admin report form: clicking the map fills latitude/longitude; choosing a city pans there.
// The text fields stay editable, so the form still works without a map.
(function () {
  "use strict";

  const root = document.getElementById("location-picker");
  if (!root) return;

  const byId = (id) => document.getElementById(id);
  const mapEl = byId("picker-map");
  const errorEl = byId("picker-error");
  const status = byId("picker-status");
  const city = byId("r-city");
  const latInput = byId("r-lat");
  const lngInput = byId("r-lng");
  const centreButton = byId("picker-centre");
  const cityCoords = JSON.parse(byId("city-coords-data").textContent);
  const INDIA = [22.5, 79.0];

  const pin = document.createElement("span");
  pin.className = "nx-pin";
  let map = null;

  function typedPoint() {
    if (!latInput.value.trim() || !lngInput.value.trim()) return null;
    const lat = Number(latInput.value);
    const lng = Number(lngInput.value);
    return Math.abs(lat) <= 90 && Math.abs(lng) <= 180 ? [lat, lng] : null;
  }

  function showPoint() {
    const point = typedPoint();
    status.textContent = point ? `Selected point: ${point[0]}, ${point[1]}` : "No point selected yet.";
    if (map) map.setPin(point);
  }

  function choose(lat, lng) {
    latInput.value = lat.toFixed(6);
    lngInput.value = lng.toFixed(6);
    showPoint();
  }

  function fail(message) {
    errorEl.textContent = `${message} You can still type the latitude and longitude.`;
    errorEl.hidden = false;
  }

  function leafletAdapter() {
    const leaflet = L.map(mapEl, { scrollWheelZoom: false }).setView(INDIA, 5);
    NxMaps.osmLayer().addTo(leaflet);
    leaflet.on("click", (event) => {
      const at = event.latlng.wrap();
      choose(at.lat, at.lng);
    });
    const icon = L.divIcon({ className: "nx-marker-wrap", html: pin, iconSize: [18, 18], iconAnchor: [9, 9] });
    let marker = null;
    return {
      setPin(point) {
        if (marker) marker.remove();
        marker = point ? L.marker(point, { icon, keyboard: false, interactive: false }).addTo(leaflet) : null;
      },
      view: (point, zoom) => leaflet.setView(point, zoom),
      centre() {
        const at = leaflet.getCenter().wrap();
        return [at.lat, at.lng];
      },
    };
  }

  function googleAdapter() {
    const gmap = new google.maps.Map(mapEl, {
      center: { lat: INDIA[0], lng: INDIA[1] },
      zoom: 5,
      streetViewControl: false,
      clickableIcons: false,
      draggableCursor: "crosshair",
    });
    gmap.addListener("click", (event) => choose(event.latLng.lat(), event.latLng.lng()));
    let marker = null;
    return {
      setPin(point) {
        if (marker) marker.remove();
        marker = point ? NxMaps.googleMarker(gmap, point[0], point[1], pin, 0, 0) : null;
      },
      view(point, zoom) {
        gmap.setCenter({ lat: point[0], lng: point[1] });
        gmap.setZoom(zoom);
      },
      centre: () => [gmap.getCenter().lat(), gmap.getCenter().lng()],
    };
  }

  function ready(adapter) {
    map = adapter;
    const point = typedPoint();
    if (point) map.view(point, 15);
    else if (cityCoords[city.value]) map.view(cityCoords[city.value], 12);
    showPoint();
    centreButton.disabled = false;
  }

  city.addEventListener("change", () => {
    if (map && cityCoords[city.value]) map.view(cityCoords[city.value], 12);
  });
  [latInput, lngInput].forEach((input) =>
    input.addEventListener("change", () => {
      showPoint();
      const point = typedPoint();
      if (map && point) map.view(point, 15);
    })
  );
  centreButton.addEventListener("click", () => {
    if (map) choose(...map.centre());
  });

  const googleKey = root.dataset.googleKey;
  if (googleKey) {
    NxMaps.loadGoogle(googleKey, () => ready(googleAdapter()), fail);
  } else if (window.L) {
    ready(leafletAdapter());
  } else {
    fail("The map library could not be loaded.");
  }
  showPoint();
})();
