(function () {
  const dataEl = document.getElementById("result-data");
  if (!dataEl) return;
  const data = JSON.parse(dataEl.textContent);

  const palette = ["#0b2d5c", "#c96a1f", "#0f9d58", "#1457c9", "#8a4500", "#2f6fb0", "#b3261e", "#6b4ea0", "#0e8a7a", "#a0522d"];
  const gridColor = "rgba(22,35,47,0.08)";
  const tickColor = "#51616f";

  // Nothing on this page is hidden behind a tab anymore — every section is just
  // part of the normal scrollable page, so every chart can build immediately.

  const barCanvas = document.getElementById("barChart");
  const doughnutCanvas = document.getElementById("doughnutChart");
  if (barCanvas && doughnutCanvas) {
    const labels = data.breakdown.map((row) => row.crime_head);
    const cases = data.breakdown.map((row) => row.predicted_cases);

    new Chart(barCanvas, {
      type: "bar",
      data: { labels, datasets: [{ label: "Predicted cases", data: cases, backgroundColor: palette, borderRadius: 3 }] },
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

    new Chart(doughnutCanvas, {
      type: "doughnut",
      data: { labels, datasets: [{ data: cases, backgroundColor: palette, borderWidth: 1, borderColor: "#ffffff" }] },
      options: {
        responsive: true,
        plugins: { legend: { position: "bottom", labels: { color: tickColor, boxWidth: 12, font: { size: 10 } } } },
      },
    });
  }

  const historyCanvas = document.getElementById("historyChart");
  if (historyCanvas) {
    function rowsFor(categoryKey) {
      if (categoryKey === "__all__") return data.history || [];
      return (data.categoryHistory && data.categoryHistory[categoryKey]) || [];
    }

    let trendsChart = null;

    function renderNoData(label) {
      let msg = document.getElementById("trend-no-data");
      if (!msg) {
        msg = document.createElement("p");
        msg.id = "trend-no-data";
        msg.className = "muted-sm";
        historyCanvas.parentNode.insertBefore(msg, historyCanvas);
      }
      msg.textContent = `No real NCRB data available for "${label}" for this city.`;
      msg.style.display = "block";
      historyCanvas.style.display = "none";
    }

    function hideNoData() {
      const msg = document.getElementById("trend-no-data");
      if (msg) msg.style.display = "none";
      historyCanvas.style.display = "";
    }

    const initialRows = rowsFor("__all__");
    if (initialRows.length) {
      trendsChart = new Chart(historyCanvas, {
        type: "line",
        data: {
          labels: initialRows.map((row) => String(row.year)),
          datasets: [{
            label: "Reported cases (all categories)",
            data: initialRows.map((row) => row.cases),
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
    } else {
      renderNoData("all categories");
    }

    const select = document.getElementById("trend-category");
    if (select) {
      select.addEventListener("change", () => {
        const rows = rowsFor(select.value);
        const label = select.value === "__all__" ? "all categories" : select.value;
        if (!rows.length) {
          renderNoData(label);
          return;
        }
        hideNoData();
        const chartLabel = select.value === "__all__" ? "Reported cases (all categories)" : `Reported cases — ${select.value}`;
        if (!trendsChart) {
          trendsChart = new Chart(historyCanvas, {
            type: "line",
            data: {
              labels: rows.map((row) => String(row.year)),
              datasets: [{
                label: chartLabel, data: rows.map((row) => row.cases),
                borderColor: "#0f9d58", backgroundColor: "rgba(15,157,88,0.12)",
                borderWidth: 2, pointBackgroundColor: "#0f9d58", pointRadius: 4, fill: true, tension: 0.15,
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
        } else {
          trendsChart.data.labels = rows.map((row) => String(row.year));
          trendsChart.data.datasets[0].data = rows.map((row) => row.cases);
          trendsChart.data.datasets[0].label = chartLabel;
          trendsChart.update();
        }
      });
    }
  }
})();
