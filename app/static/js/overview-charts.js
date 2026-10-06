(function () {
  const dataEl = document.getElementById("overview-data");
  if (!dataEl) return;
  const data = JSON.parse(dataEl.textContent);

  const palette = ["#0b2d5c", "#c96a1f", "#0f9d58", "#1457c9", "#8a4500", "#2f6fb0", "#b3261e", "#6b4ea0", "#0e8a7a", "#a0522d"];
  const gridColor = "rgba(22,35,47,0.08)";
  const tickColor = "#51616f";

  const categoryCanvas = document.getElementById("nationalCategoryChart");
  if (categoryCanvas && data.categoryBreakdown && data.categoryBreakdown.length) {
    new Chart(categoryCanvas, {
      type: "bar",
      data: {
        labels: data.categoryBreakdown.map((r) => r.crime_head),
        datasets: [{ data: data.categoryBreakdown.map((r) => r.predicted_cases), backgroundColor: palette, borderRadius: 3 }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        plugins: { legend: { display: false } },
        scales: {
          x: { grid: { color: gridColor }, ticks: { color: tickColor } },
          y: { grid: { display: false }, ticks: { color: "#16232f" } },
        },
      },
    });
  }

  const stateScoreCanvas = document.getElementById("stateScoreChart");
  if (stateScoreCanvas && data.states && data.states.length) {
    // Already ranked best-to-worst server-side; reverse so the chart reads
    // top-to-bottom the same way the list below it does (Chart.js draws
    // horizontal bars bottom-up by default).
    const states = data.states.slice().reverse();
    new Chart(stateScoreCanvas, {
      type: "bar",
      data: {
        labels: states.map((s) => `${s.state} (${s.grade})`),
        datasets: [{ data: states.map((s) => s.score), backgroundColor: states.map((s) => s.color), borderRadius: 4 }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        plugins: { legend: { display: false } },
        scales: {
          x: { min: 0, max: 100, grid: { color: gridColor }, ticks: { color: tickColor } },
          y: { grid: { display: false }, ticks: { color: "#16232f", font: { weight: "600" } } },
        },
      },
    });
  }

  const historyCanvas = document.getElementById("nationalHistoryChart");
  if (historyCanvas && data.history && data.history.length) {
    new Chart(historyCanvas, {
      type: "line",
      data: {
        labels: data.history.map((r) => String(r.year)),
        datasets: [{
          label: "Reported cases (all tracked cities)",
          data: data.history.map((r) => r.cases),
          borderColor: "#0f9d58",
          backgroundColor: "rgba(15,157,88,0.12)",
          borderWidth: 2,
          pointBackgroundColor: "#0f9d58",
          pointRadius: 4,
          fill: true,
          tension: 0.15,
        }],
      },
      options: {
        responsive: true,
        plugins: { legend: { display: false } },
        scales: {
          x: { grid: { display: false }, ticks: { color: "#16232f" } },
          y: { grid: { color: gridColor }, ticks: { color: tickColor }, beginAtZero: true },
        },
      },
    });
  }
})();
