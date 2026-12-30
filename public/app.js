const state = {
  addresses: [],
  activities: [],
  session: null,
  view: "addresses",
  editingId: null,
  cardYear: new Date().getFullYear()
};

const byId = id => document.getElementById(id);
const currentYear = new Date().getFullYear();
let toastTimer;

function makeElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) {
    element.className = className;
  }
  if (text !== undefined) {
    element.textContent = text;
  }
  return element;
}

function storageGet(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function storageSet(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    return;
  }
}

function requestHeaders() {
  const headers = new Headers();
  if (state.session?.authMode === "none") {
    headers.set("X-User-Name", storageGet("adressen-user") || "Lokale gebruiker");
  }
  return headers;
}

async function api(path, options = {}) {
  const headers = requestHeaders();
  new Headers(options.headers || {}).forEach((value, key) => headers.set(key, value));
  let body = options.body;
  if (body !== undefined && body !== null && typeof body !== "string" && !(body instanceof Blob)) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(body);
  }
  const response = await fetch(path, { ...options, headers, body, credentials: "same-origin" });
  const contentType = response.headers.get("content-type") || "";
  let payload;
  try {
    payload = contentType.includes("application/json") ? await response.json() : await response.text();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    throw new Error(payload?.error || payload || `De aanvraag is mislukt (${response.status}).`);
  }
  return payload;
}

function showToast(message, error = false) {
  const toast = byId("toast");
  clearTimeout(toastTimer);
  toast.textContent = message;
  toast.classList.toggle("error", error);
  toast.hidden = false;
  toastTimer = setTimeout(() => {
    toast.hidden = true;
  }, 4500);
}

function fullName(address) {
  return [address.firstName, address.lastName].filter(Boolean).join(" ") || "Naamloos";
}

function addressLines(address) {
  const street = [address.street, address.houseNumber].filter(Boolean).join(" ");
  const place = [address.postalCode, address.city].filter(Boolean).join(" ");
  return [street, place].filter(Boolean);
}

function addressToText(address) {
  const years = [...(address.christmasYears || [])].sort((a, b) => a - b).join(", ");
  return [
    `Voornaam: ${address.firstName || ""}`,
    `Achternaam: ${address.lastName || ""}`,
    `Straat: ${address.street || ""}`,
    `Huisnummer: ${address.houseNumber || ""}`,
    `Postcode: ${address.postalCode || ""}`,
    `Plaats: ${address.city || ""}`,
    `Kerstkaartjaren: ${years}`
  ].join("\n");
}

function allAddressesToText() {
  return state.addresses.map(addressToText).join("\n\n");
}

async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const helper = makeElement("textarea", "clipboard-helper");
  helper.value = text;
  document.body.append(helper);
  helper.select();
  const copied = document.execCommand("copy");
  helper.remove();
  if (!copied) {
    throw new Error("Kopiëren lukt niet in deze browser. Gebruik de downloadknop.");
  }
}

