const API_BASE =
  window.DASHBOARD_API_BASE ||
  (window.location.origin &&
  window.location.origin !== "null" &&
  window.location.port !== "5500"
    ? window.location.origin
    : "http://localhost:8000");

const tokenKey = "streaming_dashboard_token";
let currentAccount = null;
let managementData = null;
let managementTab = "superadmin";

const authView = document.querySelector("#auth-view");
const dashboardView = document.querySelector("#dashboard-view");
const authMessage = document.querySelector("#auth-message");
const toast = document.querySelector("#toast");
const managementTabs = document.querySelector("#management-tabs");
const managementContent = document.querySelector("#management-content");

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function getToken() {
  return sessionStorage.getItem(tokenKey);
}

function setToken(token) {
  sessionStorage.setItem(tokenKey, token);
}

function clearToken() {
  sessionStorage.removeItem(tokenKey);
}

async function api(path, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };
  const token = getToken();
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  let payload = {};
  try {
    payload = await response.json();
  } catch {
    payload = {};
  }

  if (!response.ok) {
    const message =
      payload.detail || payload.message || `Request failed (${response.status})`;
    throw new Error(message);
  }

  return payload;
}

function showToast(message) {
  toast.textContent = message;
  toast.classList.remove("hidden");
  window.clearTimeout(showToast.timeout);
  showToast.timeout = window.setTimeout(() => {
    toast.classList.add("hidden");
  }, 3200);
}

function setAuthMessage(message) {
  authMessage.textContent = message;
}

function formatRole(role) {
  return role === "superadmin"
    ? "Superadmin"
    : role.charAt(0).toUpperCase() + role.slice(1);
}

function formatDate(value) {
  if (!value) {
    return "-";
  }
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
  }).format(new Date(value));
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem("streaming_dashboard_theme", theme);
  const label = theme === "dark" ? "Light mode" : "Dark mode";
  document.querySelector("#auth-theme-toggle").textContent = label;
  document.querySelector("#dashboard-theme-toggle").textContent = label;
}

function toggleTheme() {
  const theme =
    document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  applyTheme(theme);
}

function showAuth() {
  authView.classList.remove("hidden");
  dashboardView.classList.add("hidden");
}

function showDashboard() {
  authView.classList.add("hidden");
  dashboardView.classList.remove("hidden");
  renderAccount();
  showSection("account");
}

function renderAccount() {
  document.querySelector("#account-name").textContent = currentAccount.name;
  document.querySelector("#account-username").textContent =
    currentAccount.username;
  document.querySelector("#account-coins").textContent =
    currentAccount.coins;
  document.querySelector("#account-coins-expiry").textContent =
    currentAccount.coinExpiresAt
      ? formatDate(currentAccount.coinExpiresAt)
      : "-";
  document.querySelector("#account-role-badge").textContent =
    formatRole(currentAccount.role);
  document.querySelector("#topbar-role").textContent =
    formatRole(currentAccount.role);
  document.querySelector("#settings-form input[name='username']").value =
    currentAccount.username;

  document
    .querySelector('[data-section="management"]')
    .classList.toggle("hidden", currentAccount.role === "client");

  document
    .querySelector("#coin-expiry-card")
    .classList.toggle("hidden", currentAccount.role === "superadmin");
  document
    .querySelector("#superadmin-add-coins")
    .classList.toggle("hidden", currentAccount.role !== "superadmin");
}

function showSection(sectionName) {
  const sectionIds = {
    account: "account-section",
    live: "live-section",
    management: "management-section",
    settings: "settings-section",
  };

  Object.values(sectionIds).forEach((id) => {
    document.querySelector(`#${id}`).classList.add("hidden");
  });
  document.querySelector(`#${sectionIds[sectionName]}`).classList.remove(
    "hidden",
  );

  document.querySelectorAll(".menu-button").forEach((button) => {
    button.classList.toggle(
      "active",
      button.dataset.section === sectionName,
    );
  });

  document.querySelector(".sidebar").classList.remove("open");

  if (sectionName === "management") {
    loadManagement();
  }
}

