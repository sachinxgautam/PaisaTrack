(() => {
  let csrfToken = null;
  let csrfRequest = null;
  const financeChannel = "BroadcastChannel" in window ? new BroadcastChannel("paisatrack-finance") : null;

  const getCsrfToken = async (refresh = false) => {
    if (refresh) csrfToken = null;
    if (csrfToken) return csrfToken;
    if (!csrfRequest) {
      csrfRequest = fetch("/api/auth/csrf", { credentials: "same-origin", cache: "no-store" })
        .then(async (response) => {
          const body = await response.json();
          if (!response.ok || !body.csrf_token) throw new Error(body.error || "Could not start a secure session.");
          csrfToken = body.csrf_token;
          return csrfToken;
        })
        .finally(() => { csrfRequest = null; });
    }
    return csrfRequest;
  };

  const api = async (path, options = {}) => {
    const method = (options.method || "GET").toUpperCase();
    const headers = { Accept: "application/json", ...(options.headers || {}) };
    const requestOptions = { ...options, method, headers, credentials: "same-origin" };
    if (options.body && typeof options.body !== "string") {
      headers["Content-Type"] = "application/json";
      requestOptions.body = JSON.stringify(options.body);
    }
    if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
      headers["X-CSRF-Token"] = headers["X-CSRF-Token"] || await getCsrfToken();
    }
    const response = await fetch(path, requestOptions);
    const payload = response.status === 204 ? null : await response.json().catch(() => ({}));
    if (response.status === 401) {
      if (!location.pathname.startsWith("/login") && !location.pathname.startsWith("/register")) {
        location.assign("/login");
      }
      throw new Error(payload?.error || "Please sign in to continue.");
    }
    if (!response.ok) throw new Error(payload?.error || "Something went wrong. Please try again.");
    if (payload?.csrf_token) csrfToken = payload.csrf_token;
    return payload;
  };

  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);

  const money = (value, compact = localStorage.getItem("pt-compact") === "true") => {
    const amount = Number(value || 0);
    return new Intl.NumberFormat("en-IN", {
      style: "currency", currency: "INR", maximumFractionDigits: 2,
      notation: compact && Math.abs(amount) >= 100000 ? "compact" : "standard",
    }).format(amount);
  };

  const dateLabel = (isoDate, options = { day: "numeric", month: "short", year: "numeric" }) => {
    if (!isoDate) return "—";
    const [year, month, day] = isoDate.split("-").map(Number);
    return new Intl.DateTimeFormat("en-IN", options).format(new Date(year, month - 1, day));
  };

  const monthKey = (dateValue = new Date()) => `${dateValue.getFullYear()}-${String(dateValue.getMonth() + 1).padStart(2, "0")}`;
  const monthLabel = (value, options = { month: "short" }) => {
    const [year, month] = value.split("-").map(Number);
    return new Intl.DateTimeFormat("en-IN", options).format(new Date(year, month - 1, 1));
  };

  const toast = (message, kind = "success") => {
    const region = document.getElementById("toast-region");
    if (!region) return;
    const item = document.createElement("div");
    item.className = `toast toast-${kind}`;
    item.setAttribute("role", "status");
    item.textContent = message;
    region.append(item);
    requestAnimationFrame(() => item.classList.add("is-visible"));
    window.setTimeout(() => {
      item.classList.remove("is-visible");
      window.setTimeout(() => item.remove(), 240);
    }, 3300);
  };

  const setButtonBusy = (button, busy, busyText = "Saving…") => {
    if (!button) return;
    if (busy) {
      button.dataset.originalText = button.innerHTML;
      button.innerHTML = `<span class="button-spinner"></span>${escapeHtml(busyText)}`;
      button.disabled = true;
    } else {
      button.innerHTML = button.dataset.originalText || button.innerHTML;
      button.disabled = false;
    }
  };

  const notifyFinanceChanged = () => {
    if (financeChannel) {
      financeChannel.postMessage({ type: "finance-changed", at: Date.now() });
      return;
    }
    try {
      localStorage.setItem("pt-finance-changed", String(Date.now()));
    } catch (_) {
      // Same-tab page navigation still refreshes from the database.
    }
  };

  const onFinanceChanged = (callback) => {
    if (financeChannel) {
      financeChannel.addEventListener("message", (event) => {
        if (event.data?.type === "finance-changed") callback();
      });
    } else {
      window.addEventListener("storage", (event) => {
        if (event.key === "pt-finance-changed") callback();
      });
    }
  };

  document.addEventListener("click", async (event) => {
    const logoutButton = event.target.closest("[data-logout]");
    if (logoutButton) {
      event.preventDefault();
      setButtonBusy(logoutButton, true, "Signing out…");
      try {
        await api("/api/auth/logout", { method: "POST" });
        location.assign("/login");
      } catch (error) {
        toast(error.message, "error");
        setButtonBusy(logoutButton, false);
      }
    }
    const closeButton = event.target.closest("[data-close-modal]");
    if (closeButton) closeButton.closest(".modal-backdrop")?.classList.add("hidden");
  });

  document.addEventListener("click", (event) => {
    if (event.target.classList.contains("modal-backdrop")) event.target.classList.add("hidden");
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") document.querySelectorAll(".modal-backdrop:not(.hidden)").forEach((modal) => modal.classList.add("hidden"));
  });

  const today = document.getElementById("today-label");
  if (today) today.textContent = new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short" }).format(new Date());
  if (localStorage.getItem("pt-motion") === "true") document.documentElement.classList.add("reduce-motion");

  window.PaisaTrack = { api, getCsrfToken, escapeHtml, money, dateLabel, monthKey, monthLabel, toast, setButtonBusy, notifyFinanceChanged, onFinanceChanged };
})();
