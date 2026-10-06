(function () {
  const toggle = document.getElementById("bot-toggle");
  const panel = document.getElementById("bot-panel");
  const closeBtn = document.getElementById("bot-close");
  const form = document.getElementById("bot-form");
  const input = document.getElementById("bot-input");
  const messages = document.getElementById("bot-messages");
  const dataEl = document.getElementById("bot-data");
  if (!toggle || !panel || !form || !dataEl) return;

  const data = JSON.parse(dataEl.textContent);
  const cities = data.cities || [];
  const crimeHeads = data.crimeHeads || [];
  const definitions = data.crimeDefinitions || {};

  // Common aliases for category names, since nobody types "Other IPC/BNS Crimes".
  // Word-boundary matching (see wordBoundaryMatch) only stops partial-word hits
  // like "trustworthy" — it does NOT stop a short common English word used in
  // its ordinary sense ("I trust this site" really does contain the whole word
  // "trust"). So the alias keys below are deliberately limited to words/phrases
  // that are themselves crime-specific — no bare "trust", "killing", or "misc",
  // which are too likely to show up in unrelated chat. The exact phrase is
  // always matchable too (e.g. "criminal breach of trust"), just not shortened.
  const CATEGORY_ALIASES = {
    theft: "Theft", stealing: "Theft",
    murder: "Murder", homicide: "Murder",
    robbery: "Robbery & Dacoity", dacoity: "Robbery & Dacoity",
    burglary: "Burglary", "house-breaking": "Burglary", housebreaking: "Burglary",
    kidnapping: "Kidnapping & Abduction", abduction: "Kidnapping & Abduction",
    fraud: "Cheating & Fraud", cheating: "Cheating & Fraud", scam: "Cheating & Fraud",
    riot: "Riots", riots: "Riots",
    miscellaneous: "Other IPC/BNS Crimes",
    "other ipc": "Other IPC/BNS Crimes", "other bns": "Other IPC/BNS Crimes", "other crimes": "Other IPC/BNS Crimes",
  };

  let opened = false;
  function openPanel() {
    opened = true;
    panel.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
    if (!messages.childElementCount) greet();
    window.setTimeout(() => input.focus(), 50);
  }
  function closePanel() {
    opened = false;
    panel.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
  }

  toggle.addEventListener("click", () => (opened ? closePanel() : openPanel()));
  closeBtn.addEventListener("click", closePanel);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && opened) closePanel();
  });

  function addMessage(text, who, linkHref, linkText, opts) {
    const hideFromScreenReader = (opts && opts.ariaHidden) || false;
    const row = document.createElement("div");
    row.className = `bot-msg bot-msg-${who}`;
    if (hideFromScreenReader) row.setAttribute("aria-hidden", "true");
    const bubble = document.createElement("div");
    bubble.className = "bot-bubble";
    bubble.textContent = text;
    row.appendChild(bubble);
    if (linkHref) {
      const link = document.createElement("a");
      link.href = linkHref;
      link.className = "bot-bubble-link";
      link.textContent = linkText || "Open →";
      row.appendChild(link);
    }
    messages.appendChild(row);
    messages.scrollTop = messages.scrollHeight;
    return row;
  }

  function greet() {
    addMessage(
      "Hi, I'm Disha. I'm a guided helper, not a generative AI — I look up real numbers already on this site and point you to the right page. Try a city name, a crime category, or \"help\".",
      "bot"
    );
  }

  function escapeRegex(s) {
    return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function wordBoundaryMatch(lower, phrase) {
    return new RegExp(`\\b${escapeRegex(phrase.toLowerCase())}\\b`).test(lower);
  }

  function findCities(text) {
    // Every city mentioned, ordered by where it actually appears in the text
    // (not alphabetically) — "compare Pune and Mumbai" must keep Pune first.
    const lower = text.toLowerCase();
    return cities
      .map((c) => ({ city: c, index: lower.indexOf(c.toLowerCase()) }))
      .filter((m) => m.index !== -1)
      .sort((a, b) => a.index - b.index)
      .map((m) => m.city);
  }

  function findCategory(text) {
    const lower = text.toLowerCase();
    const direct = crimeHeads.find((h) => lower.includes(h.toLowerCase()));
    if (direct) return direct;
    for (const alias in CATEGORY_ALIASES) {
      if (wordBoundaryMatch(lower, alias)) return CATEGORY_ALIASES[alias];
    }
    return null;
  }

  const INTENTS = [
    { keys: ["state", "overview", "national"], text: "The State & National Overview rolls up all 19 tracked cities by state, with national totals and trends.", href: "/overview", linkText: "Open State Overview →" },
    { keys: ["rank", "list", "explore", "every city", "all cit"], text: "The Data Explorer has every tracked city ranked, searchable, and sortable.", href: "/explorer", linkText: "Open Data Explorer →" },
    { keys: ["safety score", "grade"], text: "The Safety Score (0-100, A-F) ranks a city's projected 2026 case rate against the other 18 tracked cities — it's relative, not an absolute safety rating.", href: "/methodology#safety-score", linkText: "How it's calculated →" },
    { keys: ["glossary", "meaning", "definition", "mean"], text: "The glossary has a plain-language definition for every crime category NCRB reports.", href: "/glossary", linkText: "Open Glossary →" },
    { keys: ["method", "source", "where does", "data from"], text: "Methodology has the exact data sources, modeling approach, and known limitations.", href: "/methodology", linkText: "Open Methodology →" },
    { keys: ["save", "account", "login", "log in", "sign up", "dashboard"], text: "Create a free account to save cities to a personal dashboard and get notified when their data updates.", href: "/signup", linkText: "Sign up →" },
    { keys: ["trend", "history", "historical"], text: "Every city report has a Historical Trends section with real 2022-2024 NCRB data — pick any category to see its own trend.", href: "/", linkText: "Pick a city →" },
    { keys: ["compare"], text: "Use Compare Cities to see 2-4 cities side by side — Safety Score, category breakdown, and real trends.", href: "/compare", linkText: "Open Compare Cities →" },
    { keys: ["help", "what can you", "commands"], text: "I can: look up a city's Safety Score (just type its name), explain a crime category, or point you to Compare, Explorer, State Overview, Methodology, or Glossary." },
  ];

  function findIntent(text) {
    const lower = text.toLowerCase();
    return INTENTS.find((intent) => intent.keys.some((k) => lower.includes(k)));
  }

  async function handleCityQuestion(city) {
    // The loading row is visual-only (aria-hidden) so it's never announced —
    // only the final addMessage() below fires a screen-reader announcement,
    // exactly once per question asked.
    const loadingRow = addMessage(`Looking up ${city}…`, "bot", null, null, { ariaHidden: true });
    try {
      const res = await fetch(`/api/predict?city=${encodeURIComponent(city)}`);
      if (!res.ok) throw new Error("lookup failed");
      const result = await res.json();
      loadingRow.remove();
      const totalCases = Math.round(result.total_predicted_cases).toLocaleString("en-IN");
      addMessage(
        `${city}: ${totalCases} projected cases in ${result.target_year}, across ${result.crime_breakdown.length} categories. Most common: ${result.crime_breakdown[0].crime_head}.`,
        "bot",
        `/city/${encodeURIComponent(city)}`,
        `Open ${city}'s full report →`
      );
    } catch (e) {
      loadingRow.remove();
      // Covers both a network failure and a non-OK response (e.g. a 429 from
      // the rate limit this fetch shares with the rest of the site) — either
      // way the visitor gets one calm message and a direct link, not a raw error.
      addMessage("Couldn't look that up right now — try the full report directly.", "bot", `/city/${encodeURIComponent(city)}`, `Open ${city} →`);
    }
  }

  function handleMessage(text) {
    addMessage(text, "user", null, null, { ariaHidden: true }); // redundant with what the visitor just typed/heard

    const matchedCities = findCities(text);
    const askedToCompare = wordBoundaryMatch(text.toLowerCase(), "compare");

    if (matchedCities.length >= 2 && askedToCompare) {
      const chosen = matchedCities.slice(0, 4);
      const query = chosen.map((c) => `city=${encodeURIComponent(c)}`).join("&");
      addMessage(`Comparing ${chosen.join(", ")} — opening the full comparison view.`, "bot", `/compare?${query}`, "Open comparison →");
      return;
    }

    if (matchedCities.length >= 1) {
      handleCityQuestion(matchedCities[0]);
      return;
    }

    const category = findCategory(text);
    if (category && definitions[category]) {
      addMessage(`${category}: ${definitions[category]}`, "bot", `/categories/${encodeURIComponent(category)}`, `See ${category} ranked across all cities →`);
      return;
    }

    const intent = findIntent(text);
    if (intent) {
      addMessage(intent.text, "bot", intent.href, intent.linkText);
      return;
    }

    addMessage(
      "I didn't catch that. Try a city name (e.g. \"Pune\"), a crime category (e.g. \"theft\"), or \"help\" to see what I can do.",
      "bot"
    );
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    handleMessage(text);
  });
})();
