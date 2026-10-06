(function () {
  // A thin top-of-page progress bar, the same pattern every modern multi-page
  // site uses (GitHub, YouTube, etc.) to make full page navigations feel
  // connected instead of a jarring blank-then-reload flash. No framework
  // needed: start it on any outgoing same-origin link click or form submit,
  // and complete it once this page itself has finished loading.
  const bar = document.createElement("div");
  bar.id = "page-progress";
  document.body.prepend(bar);

  function start() {
    bar.className = "";
    // Force a reflow so the browser registers width:0 before adding the
    // transitioning class — otherwise the two class changes collapse into one.
    void bar.offsetWidth;
    bar.classList.add("is-loading");
  }

  function finish() {
    bar.classList.remove("is-loading");
    bar.classList.add("is-done");
    window.setTimeout(() => {
      bar.className = "";
    }, 350);
  }

  // This page already finished loading by the time this script runs (it's at
  // the end of <body>) — play a quick "arriving" animation so every page,
  // including the very first one a visitor lands on, shows it complete once.
  start();
  window.setTimeout(finish, 180);

  document.addEventListener("click", (e) => {
    const link = e.target.closest("a[href]");
    if (!link) return;
    if (link.target === "_blank" || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    if (link.hasAttribute("download")) return;
    const href = link.getAttribute("href");
    if (!href || href.startsWith("#") || href.startsWith("mailto:") || href.startsWith("tel:")) return;
    if (link.origin !== window.location.origin) return;
    start();
  });

  document.addEventListener("submit", (e) => {
    if (e.defaultPrevented) return; // a form that handles its own submission (e.g. client-side only)
    start();
  });
})();
