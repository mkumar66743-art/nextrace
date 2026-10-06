// Small, dependency-free progressive enhancements.
document.addEventListener("DOMContentLoaded", () => {
  // Animated count-up on stat cards.
  document.querySelectorAll(".count-up").forEach((el) => {
    const target = parseFloat(el.dataset.target || "0");
    if (!isFinite(target)) return;
    const duration = 900;
    const start = performance.now();
    const isInteger = Number.isInteger(target);

    function step(now) {
      const progress = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      const value = target * eased;
      el.textContent = isInteger
        ? Math.round(value).toLocaleString("en-IN")
        : value.toLocaleString("en-IN", { maximumFractionDigits: 2 });
      if (progress < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  });

  // Text size controls — persisted per browser via localStorage.
  const FONT_SIZES = ["md", "lg", "xl"];
  const root = document.documentElement;
  const fsButtons = document.querySelectorAll("[data-fs]");

  function applyFontSize(size) {
    FONT_SIZES.forEach((s) => root.classList.remove("fs-" + s));
    if (FONT_SIZES.includes(size)) root.classList.add("fs-" + size);
    fsButtons.forEach((btn) => btn.classList.toggle("is-active", btn.dataset.fs === size));
  }

  let storedFontSize = "md";
  try {
    storedFontSize = localStorage.getItem("nextrace_fontsize") || "md";
  } catch (e) {
    // localStorage unavailable (private mode, etc.) — fall back to default size.
  }
  applyFontSize(storedFontSize);

  fsButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const size = btn.dataset.fs;
      applyFontSize(size);
      try {
        localStorage.setItem("nextrace_fontsize", size);
      } catch (e) {
        // Ignore storage failures — the size still applies for this page view.
      }
    });
  });

  // Compare-cities picker — cap selection at 4 by disabling the rest, so the
  // 4-city server-side limit is never silently hit by normal use.
  const compareForm = document.getElementById("compare-form");
  if (compareForm) {
    const checkboxes = Array.from(compareForm.querySelectorAll('input[name="city"]'));
    function enforceMax() {
      const checkedCount = checkboxes.filter((cb) => cb.checked).length;
      checkboxes.forEach((cb) => {
        cb.disabled = !cb.checked && checkedCount >= 4;
      });
    }
    checkboxes.forEach((cb) => cb.addEventListener("change", enforceMax));
    enforceMax();
  }

  // High-contrast toggle — persisted per browser via localStorage.
  const contrastBtn = document.getElementById("contrast-toggle");
  if (contrastBtn) {
    function applyContrast(on) {
      root.classList.toggle("contrast-high", on);
      contrastBtn.classList.toggle("is-active", on);
      contrastBtn.setAttribute("aria-pressed", String(on));
    }

    let storedContrast = false;
    try {
      storedContrast = localStorage.getItem("nextrace_contrast") === "on";
    } catch (e) {
      // localStorage unavailable — default to normal contrast.
    }
    applyContrast(storedContrast);

    contrastBtn.addEventListener("click", () => {
      const on = !root.classList.contains("contrast-high");
      applyContrast(on);
      try {
        localStorage.setItem("nextrace_contrast", on ? "on" : "off");
      } catch (e) {
        // Ignore storage failures — the toggle still applies for this page view.
      }
    });
  }
});
