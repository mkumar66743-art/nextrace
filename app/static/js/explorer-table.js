(function () {
  const table = document.getElementById("explorer-table");
  const searchInput = document.getElementById("explorer-search");
  const emptyMsg = document.getElementById("explorer-empty");
  if (!table) return;

  const tbody = table.querySelector("tbody");
  const rows = Array.from(tbody.querySelectorAll("tr"));

  // ---- Search (client-side, instant — no round trip for a 19-row table) ----
  if (searchInput) {
    searchInput.addEventListener("input", () => {
      const q = searchInput.value.trim().toLowerCase();
      let visibleCount = 0;
      rows.forEach((row) => {
        const matches = !q || row.dataset.city.includes(q) || row.dataset.state.includes(q);
        row.hidden = !matches;
        if (matches) visibleCount += 1;
      });
      if (emptyMsg) emptyMsg.hidden = visibleCount > 0;
    });
  }

  // ---- Sort (click a column header) ----
  const headers = table.querySelectorAll("th.sortable");
  let currentSort = { key: "rank", dir: 1 };

  function applySort(key, type) {
    const dir = currentSort.key === key ? -currentSort.dir : 1;
    currentSort = { key, dir };

    const sorted = rows.slice().sort((a, b) => {
      const av = a.dataset[key];
      const bv = b.dataset[key];
      const cmp = type === "num" ? parseFloat(av) - parseFloat(bv) : av.localeCompare(bv);
      return cmp * dir;
    });
    sorted.forEach((row) => tbody.appendChild(row));

    headers.forEach((h) => {
      const arrow = h.querySelector(".sort-arrow");
      if (h.dataset.sort === key) {
        arrow.textContent = dir === 1 ? "▲" : "▼";
        h.setAttribute("aria-sort", dir === 1 ? "ascending" : "descending");
      } else {
        arrow.textContent = "";
        h.removeAttribute("aria-sort");
      }
    });
  }

  headers.forEach((h) => {
    h.addEventListener("click", () => applySort(h.dataset.sort, h.dataset.type));
  });
})();