function accountTable(accounts, emptyText) {
  if (!accounts.length) {
    return `<p class="empty-state">${escapeHtml(emptyText)}</p>`;
  }

  return `
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Name</th>
            <th>Username</th>
            <th>Password</th>
            <th>Role</th>
            <th>Coins</th>
            <th>Coin expiry</th>
            <th>Added</th>
          </tr>
        </thead>
        <tbody>
          ${accounts
            .map(
              (account) => `
                <tr>
                  <td>${escapeHtml(account.name)}</td>
                  <td>${escapeHtml(account.username)}</td>
                  <td>
                    <span class="password-cell">
                      <span
                        class="password-value"
                        data-password="${escapeHtml(account.password || "")}"
                        data-visible="false"
                      >••••••••</span>
                      ${
                        account.password
                          ? `<button
                              class="password-toggle"
                              type="button"
                              data-password-toggle
                              aria-label="Show password"
                              title="Show password"
                            >&#128065;</button>`
                          : ""
                      }
                    </span>
                  </td>
                  <td>${escapeHtml(formatRole(account.role))}</td>
                  <td>${account.coins}</td>
                  <td>${escapeHtml(formatDate(account.coinExpiresAt))}</td>
                  <td>${escapeHtml(formatDate(account.createdAt))}</td>
                </tr>
              `,
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;
}

function accountForm(role, title, helper) {
  const roleLabel = role === "admin" ? "Admin" : "Client";
  return `
    <article class="management-panel">
      <h3>${escapeHtml(title)}</h3>
      <p>${escapeHtml(helper)}</p>
      <form class="account-form" data-create-role="${role}">
        <label>
          Name
          <input name="name" required />
        </label>
        <label>
          Username
          <input name="username" minlength="3" required />
        </label>
        <label>
          Password
          <input name="password" type="password" minlength="6" required />
        </label>
        <label>
          Coins to issue
          <input name="coins" type="number" min="0" step="1" required />
        </label>
        <button class="primary-button" type="submit">
          Create ${roleLabel}
        </button>
      </form>
      <p class="form-message" data-form-message></p>
    </article>
  `;
}

function renderManagementTabs() {
  const tabs =
    currentAccount.role === "superadmin"
      ? [
          ["superadmin", "Superadmin"],
          ["admin", "Admin"],
        ]
      : currentAccount.role === "admin"
        ? [["admin", "Admin"]]
        : [];

  if (!tabs.some(([key]) => key === managementTab)) {
    managementTab = tabs[0][0];
  }

  managementTabs.innerHTML = tabs
    .map(
      ([key, label]) => `
        <button
          class="management-tab ${key === managementTab ? "active" : ""}"
          data-management-tab="${key}"
          type="button"
        >
          ${label}
        </button>
      `,
    )
    .join("");
}

function renderManagementContent() {
  const role = currentAccount.role;
  const data = managementData;

  if (role === "superadmin" && managementTab === "superadmin") {
    managementContent.innerHTML = `
      ${accountForm(
        "admin",
        "Add Admin",
        "Create an admin account and issue coins from the superadmin balance.",
      )}
      <article class="management-panel">
        <h3>Admin accounts</h3>
        ${accountTable(data.admins, "No admin accounts yet.")}
      </article>
      ${accountForm(
        "client",
        "Add Client",
        "Create a client account and issue coins from the superadmin balance.",
      )}
      <article class="management-panel">
        <h3>Client Accounts</h3>
        ${accountTable(
          data.superadminClients,
          "No clients issued by superadmin.",
        )}
      </article>
    `;
    return;
  }

  if (role === "superadmin" && managementTab === "admin") {
    managementContent.innerHTML = `
      <article class="management-panel">
        <h3>Clients issued by admins</h3>
        ${accountTable(data.adminClients, "No clients issued by admins.")}
      </article>
    `;
    return;
  }

  if (role === "admin") {
    managementContent.innerHTML = `
      ${accountForm(
        "client",
        "Add Client",
        "Create a client account and issue coins from your admin balance.",
      )}
      <article class="management-panel">
        <h3>Client Accounts</h3>
        ${accountTable(data.clients, "No client accounts yet.")}
      </article>
    `;
    return;
  }

  managementContent.innerHTML = "";
}

async function loadManagement() {
  try {
    managementData = await api("/api/dashboard/meeting-management");
    document.querySelector("#management-coins").textContent =
      managementData.balance;
    renderManagementTabs();
    renderManagementContent();
  } catch (error) {
    showToast(error.message);
  }
}

async function handleCreateAccount(form) {
  const role = form.dataset.createRole;
  const formData = new FormData(form);
  const message = form.parentElement.querySelector("[data-form-message]");
  const payload = {
    name: formData.get("name").trim(),
    username: formData.get("username").trim(),
    password: formData.get("password"),
    coins: Number(formData.get("coins")),
  };

  message.textContent = "";
  try {
    const response = await api(`/api/dashboard/accounts/${role}`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    currentAccount.coins = response.balance;
    renderAccount();
    form.reset();
    showToast(`${role === "admin" ? "Admin" : "Client"} account created`);
    await loadManagement();
  } catch (error) {
    message.textContent = error.message;
  }
}

async function handleLogin(event) {
  event.preventDefault();
  setAuthMessage("");
  const formData = new FormData(event.currentTarget);
  try {
    const response = await api("/api/dashboard/login", {
      method: "POST",
      body: JSON.stringify({
        username: formData.get("username"),
        password: formData.get("password"),
      }),
    });
    setToken(response.token);
    currentAccount = response.account;
    showDashboard();
  } catch (error) {
    setAuthMessage(error.message);
  }
}

async function handleSettings(event) {
  event.preventDefault();
  const message = document.querySelector("#settings-message");
  message.textContent = "";
  const formData = new FormData(event.currentTarget);
  const payload = {
    username: formData.get("username").trim(),
  };
  const password = formData.get("password");
  const confirmPassword = formData.get("confirmPassword");
  if (password && password !== confirmPassword) {
    message.textContent = "Passwords don't match.";
    return;
  }

  async function handleAddCoins(event) {
    event.preventDefault();
    const message = document.querySelector("#add-coins-message");
    message.textContent = "";
    const formData = new FormData(event.currentTarget);
    const amount = Number(formData.get("amount"));

    try {
      const response = await api("/api/dashboard/add-coins", {
        method: "POST",
        body: JSON.stringify({ amount }),
      });
      currentAccount.coins = response.balance;
      renderAccount();
      event.currentTarget.reset();
      message.textContent = "Coins added.";
    } catch (error) {
      message.textContent = error.message;
    }
  }
  if (password) {
    payload.password = password;
  }

  try {
    const response = await api("/api/dashboard/account", {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    setToken(response.token);
    currentAccount = response.account;
    renderAccount();
    event.currentTarget.querySelector("[name='password']").value = "";
    event.currentTarget.querySelector("[name='confirmPassword']").value = "";
    message.textContent = "Account settings saved.";
  } catch (error) {
    message.textContent = error.message;
  }
}

async function restoreSession() {
  if (!getToken()) {
    showAuth();
    return;
  }

  try {
    const response = await api("/api/dashboard/me");
    currentAccount = response.account;
    showDashboard();
  } catch {
    clearToken();
    showAuth();
  }
}

document.querySelectorAll("[data-auth-tab]").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll("[data-auth-tab]").forEach((item) => {
      item.classList.toggle("active", item === tab);
    });
    document.querySelector("#login-form").classList.toggle(
      "hidden",
      tab.dataset.authTab !== "login",
    );
    setAuthMessage("");
  });
});

document.querySelector("#login-form").addEventListener("submit", handleLogin);
document.querySelector("#settings-form").addEventListener("submit", handleSettings);
document.querySelector("#add-coins-form").addEventListener("submit", handleAddCoins);

document.querySelectorAll(".menu-button").forEach((button) => {
  button.addEventListener("click", () => showSection(button.dataset.section));
});

managementTabs.addEventListener("click", (event) => {
  const tab = event.target.closest("[data-management-tab]");
  if (!tab) {
    return;
  }
  managementTab = tab.dataset.managementTab;
  renderManagementTabs();
  renderManagementContent();
});

managementContent.addEventListener("submit", (event) => {
  const form = event.target.closest("[data-create-role]");
  if (!form) {
    return;
  }
  event.preventDefault();
  handleCreateAccount(form);
});

managementContent.addEventListener("click", (event) => {
  const button = event.target.closest("[data-password-toggle]");
  if (!button) {
    return;
  }

  const passwordValue = button.previousElementSibling;
  const visible = passwordValue.dataset.visible === "true";
  passwordValue.textContent = visible
    ? "••••••••"
    : passwordValue.dataset.password;
  passwordValue.dataset.visible = visible ? "false" : "true";
  button.setAttribute(
    "aria-label",
    visible ? "Show password" : "Hide password",
  );
  button.setAttribute(
    "title",
    visible ? "Show password" : "Hide password",
  );
});

document.querySelector("#logout-button").addEventListener("click", () => {
  clearToken();
  currentAccount = null;
  showAuth();
});

document.querySelector("#menu-toggle").addEventListener("click", () => {
  document.querySelector(".sidebar").classList.toggle("open");
});

document
  .querySelector("#auth-theme-toggle")
  .addEventListener("click", toggleTheme);
document
  .querySelector("#dashboard-theme-toggle")
  .addEventListener("click", toggleTheme);

const savedTheme = localStorage.getItem("streaming_dashboard_theme");
applyTheme(savedTheme === "dark" ? "dark" : "light");
restoreSession();
