(function () {
  const textEl = document.getElementById("fact-banner-text");
  const dataEl = document.getElementById("facts-data");
  if (!textEl || !dataEl) return;

  const facts = JSON.parse(dataEl.textContent);
  if (facts.length < 2) return; // nothing to rotate to

  let i = 0;
  window.setInterval(() => {
    i = (i + 1) % facts.length;
    textEl.style.opacity = "0";
    window.setTimeout(() => {
      textEl.textContent = facts[i];
      textEl.style.opacity = "1";
    }, 300);
  }, 6000);
})();