async function downloadExport(format) {
  const response = await fetch(`/api/export?format=${encodeURIComponent(format)}`, {
    headers: requestHeaders(),
    credentials: "same-origin"
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(payload?.error || `Download mislukt (${response.status}).`);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = makeElement("a");
  link.href = url;
  link.download = `adressen.${format === "text" ? "txt" : format}`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function formatDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return new Intl.DateTimeFormat("nl-NL", { dateStyle: "medium", timeStyle: "short" }).format(date);
}

function setView(view) {
  state.view = view;
  document.querySelectorAll(".view").forEach(section => {
    section.hidden = section.id !== `view-${view}`;
  });
  document.querySelectorAll(".tab").forEach(tab => {
    tab.classList.toggle("active", tab.dataset.view === view);
  });
  if (view === "cards") {
    renderCards();
  }
}

function availableYears() {
  const years = new Set([currentYear, state.cardYear]);
  state.addresses.forEach(address => {
    (address.christmasYears || []).forEach(year => years.add(year));
  });
  return [...years].sort((a, b) => b - a);
}

function fillYearSelect(select, years, includeAll = false) {
  const previous = select.value;
  select.replaceChildren();
  if (includeAll) {
    const option = makeElement("option", "", "Alle jaren");
    option.value = "";
    select.append(option);
  }
  years.forEach(year => {
    const option = makeElement("option", "", String(year));
    option.value = String(year);
    select.append(option);
  });
  if ([...select.options].some(option => option.value === previous)) {
    select.value = previous;
  } else if (!includeAll && years.length) {
    select.value = String(state.cardYear);
    if (![...select.options].some(option => option.value === select.value)) {
      select.value = String(years[0]);
    }
  }
}

function renderYearFilters() {
  const years = availableYears();
  fillYearSelect(byId("year-filter"), years, true);
  fillYearSelect(byId("card-year"), years, false);
  if (![...byId("card-year").options].some(option => option.value === String(state.cardYear))) {
    state.cardYear = years[0] || currentYear;
    byId("card-year").value = String(state.cardYear);
  }
}

function filteredAddresses() {
  const query = byId("search").value.trim().toLocaleLowerCase("nl");
  const yearValue = byId("year-filter").value;
  const year = yearValue ? Number(yearValue) : null;
  const cardStatus = byId("card-filter").value;
  return state.addresses.filter(address => {
    const searchable = [
      address.firstName, address.lastName, address.street, address.houseNumber,
      address.postalCode, address.city
    ].join(" ").toLocaleLowerCase("nl");
    if (query && !searchable.includes(query)) {
      return false;
    }
    if (year && cardStatus !== "all") {
      const received = (address.christmasYears || []).includes(year);
      if (received !== (cardStatus === "with")) {
        return false;
      }
    }
    return true;
  });
}

function actionButton(label, className, handler) {
  const button = makeElement("button", className, label);
  button.type = "button";
  button.addEventListener("click", handler);
  return button;
}

function renderAddresses() {
  const addresses = filteredAddresses();
  byId("address-count").textContent = `${addresses.length} van ${state.addresses.length} adressen`;
  const list = byId("address-list");
  list.replaceChildren();
  byId("address-empty").hidden = addresses.length !== 0;
  addresses.forEach(address => {
    const card = makeElement("article", "address-card");
    const heading = makeElement("div");
    heading.append(makeElement("h3", "", fullName(address)));
    const lines = addressLines(address);
    if (lines.length) {
      lines.forEach(line => heading.append(makeElement("p", "address-line", line)));
    } else {
      heading.append(makeElement("p", "address-line", "Geen adresgegevens ingevuld"));
    }
    card.append(heading);
    const badges = makeElement("div", "year-badges");
    const years = [...(address.christmasYears || [])].sort((a, b) => a - b);
    if (years.length) {
      years.forEach(year => badges.append(makeElement("span", "year-badge", `🎄 ${year}`)));
    } else {
      badges.append(makeElement("span", "muted", "Nog geen kerstkaarten"));
    }
    card.append(badges);
    const actions = makeElement("div", "address-actions");
    actions.append(actionButton("Bewerk", "secondary small", () => openAddressDialog(address.id)));
    actions.append(actionButton("Kopieer", "secondary small", async () => {
      try {
        await copyText(addressToText(address));
        showToast("Adres gekopieerd.");
      } catch (error) {
        showToast(error.message, true);
      }
    }));
    if (!years.includes(currentYear)) {
      actions.append(actionButton(`+ Kaart ${currentYear}`, "secondary small", () => toggleYear(address.id, currentYear, true)));
    }
    actions.append(actionButton("Verwijder", "danger small", () => removeAddress(address)));
    card.append(actions);
    list.append(card);
  });
}

function renderCards() {
  const select = byId("card-year");
  if (select.value) {
    state.cardYear = Number(select.value);
  }
  const year = state.cardYear;
  const received = state.addresses.filter(address => (address.christmasYears || []).includes(year)).length;
  byId("card-summary").textContent = `${received} van ${state.addresses.length} adressen hebben in ${year} een kerstkaart ontvangen.`;
  const list = byId("card-list");
  list.replaceChildren();
  if (!state.addresses.length) {
    list.append(makeElement("p", "empty-state", "Voeg eerst een adres toe."));
    return;
  }
  state.addresses.forEach(address => {
    const label = makeElement("label", "card-person");
    const checkbox = makeElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = (address.christmasYears || []).includes(year);
    checkbox.setAttribute("aria-label", `Kerstkaart ${year} voor ${fullName(address)}`);
    checkbox.addEventListener("change", async () => {
      checkbox.disabled = true;
      try {
        await toggleYear(address.id, year, checkbox.checked, false);
      } catch (error) {
        checkbox.checked = !checkbox.checked;
        checkbox.disabled = false;
        showToast(error.message, true);
      }
    });
    const text = makeElement("span", "card-person-text");
    text.append(makeElement("strong", "", fullName(address)));
    text.append(makeElement("span", "muted", addressLines(address).join(" · ") || "Geen adresgegevens"));
    label.append(checkbox, text);
    list.append(label);
  });
}

async function toggleYear(addressId, year, present, refresh = true) {
  const path = `/api/addresses/${addressId}/christmas-cards${present ? "" : `/${year}`}`;
  const options = present ? { method: "POST", body: { year } } : { method: "DELETE" };
  await api(path, options);
  if (refresh) {
    await refreshData();
    showToast(`Kerstkaart ${year} ${present ? "toegevoegd" : "verwijderd"}.`);
  } else {
    await refreshData();
  }
}

function renderActivities() {
  const activities = state.activities.slice(0, 3);
  const preview = byId("activity-preview");
  const list = byId("activity-list");
  preview.replaceChildren();
  list.replaceChildren();
  if (!activities.length) {
    preview.textContent = "geen updates";
    list.append(makeElement("p", "empty-state", "geen updates"));
    return;
  }
  activities.forEach(activity => {
    preview.append(makeElement("span", "activity-preview-item", activity.summary));
    const item = makeElement("article", "activity-item");
    item.append(makeElement("p", "", activity.summary));
    item.append(makeElement("p", "activity-meta", `${activity.actor} · ${formatDate(activity.createdAt)}`));
    list.append(item);
  });
}

async function loadAddresses() {
  const payload = await api("/api/addresses");
  state.addresses = payload.addresses;
  renderYearFilters();
  renderAddresses();
  if (state.view === "cards") {
    renderCards();
  }
}

async function loadActivities() {
  const payload = await api("/api/activities?limit=3");
  state.activities = payload.activities;
  renderActivities();
}

async function refreshData() {
  await Promise.all([loadAddresses(), loadActivities()]);
}

function openAddressDialog(addressId = null) {
  state.editingId = addressId;
  const form = byId("address-form");
  form.reset();
  byId("address-id").value = addressId || "";
  byId("dialog-title").textContent = addressId ? "Adres bewerken" : "Nieuw adres";
  const address = state.addresses.find(item => item.id === addressId);
  if (address) {
    byId("first-name").value = address.firstName || "";
    byId("last-name").value = address.lastName || "";
    byId("street").value = address.street || "";
    byId("house-number").value = address.houseNumber || "";
    byId("postal-code").value = address.postalCode || "";
    byId("city").value = address.city || "";
    byId("christmas-years").value = (address.christmasYears || []).join(", ");
  }
  byId("address-dialog").showModal();
  setTimeout(() => byId("first-name").focus(), 0);
}

function closeAddressDialog() {
  byId("address-dialog").close();
  state.editingId = null;
}

async function saveAddress(event) {
  event.preventDefault();
  const button = byId("save-address");
  const payload = {
    firstName: byId("first-name").value,
    lastName: byId("last-name").value,
    street: byId("street").value,
    houseNumber: byId("house-number").value,
    postalCode: byId("postal-code").value,
    city: byId("city").value,
    christmasYears: byId("christmas-years").value
  };
  button.disabled = true;
  try {
    if (state.editingId) {
      await api(`/api/addresses/${state.editingId}`, { method: "PUT", body: payload });
    } else {
      await api("/api/addresses", { method: "POST", body: payload });
    }
    closeAddressDialog();
    await refreshData();
    showToast("Adres opgeslagen.");
  } catch (error) {
    showToast(error.message, true);
  } finally {
    button.disabled = false;
  }
}

async function removeAddress(address) {
  if (!window.confirm(`${fullName(address)} definitief verwijderen?`)) {
    return;
  }
  try {
    await api(`/api/addresses/${address.id}`, { method: "DELETE" });
    await refreshData();
    showToast("Adres verwijderd.");
  } catch (error) {
    showToast(error.message, true);
  }
}

async function runImport() {
  const text = byId("import-text").value;
  if (!text.trim()) {
    showToast("Plak eerst één of meer adressen.", true);
    return;
  }
  const button = byId("run-import");
  button.disabled = true;
  try {
    const result = await api("/api/import", { method: "POST", body: { text } });
    byId("import-result").textContent = `${result.received} ontvangen: ${result.created} nieuw en ${result.updated} bijgewerkt.`;
    byId("import-text").value = "";
    await refreshData();
    showToast("Import voltooid.");
  } catch (error) {
    byId("import-result").textContent = "";
    showToast(error.message, true);
  } finally {
    button.disabled = false;
  }
}

function renderUserProfile() {
  const local = state.session?.authMode === "none";
  const name = local
    ? byId("user-name").value.trim() || "Lokale gebruiker"
    : state.session?.user?.name || "Onbekende gebruiker";
  const connection = local ? "Lokaal" : "Tailscale";
  byId("settings-current-user").textContent = `${name} · ${connection}`;
  byId("settings-user-avatar").textContent = name.charAt(0).toLocaleUpperCase("nl") || "?";
}

async function loadSession() {
  state.session = await api("/api/session");
  const local = state.session.authMode === "none";
  byId("local-user-label").hidden = !local;
  byId("current-user").hidden = local;
  if (local) {
    byId("user-name").value = storageGet("adressen-user") || "Lokale gebruiker";
  } else {
    byId("current-user").textContent = `${state.session.user.name} · Tailscale`;
  }
  renderUserProfile();
}

function syncSnowfall(theme) {
  const container = byId("snowfall");
  if (theme !== "kerst") {
    container.replaceChildren();
    return;
  }
  if (container.childElementCount) {
    return;
  }
  const flakes = Array.from({ length: 32 }, (_, index) => {
    const flake = makeElement("span", "snowflake");
    flake.style.setProperty("--left", `${(index * 37) % 100}%`);
    flake.style.setProperty("--size", `${3 + (index % 4) * 2}px`);
    flake.style.setProperty("--duration", `${8 + (index % 6) * 1.5}s`);
    flake.style.setProperty("--delay", `${-(index % 12) * 1.25}s`);
    flake.style.setProperty("--drift", `${-50 + (index % 5) * 25}px`);
    flake.style.setProperty("--opacity", String(0.35 + (index % 4) * 0.15));
    return flake;
  });
  container.append(...flakes);
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  byId("theme-select").value = theme;
  storageSet("adressen-theme", theme);
  syncSnowfall(theme);
  const colors = { licht: "#f4f7fa", donker: "#0b0f17", ocean: "#21617e", warm: "#8a4f2d", kerst: "#071d38" };
  document.querySelector('meta[name="theme-color"]').setAttribute("content", colors[theme] || colors.licht);
}

function bindEvents() {
  document.querySelectorAll(".tab").forEach(tab => {
    tab.addEventListener("click", () => setView(tab.dataset.view));
  });
  byId("theme-select").addEventListener("change", event => applyTheme(event.target.value));
  byId("user-name").addEventListener("change", event => {
    const value = event.target.value.trim() || "Lokale gebruiker";
    event.target.value = value;
    storageSet("adressen-user", value);
    renderUserProfile();
  });
  byId("add-address").addEventListener("click", () => openAddressDialog());
  byId("address-form").addEventListener("submit", saveAddress);
  byId("close-address").addEventListener("click", closeAddressDialog);
  byId("cancel-address").addEventListener("click", closeAddressDialog);
  byId("address-dialog").addEventListener("click", event => {
    if (event.target === byId("address-dialog")) {
      closeAddressDialog();
    }
  });
  ["search", "year-filter", "card-filter"].forEach(id => {
    byId(id).addEventListener("input", renderAddresses);
    byId(id).addEventListener("change", renderAddresses);
  });
  byId("card-year").addEventListener("change", renderCards);
  byId("activity-panel").addEventListener("toggle", event => {
    if (event.target.open) {
      loadActivities().catch(error => showToast(error.message, true));
    }
  });
  byId("refresh-activity").addEventListener("click", () => {
    loadActivities().catch(error => showToast(error.message, true));
  });
  byId("copy-all").addEventListener("click", async () => {
    try {
      await copyText(allAddressesToText());
      showToast("Alle adressen gekopieerd.");
    } catch (error) {
      showToast(error.message, true);
    }
  });
  ["json", "csv", "text"].forEach(format => {
    byId(`download-${format}`).addEventListener("click", () => {
      downloadExport(format).catch(error => showToast(error.message, true));
    });
  });
  byId("run-import").addEventListener("click", runImport);
  byId("import-file").addEventListener("change", async event => {
    const file = event.target.files[0];
    if (!file) {
      return;
    }
    try {
      byId("import-text").value = await file.text();
      byId("import-result").textContent = `${file.name} geladen; controleer de tekst en klik op importeren.`;
    } catch (error) {
      showToast(error.message, true);
    }
  });
}

async function init() {
  const savedTheme = storageGet("adressen-theme");
  const themes = ["licht", "donker", "ocean", "warm", "kerst"];
  applyTheme(themes.includes(savedTheme) ? savedTheme : "licht");
  bindEvents();
  try {
    await loadSession();
    await refreshData();
  } catch (error) {
    byId("address-list").replaceChildren(makeElement("p", "empty-state", error.message));
    byId("address-empty").hidden = true;
    showToast(error.message, true);
  }
  if ("serviceWorker" in navigator && (location.protocol === "https:" || ["localhost", "127.0.0.1"].includes(location.hostname))) {
    navigator.serviceWorker.register("/sw.js").catch(() => undefined);
  }
}

init();
