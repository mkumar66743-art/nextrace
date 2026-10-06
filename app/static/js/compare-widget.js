(function () {
  const select = document.getElementById("compare-widget-city");
  const out = document.getElementById("compare-widget-result");
  const dataEl = document.getElementById("result-data");
  if (!select || !out || !dataEl) return;

  const current = JSON.parse(dataEl.textContent).current;

  function fmt(n) {
    return Math.round(n).toLocaleString("en-IN");
  }

  function renderComparison(other) {
    const higher = other.total_predicted_cases > current.total_predicted_cases;
    return `
      <table class="compare-widget-table">
        <thead><tr><th scope="col"></th><th scope="col">${current.city}</th><th scope="col">${other.city}</th></tr></thead>
        <tbody>
          <tr><td>Projected cases (${current.city === other.city ? "" : "2026"})</td>
              <td class="num">${fmt(current.total_predicted_cases)}</td>
              <td class="num">${fmt(other.total_predicted_cases)}${higher ? " ↑" : " ↓"}</td></tr>
          <tr><td>Projected population (lakhs)</td>
              <td class="num">${current.projected_population_lakhs.toFixed(2)}</td>
              <td class="num">${other.projected_population_lakhs.toFixed(2)}</td></tr>
          <tr><td>Most common category</td>
              <td>${current.top_category}</td>
              <td>${other.crime_breakdown[0] ? other.crime_breakdown[0].crime_head : "—"}</td></tr>
        </tbody>
      </table>`;
  }

  select.addEventListener("change", async () => {
    const city = select.value;
    if (!city) {
      out.innerHTML = "";
      return;
    }
    out.innerHTML = '<p class="muted-sm">Loading…</p>';
    try {
      const res = await fetch(`/api/predict?city=${encodeURIComponent(city)}`);
      if (!res.ok) throw new Error("request failed");
      const other = await res.json();
      out.innerHTML = renderComparison(other);
    } catch (e) {
      out.innerHTML = '<p class="muted-sm">Could not load that comparison right now — try again, or use the full <a href="/compare">Compare Cities</a> tool.</p>';
    }
  });
})();
