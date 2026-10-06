(function () {
  const shareBtn = document.getElementById("share-btn");
  const shareLabel = document.getElementById("share-btn-label");
  if (shareBtn && shareLabel) {
    const originalLabel = shareLabel.textContent;
    shareBtn.addEventListener("click", async () => {
      const url = window.location.href;
      if (navigator.share) {
        try {
          await navigator.share({ title: document.title, url });
          return;
        } catch (e) {
          // user cancelled the native share sheet, or it isn't actually supported
          // for this context — fall through to the clipboard fallback below.
        }
      }
      try {
        await navigator.clipboard.writeText(url);
        shareLabel.textContent = "Link copied!";
        window.setTimeout(() => {
          shareLabel.textContent = originalLabel;
        }, 1800);
      } catch (e) {
        // Clipboard API unavailable (very old browser, or insecure context) —
        // nothing to silently fail into; the URL bar itself is still the link.
      }
    });
  }

  const printBtn = document.getElementById("print-btn");
  if (printBtn) {
    // Every section is part of the normal page flow now (no hidden tabs), so
    // charts/map are already built and visible — printing needs no special setup.
    printBtn.addEventListener("click", () => window.print());
  }
})();
