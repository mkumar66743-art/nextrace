(function () {
  const canvas = document.getElementById("explorerScoreChart");
  const dataEl = document.getElementById("explorer-score-data");
  if (!canvas || !dataEl || typeof Chart === "undefined") return;

  const rows = JSON.parse(dataEl.textContent);
  if (!rows.length) return;

  // The table's "Rank" column ranks by total case volume, not Safety Score —
  // sort by score specifically so this chart reads as a clean ranking, then
  // reverse so it draws best-to-worst top-to-bottom (Chart.js draws horizontal
  // bars bottom-up by default).
  const sorted = rows.slice().sort((a, b) => a.safety.score - b.safety.score);

  new Chart(canvas, {
    type: "bar",
    data: {
      labels: sorted.map((r) => `${r.city} (${r.safety.grade})`),
      datasets: [{
        data: sorted.map((r) => r.safety.score),
        backgroundColor: sorted.map((r) => r.safety.color),
        borderRadius: 3,
      }],
    },
    options: {
      indexAxis: "y",
      responsive: true,
      plugins: { legend: { display: false } },
      scales: {
        x: { min: 0, max: 100, grid: { color: "rgba(22,35,47,0.08)" }, ticks: { color: "#51616f" } },
        y: { grid: { display: false }, ticks: { color: "#16232f" } },
      },
    },
  });
})();
