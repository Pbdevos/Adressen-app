const state = {
  addresses: [],
  activities: [],
  activityTotal: 0,
  activitiesExpanded: false,
  session: null,
  view: "addresses",
  editingId: null,
  cardYear: new Date().getFullYear(),
  cardFilterActive: false,
  cardCategory: "all",
  sortBy: "lastName"
};

const byId = id => document.getElementById(id);
const currentYear = new Date().getFullYear();
const CATEGORIES = {
  familie: "Familie",
  vrienden: "Vrienden/collega's",
  overig: "Overig"
};
let toastTimer;
let pushRegistrationPromise;
let pushSubscription = null;
let pushStatus = { enabled: false, debugEnabled: false, nextTestAt: null };
let pushBusy = false;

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
    `Categorie: ${address.category || "overig"}`,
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
  const extensions = { xlsx: "xlsx", text: "txt" };
  link.download = `adressen.${extensions[format] || format}`;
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
  for (let year = currentYear; year <= 2040; year += 1) {
    years.add(year);
  }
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
  if (!years.includes(state.cardYear)) {
    state.cardYear = years[0] || currentYear;
  }
  [byId("card-year"), byId("card-filter-year")].forEach(select => {
    fillYearSelect(select, years, false);
    select.value = String(state.cardYear);
  });
}

function renderCardCategoryFilter() {
  const container = byId("card-category-buttons");
  container.replaceChildren();
  const entries = [["all", "Alle"], ...Object.entries(CATEGORIES)];
  entries.forEach(([value, label]) => {
    const button = makeElement("button", "category-button", label);
    button.type = "button";
    button.dataset.category = value;
    const active = state.cardCategory === value;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
    button.addEventListener("click", () => {
      state.cardCategory = value;
      renderCardCategoryFilter();
      renderCards();
    });
    container.append(button);
  });
}

function filteredAddresses() {
  const query = byId("search").value.trim().toLocaleLowerCase("nl");
  const sortBy = state.sortBy;
  const filtered = state.addresses.filter(address => {
    const searchable = [
      address.firstName, address.lastName, address.street, address.houseNumber,
      address.postalCode, address.city
    ].join(" ").toLocaleLowerCase("nl");
    if (query && !searchable.includes(query)) {
      return false;
    }
    if (state.cardFilterActive && !(address.christmasYears || []).includes(state.cardYear)) {
      return false;
    }
    return true;
  });
  const first = sortBy === "firstName" ? "firstName" : "lastName";
  const second = first === "firstName" ? "lastName" : "firstName";
  return filtered.sort((a, b) => (
    (a[first] || "").localeCompare(b[first] || "", "nl") ||
    (a[second] || "").localeCompare(b[second] || "", "nl") ||
    (a.city || "").localeCompare(b.city || "", "nl") ||
    a.id - b.id
  ));
}

const ACTION_ICONS = {
  edit: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M4 20h4L19 9a2.83 2.83 0 0 0-4-4L4 16v4Z"/><path d="m13.5 6.5 4 4"/></svg>',
  copy: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><rect x="8" y="8" width="12" height="12" rx="1.5"/><path d="M16 8V4H4v12h4"/></svg>',
  delete: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="m6 6 12 12M18 6 6 18"/></svg>'
};

function actionButton(label, icon, className, handler) {
  const button = makeElement("button", `address-action ${className}`);
  button.type = "button";
  button.title = label;
  button.setAttribute("aria-label", label);
  const glyph = makeElement("span", "action-icon");
  glyph.innerHTML = ACTION_ICONS[icon];
  glyph.setAttribute("aria-hidden", "true");
  button.append(glyph);
  button.addEventListener("click", handler);
  return button;
}

