// Shared map plumbing for the crime map and the admin location picker:
// Google Maps when a key is configured, Leaflet + OpenStreetMap tiles otherwise.
(function () {
  "use strict";

  const LOAD_FAILED = "Google Maps could not be loaded. Check your connection and reload the page.";
  const AUTH_FAILED =
    "Google Maps rejected the API key. Check GOOGLE_MAPS_API_KEY, billing and the key's referrer restrictions.";

  function loadGoogle(key, onReady, onError) {
    // Google calls this global itself when the key is invalid or not allowed here.
    window.gm_authFailure = () => onError(AUTH_FAILED);
    window.nxGoogleMapsReady = () => {
      Promise.all([google.maps.importLibrary("core"), google.maps.importLibrary("maps")]).then(
        onReady,
        () => onError(LOAD_FAILED)
      );
    };
    const script = document.createElement("script");
    script.src =
      "https://maps.googleapis.com/maps/api/js?v=weekly&loading=async&callback=nxGoogleMapsReady&key=" +
      encodeURIComponent(key);
    script.async = true;
    script.onerror = () => onError(LOAD_FAILED);
    document.head.appendChild(script);
  }

  let HtmlOverlay = null;

  // Pins an HTML element to a coordinate on a Google map, the counterpart of a Leaflet divIcon.
  // dx/dy are a display-only pixel offset; the coordinate itself is never altered.
  function googleMarker(map, lat, lng, element, dx, dy) {
    if (!HtmlOverlay) {
      HtmlOverlay = class extends google.maps.OverlayView {
        constructor(position, node, x, y) {
          super();
          this.position = position;
          this.node = node;
          this.x = x;
          this.y = y;
        }
        onAdd() {
          this.node.classList.add("is-overlay");
          google.maps.OverlayView.preventMapHitsFrom(this.node);
          this.getPanes().overlayMouseTarget.appendChild(this.node);
        }
        draw() {
          const point = this.getProjection().fromLatLngToDivPixel(this.position);
          if (!point) return;
          this.node.style.left = point.x + this.x + "px";
          this.node.style.top = point.y + this.y + "px";
        }
        onRemove() {
          this.node.remove();
        }
      };
    }
    const overlay = new HtmlOverlay(new google.maps.LatLng(lat, lng), element, dx, dy);
    overlay.setMap(map);
    return { remove: () => overlay.setMap(null) };
  }

  function osmLayer() {
    return L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 19,
      subdomains: "abc",
    });
  }

  window.NxMaps = { loadGoogle, googleMarker, osmLayer };
})();
