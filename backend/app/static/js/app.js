"use strict";

(() => {
  const TOKEN_KEY = "parkease.access-token";
  const THEME_KEY = "parkease.theme";
  const MEASUREMENT_CONSENT_KEY = "parkease.measurement-consent";
  const UTM_KEY = "parkease.utm";
  const CONVERSION_KEY = "parkease.conversions";
  const UTM_NAMES = ["utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content"];

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const announcements = $("#site-announcements");
  let accessToken = null;
  let hasPassword = true;
  let measurementAllowed = false;
  let googleButtonInitialized = false;
  let googleScriptPromise = null;
  let currentBookingPage = 1;
  let currentBookingPages = 1;

  function announce(message) {
    if (announcements) announcements.textContent = message;
  }

  function storageGet(storage, key) {
    try {
      return storage.getItem(key);
    } catch (error) {
      console.error(`Unable to read browser storage key "${key}".`, error);
      announce("Browser storage is unavailable. Some preferences may not be remembered.");
      return null;
    }
  }

  function storageSet(storage, key, value) {
    try {
      storage.setItem(key, value);
      return true;
    } catch (error) {
      console.error(`Unable to save browser storage key "${key}".`, error);
      announce("Browser storage is unavailable. Your current session may not persist after reload.");
      return false;
    }
  }

  function storageRemove(storage, key) {
    try {
      storage.removeItem(key);
    } catch (error) {
      console.error(`Unable to remove browser storage key "${key}".`, error);
      announce("Browser storage could not be cleared. Close this browser tab to end its local session.");
    }
  }

  function applyTheme(theme, persist = false) {
    const nextTheme = theme === "dark" ? "dark" : "light";
    document.documentElement.dataset.theme = nextTheme;
    const toggle = $("#theme-toggle");
    if (toggle) {
      toggle.setAttribute(
        "aria-label",
        nextTheme === "dark" ? "Switch to light theme" : "Switch to dark theme",
      );
      toggle.setAttribute("aria-pressed", String(nextTheme === "dark"));
    }
    if (persist) storageSet(localStorage, THEME_KEY, nextTheme);
  }

  function initTheme() {
    const savedTheme = storageGet(localStorage, THEME_KEY);
    const preferredTheme = window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
    applyTheme(savedTheme === "dark" || savedTheme === "light" ? savedTheme : preferredTheme);
    $("#theme-toggle")?.addEventListener("click", () => {
      applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark", true);
    });
  }

  function initStorageNotice() {
    const notice = $("#storage-notice");
    const dismiss = $("#dismiss-storage-notice");
    const allow = $("#allow-measurement");
    if (!notice || !dismiss || !allow) return;
    const consent = storageGet(sessionStorage, MEASUREMENT_CONSENT_KEY);
    measurementAllowed = consent === "allowed";
    notice.hidden = consent === "essential" || consent === "allowed";
    dismiss.addEventListener("click", () => {
      measurementAllowed = false;
      storageRemove(sessionStorage, UTM_KEY);
      storageRemove(sessionStorage, CONVERSION_KEY);
      storageSet(sessionStorage, MEASUREMENT_CONSENT_KEY, "essential");
      notice.hidden = true;
    });
    allow.addEventListener("click", () => {
      measurementAllowed = storageSet(sessionStorage, MEASUREMENT_CONSENT_KEY, "allowed");
      notice.hidden = true;
      captureAttribution();
      announce(
        measurementAllowed
          ? "Optional campaign measurement is on for this browser tab."
          : "Your choice could not be saved, so optional campaign measurement remains off.",
      );
    });
    $("#change-storage-settings")?.addEventListener("click", () => {
      measurementAllowed = false;
      storageRemove(sessionStorage, UTM_KEY);
      storageRemove(sessionStorage, CONVERSION_KEY);
      storageRemove(sessionStorage, MEASUREMENT_CONSENT_KEY);
      notice.hidden = false;
      $("#dismiss-storage-notice").focus();
    });
  }

  function captureAttribution() {
    if (!measurementAllowed) return;
    const params = new URLSearchParams(window.location.search);
    const attribution = {};
    for (const key of UTM_NAMES) {
      const value = params.get(key);
      if (value) attribution[key] = value.replace(/[\u0000-\u001f\u007f]/g, "").slice(0, 100);
    }
    if (Object.keys(attribution).length) {
      storageSet(sessionStorage, UTM_KEY, JSON.stringify(attribution));
    }
  }

  function trackConversion(eventName) {
    if (!measurementAllowed) return;
    let attribution = {};
    const storedAttribution = storageGet(sessionStorage, UTM_KEY);
    if (storedAttribution) {
      try {
        attribution = JSON.parse(storedAttribution);
      } catch (error) {
        console.error("Stored campaign attribution could not be read.", error);
        storageRemove(sessionStorage, UTM_KEY);
        announce("Campaign attribution could not be read and has been cleared.");
      }
    }

    const event = {
      event: eventName,
      occurred_at: new Date().toISOString(),
      attribution,
    };
    const storedEvents = storageGet(sessionStorage, CONVERSION_KEY);
    let events = [];
    if (storedEvents) {
      try {
        const parsed = JSON.parse(storedEvents);
        events = Array.isArray(parsed) ? parsed : [];
      } catch (error) {
        console.error("Stored conversion events could not be read.", error);
        announce("A previous local conversion record could not be read.");
      }
    }
    storageSet(sessionStorage, CONVERSION_KEY, JSON.stringify([...events.slice(-19), event]));
    window.dispatchEvent(new CustomEvent("parkease:conversion", { detail: event }));
  }

  class ApiError extends Error {
    constructor(message, status, code) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.code = code;
    }
  }

  async function apiRequest(path, { method = "GET", body, authenticated = false } = {}) {
    const headers = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (authenticated && accessToken) headers.Authorization = `Bearer ${accessToken}`;
    let response;
    try {
      response = await fetch(path, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        credentials: "same-origin",
      });
    } catch (error) {
      console.error("ParkEase API request failed.", error);
      throw new ApiError("Could not reach ParkEase. Check your connection and try again.", 0);
    }

    let payload;
    try {
      payload = await response.json();
    } catch (error) {
      console.error("ParkEase returned a response that was not valid JSON.", error);
      throw new ApiError("The server returned an unexpected response. Please try again.", response.status);
    }
    if (!response.ok) {
      if (authenticated && response.status === 401) expireSession();
      throw new ApiError(
        payload.message || "That request could not be completed.",
        response.status,
        payload.error,
      );
    }
    return payload;
  }

  function setFormMessage(element, message, kind = "") {
    if (!element) return;
    element.textContent = message;
    if (kind) element.dataset.kind = kind;
    else delete element.dataset.kind;
  }

  function setBusy(form, busy, label) {
    const button = $("button[type='submit']", form);
    if (!button) return;
    if (busy) {
      button.dataset.originalLabel = button.textContent.trim();
      button.textContent = label;
      button.disabled = true;
      button.classList.add("is-loading");
      button.setAttribute("aria-busy", "true");
    } else {
      button.textContent = button.dataset.originalLabel || label;
      button.disabled = false;
      button.classList.remove("is-loading");
      button.removeAttribute("aria-busy");
    }
  }

  function openAuth(mode = "login") {
    const dialog = $("#auth-dialog");
    if (!dialog) return;
    setAuthMode(mode);
    if (!dialog.open) dialog.showModal();
    initGoogleSignIn();
    requestAnimationFrame(() => $(mode === "register" ? "#register-name" : "#login-email")?.focus());
  }

  function setAuthMode(mode) {
    const register = mode === "register";
    const loginTab = $("#login-tab");
    const registerTab = $("#register-tab");
    if (!loginTab || !registerTab) return;
    loginTab.setAttribute("aria-selected", String(!register));
    registerTab.setAttribute("aria-selected", String(register));
    loginTab.tabIndex = register ? -1 : 0;
    registerTab.tabIndex = register ? 0 : -1;
    $("#login-panel").hidden = register;
    $("#register-panel").hidden = !register;
    $("#auth-dialog-title").textContent = register ? "Create your account." : "Welcome back.";
    setFormMessage($("#login-message"), "");
    setFormMessage($("#register-message"), "");
  }

  function clearSession() {
    accessToken = null;
    storageRemove(sessionStorage, TOKEN_KEY);
    const dashboard = $("#dashboard");
    const hero = $("#hero-section");
    if (dashboard) dashboard.hidden = true;
    if (hero) hero.hidden = false;
    const headerAuth = $(".header-auth");
    if (headerAuth) headerAuth.textContent = "Sign in";
  }

  function expireSession() {
    clearSession();
    announce("Your sign-in session has expired. Please sign in again.");
  }

  function showDashboard() {
    const dashboard = $("#dashboard");
    const hero = $("#hero-section");
    if (dashboard) dashboard.hidden = false;
    if (hero) hero.hidden = true;
    $("#dashboard")?.scrollIntoView({ behavior: "smooth", block: "start" });
    announce("Your account dashboard is ready.");
  }

  function updateProfileFields(user) {
    $("#dashboard-name").textContent = user.name;
    $("#profile-name").value = user.name;
    $("#profile-email").value = user.email;
    hasPassword = user.has_password !== false;
    $("#current-password-field").hidden = !hasPassword;
    $("#current-password").required = hasPassword;
    $("#password-title").textContent = hasPassword ? "Change password" : "Set a password";
    $("#password-submit").textContent = hasPassword ? "Update password" : "Set password";
    const headerAuth = $(".header-auth");
    if (headerAuth) headerAuth.textContent = "My account";
    const adminPanel = $("#admin-panel");
    if (adminPanel) adminPanel.hidden = user.role !== "admin";
    const adminButton = $("#dashboard-admin-button");
    if (adminButton) adminButton.hidden = user.role !== "admin";
  }

  async function loadDashboard(fallbackUser) {
    try {
      const { user } = await apiRequest("/api/auth/me", { authenticated: true });
      updateProfileFields(user);
      showDashboard();
      if (user.role === "admin") await loadAdminUsers();
    } catch (error) {
      if (error.status === 401) return;
      if (!fallbackUser) throw error;
      updateProfileFields(fallbackUser);
      showDashboard();
      setFormMessage($("#profile-message"), error.message, "error");
    }
    await loadBookings(1);
  }

  function formValues(form) {
    return Object.fromEntries(new FormData(form).entries());
  }

  async function submitAuthForm(form, mode) {
    const message = $(`#${mode}-message`);
    setFormMessage(message, "");
    if (!form.reportValidity()) return;
    setBusy(form, true, mode === "login" ? "Signing in…" : "Creating account…");
    try {
      if (mode === "register") {
        const values = formValues(form);
        await apiRequest("/api/auth/register", { method: "POST", body: values });
        trackConversion("registration_completed");
        form.reset();
        setAuthMode("login");
        setFormMessage($("#login-message"), "Account created. Sign in to continue.", "success");
        $("#login-email").value = values.email;
        $("#login-email").focus();
      } else {
        const result = await apiRequest("/api/auth/login", {
          method: "POST",
          body: formValues(form),
        });
        accessToken = result.access_token;
        storageSet(sessionStorage, TOKEN_KEY, accessToken);
        trackConversion("login_completed");
        form.reset();
        $("#auth-dialog").close();
        await loadDashboard(result.user);
      }
    } catch (error) {
      setFormMessage(message, error.message, "error");
    } finally {
      setBusy(form, false, mode === "login" ? "Sign in" : "Create account");
    }
  }

  function formatDate(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value || "Date unavailable";
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    }).format(date);
  }

  function renderBookings(bookings, pagination) {
    const container = $("#bookings-content");
    if (!container) return;
    container.replaceChildren();
    if (!bookings.length) {
      const empty = document.createElement("p");
      empty.className = "empty-state";
      empty.textContent = "No bookings are currently linked to this account.";
      container.append(empty);
    } else {
      for (const booking of bookings) {
        const row = document.createElement("article");
        row.className = "booking-row";
        const details = document.createElement("div");
        const location = document.createElement("p");
        location.className = "booking-location";
        location.textContent = booking.parking_location;
        const meta = document.createElement("p");
        meta.className = "booking-meta";
        meta.textContent = `${formatDate(booking.starts_at)} – ${formatDate(booking.ends_at)}`;
        const status = document.createElement("span");
        status.className = "booking-status";
        status.textContent = booking.status;
        details.append(location, meta, status);
        const copy = document.createElement("button");
        copy.className = "booking-copy";
        copy.type = "button";
        copy.textContent = `Copy #${booking.id}`;
        copy.setAttribute("aria-label", `Copy booking number ${booking.id}`);
        copy.addEventListener("click", async () => {
          try {
            await navigator.clipboard.writeText(String(booking.id));
            announce(`Booking number ${booking.id} copied.`);
          } catch (error) {
            console.error("Could not copy the booking number.", error);
            announce("Could not copy the booking number. Check clipboard permissions.");
          }
        });
        row.append(details, copy);
        container.append(row);
      }
    }

    currentBookingPage = pagination.page;
    currentBookingPages = pagination.pages;
    if (pagination.pages > 1) {
      const controls = document.createElement("div");
      controls.className = "booking-pagination";
      const summary = document.createElement("span");
      summary.textContent = `Page ${pagination.page} of ${pagination.pages} · ${pagination.total} bookings`;
      const previous = document.createElement("button");
      previous.className = "button button-outline button-small";
      previous.type = "button";
      previous.textContent = "Previous";
      previous.disabled = pagination.page <= 1;
      previous.addEventListener("click", () => loadBookings(currentBookingPage - 1));
      const next = document.createElement("button");
      next.className = "button button-outline button-small";
      next.type = "button";
      next.textContent = "Next";
      next.disabled = pagination.page >= pagination.pages;
      next.addEventListener("click", () => loadBookings(currentBookingPage + 1));
      controls.append(summary, previous, next);
      container.append(controls);
    }
  }

  async function loadBookings(page = 1) {
    const container = $("#bookings-content");
    const refresh = $("#refresh-bookings");
    if (container) {
      container.replaceChildren();
      const loading = document.createElement("p");
      loading.className = "loading-text";
      loading.textContent = "Loading your bookings…";
      container.append(loading);
    }
    if (refresh) {
      refresh.disabled = true;
      refresh.classList.add("is-loading");
      refresh.setAttribute("aria-busy", "true");
    }
    try {
      const result = await apiRequest(`/api/bookings?page=${page}&per_page=20`, {
        authenticated: true,
      });
      renderBookings(result.bookings, result.pagination);
    } catch (error) {
      if (error.status !== 401 && container) {
        const message = document.createElement("p");
        message.className = "form-message";
        message.dataset.kind = "error";
        message.textContent = error.message;
        container.replaceChildren(message);
      }
    } finally {
      if (refresh) {
        refresh.disabled = false;
        refresh.classList.remove("is-loading");
        refresh.removeAttribute("aria-busy");
      }
    }
  }

  async function loadAdminUsers() {
    const container = $("#admin-users");
    if (!container) return;
    container.textContent = "Loading users…";
    try {
      const result = await apiRequest("/api/admin/users?per_page=100", {
        authenticated: true,
      });
      container.replaceChildren();
      if (!result.users.length) {
        const empty = document.createElement("p");
        empty.className = "empty-state";
        empty.textContent = "No users found.";
        container.append(empty);
        return;
      }
      for (const user of result.users) {
        const row = document.createElement("div");
        row.className = "admin-user";
        const identity = document.createElement("div");
        const name = document.createElement("p");
        name.className = "admin-user-name";
        name.textContent = user.name;
        const email = document.createElement("p");
        email.className = "admin-user-email";
        email.textContent = user.email;
        identity.append(name, email);

        const select = document.createElement("select");
        select.className = "admin-role";
        select.setAttribute("aria-label", `Role for ${user.name}`);
        for (const role of ["user", "admin"]) {
          const option = document.createElement("option");
          option.value = role;
          option.textContent = role;
          option.selected = user.role === role;
          select.append(option);
        }
        const save = document.createElement("button");
        save.className = "button button-outline button-small admin-save";
        save.type = "button";
        save.textContent = "Save role";
        save.addEventListener("click", async () => {
          save.disabled = true;
          try {
            await apiRequest(`/api/admin/users/${user.id}/role`, {
              method: "PATCH",
              authenticated: true,
              body: { role: select.value },
            });
            announce(`Role updated for ${user.name}.`);
          } catch (error) {
            announce(`Could not update ${user.name}'s role. ${error.message}`);
          } finally {
            save.disabled = false;
          }
        });
        row.append(identity, select, save);
        container.append(row);
      }
    } catch (error) {
      const message = document.createElement("p");
      message.className = "form-message";
      message.dataset.kind = "error";
      message.textContent = error.message;
      container.replaceChildren(message);
    }
  }

  async function submitProfile(form) {
    const message = $("#profile-message");
    setFormMessage(message, "");
    if (!form.reportValidity()) return;
    setBusy(form, true, "Saving…");
    try {
      const result = await apiRequest("/api/auth/me", {
        method: "PATCH",
        authenticated: true,
        body: formValues(form),
      });
      updateProfileFields(result.user);
      setFormMessage(message, "Your profile has been updated.", "success");
      announce("Your profile has been updated.");
    } catch (error) {
      setFormMessage(message, error.message, "error");
    } finally {
      setBusy(form, false, "Save changes");
    }
  }

  async function submitPassword(form) {
    const message = $("#password-message");
    setFormMessage(message, "");
    if (!form.reportValidity()) return;
    setBusy(form, true, "Updating…");
    try {
      const body = formValues(form);
      if (!hasPassword) delete body.current_password;
      const result = await apiRequest(
        hasPassword ? "/api/auth/change-password" : "/api/auth/set-password",
        {
        method: "POST",
        authenticated: true,
          body,
        },
      );
      form.reset();
      if (!hasPassword) {
        hasPassword = true;
        $("#current-password-field").hidden = false;
        $("#current-password").required = true;
        $("#password-title").textContent = "Change password";
        $("#password-submit").textContent = "Update password";
        $("#password-submit").dataset.originalLabel = "Update password";
      }
      setFormMessage(message, result.message, "success");
      announce(result.message);
    } catch (error) {
      setFormMessage(message, error.message, "error");
    } finally {
      setBusy(form, false, "Update password");
    }
  }

  async function handleGoogleCredential(response) {
    const message = $("#google-message");
    const container = $("#google-button-container");
    setFormMessage(message, "");
    if (!response || !response.credential) {
      setFormMessage(message, "Google did not return a sign-in credential. Please try again.", "error");
      return;
    }
    if (container) {
      container.setAttribute("aria-busy", "true");
      container.classList.add("is-loading");
    }
    try {
      const result = await apiRequest("/api/auth/google", {
        method: "POST",
        body: { credential: response.credential },
      });
      accessToken = result.access_token;
      storageSet(sessionStorage, TOKEN_KEY, accessToken);
      trackConversion(result.is_new_user ? "registration_completed" : "login_completed");
      $("#auth-dialog").close();
      await loadDashboard(result.user);
    } catch (error) {
      setFormMessage(message, error.message, "error");
    } finally {
      if (container) {
        container.removeAttribute("aria-busy");
        container.classList.remove("is-loading");
      }
    }
  }

  function loadGoogleIdentityScript() {
    if (window.google?.accounts?.id) return Promise.resolve();
    if (googleScriptPromise) return googleScriptPromise;
    googleScriptPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://accounts.google.com/gsi/client";
      script.async = true;
      script.onload = resolve;
      script.onerror = () => {
        script.remove();
        reject(new Error("Google sign-in could not load."));
      };
      document.head.append(script);
    });
    return googleScriptPromise;
  }

  async function initGoogleSignIn() {
    const container = $("#google-button-container");
    if (!container || googleButtonInitialized) return;
    window.googleCredentialCallback = handleGoogleCredential;
    container.setAttribute("aria-busy", "true");
    setFormMessage($("#google-message"), "Loading Google sign-in…");
    try {
      await loadGoogleIdentityScript();
      const googleIdentity = window.google?.accounts?.id;
      if (!googleIdentity) throw new Error("Google sign-in did not initialize.");
      googleIdentity.initialize({
        client_id: container.dataset.clientId,
        callback: window.googleCredentialCallback,
        ux_mode: "popup",
      });
      const buttonWidth = Math.min(400, Math.max(220, window.innerWidth - 100));
      googleIdentity.renderButton(container, {
        theme: "outline",
        size: "large",
        text: "continue_with",
        shape: "rectangular",
        width: buttonWidth,
      });
      googleButtonInitialized = true;
      setFormMessage($("#google-message"), "");
    } catch (error) {
      console.error("Could not initialize Google sign-in.", error);
      setFormMessage(
        $("#google-message"),
        "Google sign-in could not load. Check your connection and try again.",
        "error",
      );
      googleScriptPromise = null;
    } finally {
      container.removeAttribute("aria-busy");
    }
  }

  async function signOut() {
    const confirmButton = $("#confirm-logout");
    confirmButton.disabled = true;
    confirmButton.classList.add("is-loading");
    try {
      await apiRequest("/api/auth/logout", { method: "POST", authenticated: true });
      clearSession();
      announce("You have signed out.");
    } catch (error) {
      clearSession();
      announce(
        error.status === 401
          ? "Your local session ended; the token was already expired or revoked."
          : `Signed out on this device, but the server could not confirm token revocation: ${error.message}`,
      );
    } finally {
      confirmButton.disabled = false;
      confirmButton.classList.remove("is-loading");
      $("#confirm-dialog").close();
    }
  }

  function initNavigation() {
    const toggle = $("#mobile-menu-toggle");
    const navigation = $("#primary-navigation");
    if (toggle && navigation) {
      toggle.addEventListener("click", () => {
        const open = toggle.getAttribute("aria-expanded") !== "true";
        toggle.setAttribute("aria-expanded", String(open));
        toggle.setAttribute("aria-label", open ? "Close navigation menu" : "Open navigation menu");
        navigation.classList.toggle("is-open", open);
      });
      $$("a", navigation).forEach((link) => {
        link.addEventListener("click", () => {
          toggle.setAttribute("aria-expanded", "false");
          toggle.setAttribute("aria-label", "Open navigation menu");
          navigation.classList.remove("is-open");
        });
      });
    }

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && toggle && navigation?.classList.contains("is-open")) {
        toggle.setAttribute("aria-expanded", "false");
        toggle.setAttribute("aria-label", "Open navigation menu");
        navigation.classList.remove("is-open");
        toggle.focus();
      }
    });
  }

  function initSearch() {
    const search = $("#site-search");
    if (!search) return;
    search.addEventListener("input", () => {
      const query = search.value.trim().toLocaleLowerCase();
      const searchable = $$("[data-searchable]");
      let featureMatches = 0;
      for (const item of searchable) {
        const match = !query || item.dataset.searchable.toLocaleLowerCase().includes(query)
          || item.textContent.toLocaleLowerCase().includes(query);
        item.hidden = !match;
        if (match && item.classList.contains("feature-card")) featureMatches += 1;
      }
      const empty = $("#search-empty");
      if (empty) empty.hidden = featureMatches !== 0 || !query;
      if (query) announce(`${searchable.filter((item) => !item.hidden).length} help or account results.`);
    });
  }

  function initScrollControls() {
    const bar = $("#scroll-progress-bar");
    const backToTop = $("#back-to-top");
    const update = () => {
      const scrollable = document.documentElement.scrollHeight - window.innerHeight;
      if (bar) bar.style.width = `${scrollable > 0 ? (window.scrollY / scrollable) * 100 : 0}%`;
      if (backToTop) backToTop.classList.toggle("is-visible", window.scrollY > 420);
    };
    window.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    update();
    backToTop?.addEventListener("click", () => window.scrollTo({ top: 0, behavior: "smooth" }));
  }

  function initAuth() {
    $$("[data-open-auth]").forEach((button) => {
      button.addEventListener("click", () => {
        if (accessToken) $("#dashboard")?.scrollIntoView({ behavior: "smooth", block: "start" });
        else openAuth(button.dataset.openAuth);
      });
    });
    $$("[data-close-dialog]").forEach((button) => {
      button.addEventListener("click", () => button.closest("dialog").close());
    });
    $("#login-tab")?.addEventListener("click", () => setAuthMode("login"));
    $("#register-tab")?.addEventListener("click", () => setAuthMode("register"));
    $(".auth-tabs")?.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const nextMode = event.key === "ArrowLeft" || event.key === "Home" ? "login" : "register";
      setAuthMode(nextMode);
      $(`#${nextMode}-tab`)?.focus();
    });
    $("#auth-dialog")?.addEventListener("click", (event) => {
      if (event.target === event.currentTarget) event.currentTarget.close();
    });

    const loginForm = $("#login-form");
    const registerForm = $("#register-form");
    loginForm?.addEventListener("submit", (event) => {
      event.preventDefault();
      submitAuthForm(loginForm, "login");
    });
    registerForm?.addEventListener("submit", (event) => {
      event.preventDefault();
      submitAuthForm(registerForm, "register");
    });
    $("#profile-form")?.addEventListener("submit", (event) => {
      event.preventDefault();
      submitProfile(event.currentTarget);
    });
    $("#password-form")?.addEventListener("submit", (event) => {
      event.preventDefault();
      submitPassword(event.currentTarget);
    });
    $("#refresh-bookings")?.addEventListener("click", () => loadBookings(currentBookingPage));
    $("#logout-button")?.addEventListener("click", () => $("#confirm-dialog").showModal());
    $("#cancel-logout")?.addEventListener("click", () => $("#confirm-dialog").close());
    $("#confirm-logout")?.addEventListener("click", signOut);
  }

  function initSession() {
    if (!$("#dashboard")) return;
    accessToken = storageGet(sessionStorage, TOKEN_KEY);
    if (!accessToken) return;
    loadDashboard(null).catch((error) => {
      console.error("Could not restore the signed-in session.", error);
      clearSession();
      announce("Your saved sign-in session could not be restored. Please sign in again.");
    });
  }

  initTheme();
  initStorageNotice();
  captureAttribution();
  initNavigation();
  initSearch();
  initScrollControls();
  initAuth();
  initSession();
})();