function renderAddressFilterState() {
  const toggle = byId("card-toggle");
  const action = state.cardFilterActive ? "Verwijder" : "Toon";
  const label = `${action} filter voor verstuurde kerstkaarten in ${state.cardYear}`;
  toggle.setAttribute("aria-pressed", String(state.cardFilterActive));
  toggle.setAttribute("aria-label", label);
  toggle.title = label;
  document.querySelectorAll(".sort-button").forEach(button => {
    const active = button.dataset.sort === state.sortBy;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
}

function renderAddresses() {
  renderAddressFilterState();
  const addresses = filteredAddresses();
  const total = state.addresses.length;
  const totalLabel = `${total} ${total === 1 ? "adres" : "adressen"} totaal`;
  byId("address-count").textContent = addresses.length === total
    ? totalLabel
    : `${totalLabel} · ${addresses.length} getoond`;
  const list = byId("address-list");
  list.replaceChildren();
  byId("address-empty").hidden = addresses.length !== 0;
  addresses.forEach(address => {
    const card = makeElement("article", "address-card");
    const title = makeElement("div", "address-title");
    const category = CATEGORIES[address.category] ? address.category : "overig";
    const dot = makeElement("span", `category-dot category-${category}`);
    dot.title = CATEGORIES[category];
    dot.setAttribute("role", "img");
    dot.setAttribute("aria-label", `Categorie: ${CATEGORIES[category]}`);
    title.append(dot, makeElement("h3", "", fullName(address)));
    card.append(title);
    const details = makeElement("div", "address-details");
    const lines = addressLines(address);
    if (lines.length) {
      lines.forEach(line => details.append(makeElement("p", "address-line", line)));
    } else {
      details.append(makeElement("p", "address-line", "Geen adresgegevens ingevuld"));
    }
    card.append(details);
    const years = [...(address.christmasYears || [])].sort((a, b) => b - a);
    if (years.length) {
      const badges = makeElement("div", "year-badges");
      years.forEach(year => {
        const badge = makeElement("span", "year-badge", `🎄 ${year}`);
        badge.title = `Kerstkaart verstuurd in ${year}`;
        badge.setAttribute("role", "img");
        badge.setAttribute("aria-label", badge.title);
        badges.append(badge);
      });
      card.append(badges);
    }
    const actions = makeElement("div", "address-actions");
    actions.setAttribute("role", "group");
    actions.setAttribute("aria-label", `Acties voor ${fullName(address)}`);
    actions.append(actionButton("Bewerk", "edit", "edit-action", () => openAddressDialog(address.id)));
    actions.append(actionButton("Kopieer", "copy", "copy-action", async () => {
      try {
        await copyText(addressToText(address));
        showToast("Adres gekopieerd.");
      } catch (error) {
        showToast(error.message, true);
      }
    }));
    actions.append(actionButton("Verwijder", "delete", "delete-action", () => removeAddress(address)));
    card.append(actions);
    list.append(card);
  });
}

function renderCards() {
  const select = byId("card-year");
  if (select.value) {
    state.cardYear = Number(select.value);
    byId("card-filter-year").value = select.value;
  }
  const year = state.cardYear;
  const category = state.cardCategory;
  const addresses = state.addresses.filter(address => {
    const addressCategory = CATEGORIES[address.category] ? address.category : "overig";
    return category === "all" || addressCategory === category;
  });
  const sent = addresses.filter(address => (address.christmasYears || []).includes(year)).length;
  byId("card-summary").textContent = `Voor ${sent} van ${addresses.length} adressen is in ${year} een kerstkaart verstuurd.`;
  const list = byId("card-list");
  list.replaceChildren();
  if (!state.addresses.length) {
    list.append(makeElement("p", "empty-state", "Voeg eerst een adres toe."));
    return;
  }
  if (!addresses.length) {
    list.append(makeElement("p", "empty-state", "Geen adressen in deze categorie."));
    return;
  }
  addresses.forEach(address => {
    const label = makeElement("label", "card-person");
    const checkbox = makeElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = (address.christmasYears || []).includes(year);
    checkbox.setAttribute("aria-label", `Kerstkaart ${year} verstuurd voor ${fullName(address)}`);
    checkbox.addEventListener("change", async () => {
      checkbox.disabled = true;
      try {
        await toggleYear(address.id, year, checkbox.checked);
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

async function toggleYear(addressId, year, present) {
  const path = `/api/addresses/${addressId}/christmas-cards${present ? "" : `/${year}`}`;
  const options = present ? { method: "POST", body: { year } } : { method: "DELETE" };
  await api(path, options);
  await refreshData();
  showToast(present ? `Kerstkaart ${year} als verstuurd gemarkeerd.` : `Markering voor kerstkaart ${year} verwijderd.`);
}

function renderActivities() {
  byId("activity-heading").textContent = `Laatste updates (${state.activityTotal})`;
  const activities = state.activitiesExpanded ? state.activities : state.activities.slice(0, 3);
  const list = byId("activity-list");
  const more = byId("activity-more");
  const remaining = Math.max(state.activityTotal - activities.length, 0);
  list.replaceChildren();
  more.textContent = remaining ? `nog ${remaining} meer activiteiten...` : "";
  more.hidden = remaining === 0;
  if (!activities.length) {
    list.append(makeElement("p", "empty-state", "geen updates"));
    return;
  }
  activities.forEach(activity => {
    const item = makeElement("article", "activity-item");
    const actor = activity.actor || "Onbekende gebruiker";
    const avatar = makeElement(
      "span",
      "user-avatar activity-avatar",
      actor.charAt(0).toLocaleUpperCase("nl") || "?"
    );
    const firstName = actor.trim().split(/[\s@]+/)[0].toLocaleLowerCase("nl");
    avatar.classList.toggle("user-avatar-peter", firstName === "peter");
    avatar.setAttribute("aria-hidden", "true");
    const body = makeElement("div", "activity-body");
    const summary = makeElement("p", "activity-summary");
    summary.append(
      makeElement("strong", "activity-actor", actor),
      document.createTextNode(` ${activity.summary}`)
    );
    body.append(summary);
    const count = activity.count || 1;
    const meta = count > 1
      ? `${count} updates · ${formatDate(activity.createdAt)}`
      : formatDate(activity.createdAt);
    body.append(makeElement("p", "activity-meta", meta));
    item.append(avatar, body);
    list.append(item);
  });
}

async function loadAddresses() {
  const payload = await api("/api/addresses");
  state.addresses = payload.addresses;
  renderYearFilters();
  renderCardCategoryFilter();
  renderAddresses();
  if (state.view === "cards") {
    renderCards();
  }
}

async function loadActivities() {
  const limit = state.activitiesExpanded ? 100 : 3;
  const payload = await api(`/api/activities?limit=${limit}`);
  state.activities = payload.activities;
  state.activityTotal = payload.total ?? payload.activities.length;
  renderActivities();
}

async function expandActivities() {
  const button = byId("activity-more");
  button.disabled = true;
  try {
    state.activitiesExpanded = true;
    await loadActivities();
  } catch (error) {
    state.activitiesExpanded = false;
    showToast(error.message, true);
  } finally {
    button.disabled = false;
  }
}

function bindCollapsible(id, key, defaultOpen) {
  const panel = byId(id);
  const saved = storageGet(key);
  panel.open = saved === null ? defaultOpen : saved === "1";
  panel.addEventListener("toggle", () => {
    storageSet(key, panel.open ? "1" : "0");
  });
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
  }
  byId("category").value = CATEGORIES[address?.category] ? address.category : "overig";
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
  const address = state.addresses.find(item => item.id === state.editingId);
  const payload = {
    firstName: byId("first-name").value,
    lastName: byId("last-name").value,
    street: byId("street").value,
    houseNumber: byId("house-number").value,
    postalCode: byId("postal-code").value,
    city: byId("city").value,
    category: byId("category").value,
    christmasYears: address?.christmasYears || []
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
  const firstName = name.trim().split(/[\s@]+/)[0].toLocaleLowerCase("nl");
  const isPeter = firstName === "peter";
  const initial = name.charAt(0).toLocaleUpperCase("nl") || "?";
  [byId("current-user-avatar"), byId("settings-user-avatar")].forEach(avatar => {
    avatar.textContent = initial;
    avatar.classList.toggle("user-avatar-peter", isPeter);
  });
  byId("current-user").textContent = name;
  byId("settings-current-user").textContent = name;
  const login = local ? "" : state.session?.user?.login || "";
  const loginElement = byId("settings-user-login");
  loginElement.textContent = login ? `Tailscale: ${login}` : "";
  loginElement.hidden = !login;
}

async function loadSession() {
  state.session = await api("/api/session");
  const local = state.session.authMode === "none";
  byId("local-user-label").hidden = !local;
  byId("current-user-avatar").hidden = false;
  byId("current-user").hidden = local;
  if (local) {
    byId("user-name").value = storageGet("adressen-user") || "Lokale gebruiker";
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
  const colors = { licht: "#f5f5f5", donker: "#0d1420", ocean: "#eef5fa", warm: "#faf5ee", kerst: "#071d38" };
  document.querySelector('meta[name="theme-color"]').setAttribute("content", colors[theme] || colors.licht);
}

function pushSupported() {
  return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window &&
    (location.protocol === "https:" || ["localhost", "127.0.0.1"].includes(location.hostname));
}

function getPushRegistration() {
  if (!pushRegistrationPromise) {
    pushRegistrationPromise = navigator.serviceWorker.register("/sw.js")
      .then(() => navigator.serviceWorker.ready)
      .catch(error => {
        pushRegistrationPromise = null;
        throw error;
      });
  }
  return pushRegistrationPromise;
}

function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - base64String.length % 4) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = atob(base64);
  return Uint8Array.from(rawData, character => character.charCodeAt(0));
}

function syncPushControls() {
  const supported = pushSupported();
  const enabled = pushStatus.enabled;
  byId("push-enabled").disabled = !supported || pushBusy;
  byId("push-periodic").disabled = !supported || pushBusy || !enabled;
  byId("push-test").disabled = !supported || pushBusy || !enabled;
  byId("push-periodic-options").hidden = !enabled;
}

function updatePushStatus(status) {
  pushStatus = {
    enabled: Boolean(status.enabled),
    debugEnabled: Boolean(status.enabled && status.debugEnabled),
    nextTestAt: status.nextTestAt || null,
  };
  const enabled = pushStatus.enabled;
  const periodic = pushStatus.debugEnabled;
  byId("push-enabled").checked = enabled;
  byId("push-periodic").checked = periodic;
  byId("push-status").textContent = enabled
    ? "Aan op dit apparaat."
    : "Uit. Er worden geen pushmeldingen verstuurd.";
  if (!enabled) {
    byId("push-periodic-status").textContent = "";
    byId("push-test-status").textContent = "";
    syncPushControls();
    return;
  }
  if (!periodic) {
    byId("push-periodic-status").textContent = "Uit. Gebruik de testknop voor een eenmalige melding.";
    syncPushControls();
    return;
  }
  const nextTest = pushStatus.nextTestAt ? new Date(pushStatus.nextTestAt) : null;
  byId("push-periodic-status").textContent = nextTest && nextTest.getTime() > Date.now() + 5000
    ? `Aan. Volgende automatische test: ${formatDate(nextTest)}.`
    : "Aan. De eerste automatische test wordt zo verstuurd; daarna elke 5 minuten.";
  syncPushControls();
}

async function loadPushStatus() {
  pushBusy = true;
  syncPushControls();
  if (!pushSupported()) {
    updatePushStatus({ enabled: false, debugEnabled: false, nextTestAt: null });
    byId("push-status").textContent = "Pushmeldingen zijn hier niet beschikbaar. Gebruik een moderne browser via HTTPS.";
    pushBusy = false;
    syncPushControls();
    return;
  }
  try {
    const registration = await getPushRegistration();
    pushSubscription = await registration.pushManager.getSubscription();
    const query = pushSubscription ? `?endpoint=${encodeURIComponent(pushSubscription.endpoint)}` : "";
    const status = await api(`/api/push/config${query}`);
    updatePushStatus(status);
  } catch (error) {
    updatePushStatus({ enabled: false, debugEnabled: false, nextTestAt: null });
    byId("push-status").textContent = `Pushstatus opvragen mislukt: ${error.message}`;
  } finally {
    pushBusy = false;
    syncPushControls();
  }
}

async function ensurePushSubscription() {
  if (!pushSupported()) {
    throw new Error("Pushmeldingen zijn niet beschikbaar. Gebruik een moderne browser via HTTPS.");
  }
  if (Notification.permission !== "granted") {
    const permission = await Notification.requestPermission();
    if (permission !== "granted") {
      throw new Error("Toestemming voor meldingen is niet gegeven. Sta meldingen toe in de browserinstellingen.");
    }
  }
  const registration = await getPushRegistration();
  const existing = await registration.pushManager.getSubscription();
  if (existing) {
    return { subscription: existing, created: false };
  }
  const config = await api("/api/push/config");
  const subscription = await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: urlBase64ToUint8Array(config.publicKey),
  });
  return { subscription, created: true };
}

async function savePushSubscription(subscription, debug) {
  return api("/api/push/subscription", {
    method: "PUT",
    body: {
      subscription: subscription.toJSON(),
      debug,
      timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
    },
  });
}

async function removePushSubscription(subscription) {
  if (!subscription) {
    return;
  }
  await api("/api/push/subscription", {
    method: "DELETE",
    body: { endpoint: subscription.endpoint },
  });
  await subscription.unsubscribe().catch(() => false);
  if (pushSubscription?.endpoint === subscription.endpoint) {
    pushSubscription = null;
  }
}

async function setPushEnabled(event) {
  const enabled = event.target.checked;
  let subscription = null;
  let created = false;
  pushBusy = true;
  syncPushControls();
  try {
    if (enabled) {
      const result = await ensurePushSubscription();
      subscription = result.subscription;
      created = result.created;
      const status = await savePushSubscription(subscription, false);
      pushSubscription = subscription;
      updatePushStatus(status);
      showToast("Pushmeldingen ingeschakeld.");
    } else {
      const registration = await getPushRegistration();
      subscription = pushSubscription || await registration.pushManager.getSubscription();
      await removePushSubscription(subscription);
      updatePushStatus({ enabled: false, debugEnabled: false, nextTestAt: null });
      showToast("Pushmeldingen uitgeschakeld.");
    }
  } catch (error) {
    updatePushStatus(pushStatus);
    byId("push-status").textContent = error.message;
    showToast(error.message, true);
    if (created && subscription) {
      await subscription.unsubscribe().catch(() => false);
    }
  } finally {
    pushBusy = false;
    syncPushControls();
  }
}

async function setPushPeriodic(event) {
  const enabled = event.target.checked;
  let subscription = null;
  let created = false;
  pushBusy = true;
  syncPushControls();
  try {
    const result = await ensurePushSubscription();
    subscription = result.subscription;
    created = result.created;
    const status = await savePushSubscription(subscription, enabled);
    pushSubscription = subscription;
    updatePushStatus(status);
    showToast(enabled ? "Automatische testmeldingen ingeschakeld." : "Automatische testmeldingen uitgeschakeld.");
  } catch (error) {
    updatePushStatus(pushStatus);
    byId("push-periodic-status").textContent = error.message;
    showToast(error.message, true);
    if (created && subscription) {
      await subscription.unsubscribe().catch(() => false);
    }
  } finally {
    pushBusy = false;
    syncPushControls();
  }
}

async function testPushNotification() {
  if (!pushStatus.enabled) {
    return;
  }
  let subscription = null;
  let created = false;
  pushBusy = true;
  byId("push-test-status").textContent = "Test versturen…";
  syncPushControls();
  try {
    const result = await ensurePushSubscription();
    subscription = result.subscription;
    created = result.created;
    const test = await api("/api/push/test", {
      method: "POST",
      body: { endpoint: subscription.endpoint },
    });
    pushSubscription = subscription;
    byId("push-test-status").textContent = `Test verstuurd om ${formatDate(test.sentAt)}.`;
    showToast("Test pushmelding verstuurd.");
  } catch (error) {
    byId("push-test-status").textContent = error.message;
    showToast(error.message, true);
    if (created && subscription) {
      await subscription.unsubscribe().catch(() => false);
    }
  } finally {
    pushBusy = false;
    syncPushControls();
  }
}

function bindEvents() {
  document.querySelectorAll(".tab").forEach(tab => {
    tab.addEventListener("click", () => setView(tab.dataset.view));
  });
  byId("theme-select").addEventListener("change", event => applyTheme(event.target.value));
  byId("push-enabled").addEventListener("change", setPushEnabled);
  byId("push-periodic").addEventListener("change", setPushPeriodic);
  byId("push-test").addEventListener("click", testPushNotification);
  byId("push-info").addEventListener("click", () => byId("push-info-dialog").showModal());
  ["close-push-info", "confirm-push-info"].forEach(id => {
    byId(id).addEventListener("click", () => byId("push-info-dialog").close());
  });
  byId("push-info-dialog").addEventListener("click", event => {
    if (event.target === byId("push-info-dialog")) {
      byId("push-info-dialog").close();
    }
  });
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
  byId("search").addEventListener("input", renderAddresses);
  byId("search").addEventListener("change", renderAddresses);
  document.querySelectorAll(".sort-button").forEach(button => {
    button.addEventListener("click", () => {
      state.sortBy = button.dataset.sort;
      renderAddresses();
    });
  });
  byId("card-toggle").addEventListener("click", () => {
    state.cardFilterActive = !state.cardFilterActive;
    renderAddresses();
  });
  const changeCardYear = event => {
    const year = Number(event.target.value);
    if (!year) {
      return;
    }
    state.cardYear = year;
    byId("card-year").value = String(year);
    byId("card-filter-year").value = String(year);
    renderAddresses();
    if (state.view === "cards") {
      renderCards();
    }
  };
  byId("card-year").addEventListener("change", changeCardYear);
  byId("card-filter-year").addEventListener("change", changeCardYear);
  byId("activity-more").addEventListener("click", expandActivities);
  bindCollapsible("activity-panel", "adressen-activity-open", true);
  bindCollapsible("import-panel", "adressen-import-open", false);
  byId("copy-all").addEventListener("click", async () => {
    try {
      await copyText(allAddressesToText());
      showToast("Alle adressen gekopieerd.");
    } catch (error) {
      showToast(error.message, true);
    }
  });
  ["xlsx", "text"].forEach(format => {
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
  try {
    const savedTheme = storageGet("adressen-theme");
    const themes = ["licht", "donker", "ocean", "warm", "kerst"];
    applyTheme(themes.includes(savedTheme) ? savedTheme : "licht");
    bindEvents();
    await loadSession();
    await refreshData();
  } catch (error) {
    byId("address-list").replaceChildren(makeElement("p", "empty-state", error.message));
    byId("address-empty").hidden = true;
    showToast(error.message, true);
  }
  await loadPushStatus();
}

init();
