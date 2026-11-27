"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  if (!$("#appShell") || !$("#loginScreen")) return;

  const cache = {
    locations: [],
    slots: [],
    bookings: [],
    users: [],
    payments: [],
    reports: [],
  };
  let modalSubmitHandler = null;

  const money = (value) =>
    `₹${Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;

  const dateFmt = (value) => {
    if (!value) return "—";
    const parsed = new Date(String(value).replace(" ", "T"));
    return Number.isNaN(parsed.getTime())
      ? String(value)
      : parsed.toLocaleString("en-IN", {
          day: "2-digit",
          month: "short",
          year: "numeric",
          hour: "2-digit",
          minute: "2-digit",
        });
  };

  const esc = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[ch]));

  function authHeaders() {
    const headers = { "Content-Type": "application/json" };
    try {
      const token = sessionStorage.getItem("parkease.access-token");
      if (token) headers.Authorization = `Bearer ${token}`;
    } catch {
      // Ignore storage errors
    }
    return headers;
  }

  async function api(url, opts = {}) {
    const response = await fetch(`/api/admin${url}`, {
      credentials: "same-origin",
      ...opts,
      headers: { ...authHeaders(), ...(opts.headers || {}) },
    });
    let data = {};
    try {
      data = await response.json();
    } catch {
      data = {};
    }
    if (response.status === 401) {
      showLogin();
      throw new Error("Please sign in with an administrator account.");
    }
    if (!response.ok) {
      throw new Error(data.error || data.message || "Request failed.");
    }
    return data;
  }

  function toast(message) {
    const el = $("#toast");
    if (!el) return;
    el.textContent = message;
    el.classList.add("show");
    window.setTimeout(() => el.classList.remove("show"), 2600);
  }

  function showLogin() {
    $("#appShell").classList.add("hidden");
    $("#loginScreen").classList.remove("hidden");
  }

  function showApp(name) {
    $("#loginScreen").classList.add("hidden");
    $("#appShell").classList.remove("hidden");
    const identity = $("#adminIdentity");
    if (identity && name) identity.textContent = name;
    const dateEl = $("#currentDate");
    if (dateEl) {
      dateEl.textContent = new Date()
        .toLocaleDateString("en-IN", {
          weekday: "long",
          day: "2-digit",
          month: "long",
          year: "numeric",
        })
        .toUpperCase();
    }
    loadDashboard();
  }

  async function boot() {
    try {
      const me = await api("/me");
      if (me.authenticated) showApp(me.name);
      else showLogin();
    } catch {
      showLogin();
    }
  }

  function statusBadge(value) {
    const normalized = String(value || "").toLowerCase();
    return `<span class="status status-${esc(normalized)}">${esc(value)}</span>`;
  }

  function emptyRow(columns, message) {
    return `<tr><td colspan="${columns}" class="table-message">${esc(message)}</td></tr>`;
  }

  function navigate(page) {
    $$(".admin-page").forEach((el) =>
      el.classList.toggle("active", el.id === `page-${page}`),
    );
    $$(".admin-tab[data-page]").forEach((btn) =>
      btn.classList.toggle("active", btn.dataset.page === page),
    );
    const titles = {
      overview: "OVERVIEW",
      locations: "PARKING LOCATIONS",
      slots: "SLOT MANAGEMENT",
      bookings: "RESERVATIONS",
      users: "CUSTOMERS",
      payments: "PAYMENTS",
      reports: "REPORTS",
      settings: "SETTINGS",
    };
    const crumb = $("#crumb");
    if (crumb) crumb.textContent = titles[page] || page.toUpperCase();
    if (page === "overview") loadDashboard();
    else if (page === "locations") loadLocations();
    else if (page === "slots") loadSlots();
    else if (page === "bookings") loadBookings();
    else if (page === "users") loadUsers();
    else if (page === "payments") loadPayments();
    else if (page === "reports") loadReports();
    else if (page === "settings") loadSettings();
  }

  async function loadDashboard() {
    try {
      const data = await api("/dashboard");
      $("#statLocations").textContent = data.locations;
      $("#statAvailable").textContent = Number(data.available || 0).toLocaleString("en-IN");
      $("#statBookings").textContent = data.active_bookings;
      $("#statRevenue").textContent = money(data.revenue);

      const pct = Number(data.occupancy || 0);
      $("#occupancyPct").textContent = `${pct}%`;
      $("#occupancyCenter").textContent = `${pct}%`;
      $("#occupiedCount").textContent = data.occupied;
      $("#availableCount").textContent = data.available;
      $("#totalSlots").textContent = Number(data.slots || 0).toLocaleString("en-IN");

      const donut = $("#occupancyDonut");
      if (donut) {
        const angle = Math.max(0, Math.min(360, (pct / 100) * 360));
        donut.style.background = `conic-gradient(var(--blue) ${angle}deg, var(--surface-soft) ${angle}deg)`;
      }

      $("#locationBars").innerHTML = data.locations_summary.length
        ? data.locations_summary
            .map((loc) => {
              const width = loc.total_slots
                ? Math.min(100, (loc.occupied / loc.total_slots) * 100)
                : 0;
              return (
                `<div class="bar-row">`
                + `<div class="bar-meta"><strong>${esc(loc.name)}</strong>`
                + `<span>${loc.occupied} / ${loc.total_slots} occupied</span></div>`
                + `<div class="bar-track"><div class="bar-fill" style="width:${width}%"></div></div>`
                + `</div>`
              );
            })
            .join("")
        : `<p class="admin-lede">No facilities added yet.</p>`;

      $("#recentTable").innerHTML = data.recent.length
        ? data.recent
            .map(
              (booking) =>
                `<tr>`
                + `<td class="id-text">${esc(booking.booking_code)}</td>`
                + `<td><strong>${esc(booking.user_name)}</strong></td>`
                + `<td>${esc(booking.location_name)} · ${esc(booking.slot_code)}</td>`
                + `<td>${dateFmt(booking.start_time)}</td>`
                + `<td>${money(booking.amount)}</td>`
                + `<td>${statusBadge(booking.status)}</td>`
                + `</tr>`,
            )
            .join("")
        : emptyRow(6, "No reservations yet");
    } catch (error) {
      toast(error.message);
    }
  }

  function renderLocations() {
    const query = ($("#locationSearch").value || "").toLowerCase();
    const filter = $("#locationFilter").value;
    const rows = cache.locations.filter(
      (loc) =>
        `${loc.name} ${loc.address} ${loc.city}`.toLowerCase().includes(query)
        && (filter === "all" || loc.status === filter),
    );
    $("#locationsGrid").innerHTML = rows.length
      ? rows
          .map(
            (loc) =>
              `<article class="card location-card">`
              + `<div class="location-card-head"><div class="location-symbol">P</div>${statusBadge(loc.status)}</div>`
              + `<h3>${esc(loc.name)}</h3>`
              + `<div class="location-address">${esc(loc.address)}, ${esc(loc.city)}</div>`
              + `<div class="location-card-stats">`
              + `<div><strong>${loc.slot_count}</strong><span>Total slots</span></div>`
              + `<div><strong>${loc.available_slots}</strong><span>Available</span></div>`
              + `<div><strong>${money(loc.hourly_rate)}</strong><span>Per hour</span></div>`
              + `</div>`
              + `<div class="card-actions"><span class="admin-lede">Facility #${loc.id}</span>`
              + `<button class="text-button" type="button" data-edit-location="${loc.id}">Edit details →</button></div>`
              + `</article>`,
          )
          .join("")
      : `<div class="card admin-lede">No matching locations found.</div>`;
  }

  async function loadLocations() {
    try {
      cache.locations = await api("/locations");
      renderLocations();
    } catch (error) {
      toast(error.message);
    }
  }

  function renderSlots() {
    const query = ($("#slotSearch").value || "").toLowerCase();
    const loc = $("#slotLocation").value;
    const status = $("#slotStatus").value;
    const rows = cache.slots.filter(
      (slot) =>
        `${slot.slot_code} ${slot.location_name}`.toLowerCase().includes(query)
        && (loc === "all" || String(slot.location_id) === loc)
        && (status === "all" || slot.status === status),
    );

    $("#slotSummary").innerHTML = ["Available", "Occupied", "Reserved", "Maintenance"]
      .map(
        (item) =>
          `<div class="summary-chip">${item}<strong>${
            cache.slots.filter((slot) => slot.status === item).length
          }</strong></div>`,
      )
      .join("");

    $("#slotsTable").innerHTML = rows.length
      ? rows
          .slice(0, 250)
          .map(
            (slot) =>
              `<tr>`
              + `<td class="id-text">${esc(slot.slot_code)}</td>`
              + `<td>${esc(slot.location_name)}</td>`
              + `<td>${esc(slot.vehicle_type)}</td>`
              + `<td>${statusBadge(slot.status)}</td>`
              + `<td><select class="action-select" data-slot-id="${slot.id}" aria-label="Status for ${esc(slot.slot_code)}">`
              + ["Available", "Occupied", "Reserved", "Maintenance"]
                  .map((opt) => `<option ${opt === slot.status ? "selected" : ""}>${opt}</option>`)
                  .join("")
              + `</select></td></tr>`,
          )
          .join("")
      : emptyRow(5, "No slots match your filters");
  }

  async function loadSlots() {
    try {
      if (!cache.locations.length) cache.locations = await api("/locations");
      cache.slots = await api("/slots");
      const locSelect = $("#slotLocation");
      const prev = locSelect.value;
      locSelect.innerHTML =
        `<option value="all">All locations</option>`
        + cache.locations
            .map((loc) => `<option value="${loc.id}">${esc(loc.name)}</option>`)
            .join("");
      if (Array.from(locSelect.options).some((opt) => opt.value === prev)) {
        locSelect.value = prev;
      }
      renderSlots();
    } catch (error) {
      toast(error.message);
    }
  }

  function renderBookings() {
    const query = ($("#bookingSearch").value || "").toLowerCase();
    const status = $("#bookingStatus").value;
    const rows = cache.bookings.filter(
      (booking) =>
        `${booking.booking_code} ${booking.user_name} ${booking.location_name}`
          .toLowerCase()
          .includes(query)
        && (status === "all" || booking.status === status),
    );
    $("#bookingsTable").innerHTML = rows.length
      ? rows
          .map(
            (booking) =>
              `<tr>`
              + `<td><span class="id-text">${esc(booking.booking_code)}</span><br><small class="admin-lede">#${booking.id}</small></td>`
              + `<td><strong>${esc(booking.user_name)}</strong><br><small class="admin-lede">${esc(booking.email)}</small></td>`
              + `<td>${esc(booking.location_name)}<br><small class="admin-lede">${esc(booking.slot_code)}</small></td>`
              + `<td>${dateFmt(booking.start_time)}<br><small class="admin-lede">to ${dateFmt(booking.end_time)}</small></td>`
              + `<td>${money(booking.amount)}</td>`
              + `<td>${statusBadge(booking.status)}</td>`
              + `<td><select class="action-select" data-booking-id="${booking.id}" aria-label="Update booking ${esc(booking.booking_code)}">`
              + `<option value="">Update</option>`
              + ["Confirmed", "Active", "Completed", "Cancelled"]
                  .filter((opt) => opt !== booking.status)
                  .map((opt) => `<option>${opt}</option>`)
                  .join("")
              + `</select></td></tr>`,
          )
          .join("")
      : emptyRow(7, "No reservations found");
  }

  async function loadBookings() {
    try {
      cache.bookings = await api("/bookings");
      renderBookings();
    } catch (error) {
      toast(error.message);
    }
  }

  function renderUsers() {
    const query = ($("#userSearch").value || "").toLowerCase();
    const status = $("#userStatus").value;
    const rows = cache.users.filter(
      (user) =>
        `${user.name} ${user.email} ${user.phone || ""}`
          .toLowerCase()
          .includes(query)
        && (status === "all" || user.status === status),
    );
    $("#usersTable").innerHTML = rows.length
      ? rows
          .map((user) => {
            const nextStatus = user.status === "Active" ? "Blocked" : "Active";
            const actionLabel = user.status === "Active" ? "Block user" : "Unblock user";
            return (
              `<tr>`
              + `<td><strong>${esc(user.name)}</strong><br><small class="admin-lede">${esc(user.email)}</small></td>`
              + `<td>${esc(user.phone || "—")}</td>`
              + `<td>${dateFmt(user.joined_at)}</td>`
              + `<td>${statusBadge(user.status)}</td>`
              + `<td>${
                  user.role === "admin"
                    ? '<span class="admin-lede">Administrator</span>'
                    : `<button class="text-button" type="button" data-toggle-user="${user.id}" data-next-status="${nextStatus}">${actionLabel}</button>`
                }</td></tr>`
            );
          })
          .join("")
      : emptyRow(5, "No users found");
  }

  async function loadUsers() {
    try {
      cache.users = await api("/customers");
      renderUsers();
    } catch (error) {
      toast(error.message);
    }
  }

  function renderPayments() {
    const query = ($("#paymentSearch").value || "").toLowerCase();
    const status = $("#paymentStatus").value;
    const rows = cache.payments.filter(
      (payment) =>
        `${payment.transaction_code} ${payment.booking_code} ${payment.user_name}`
          .toLowerCase()
          .includes(query)
        && (status === "all" || payment.status === status),
    );
    $("#paymentsTable").innerHTML = rows.length
      ? rows
          .map(
            (payment) =>
              `<tr>`
              + `<td class="id-text">${esc(payment.transaction_code)}</td>`
              + `<td>${esc(payment.booking_code)}</td>`
              + `<td><strong>${esc(payment.user_name)}</strong></td>`
              + `<td>${dateFmt(payment.paid_at)}</td>`
              + `<td>${esc(payment.method)}</td>`
              + `<td><strong>${money(payment.amount)}</strong></td>`
              + `<td>${statusBadge(payment.status)}</td>`
              + `</tr>`,
          )
          .join("")
      : emptyRow(7, "No transactions found");
  }

  async function loadPayments() {
    try {
      cache.payments = await api("/payments");
      const paidTotal = cache.payments
        .filter((item) => item.status === "Paid")
        .reduce((sum, item) => sum + Number(item.amount || 0), 0);
      $("#paymentRevenue").textContent = money(paidTotal);
      $("#paymentCount").textContent = cache.payments.length;
      renderPayments();
    } catch (error) {
      toast(error.message);
    }
  }

  async function loadReports() {
    try {
      cache.reports = await api("/reports");
      $("#reportsTable").innerHTML = cache.reports.length
        ? cache.reports
            .map(
              (row) =>
                `<tr>`
                + `<td><strong>${esc(row.location)}</strong></td>`
                + `<td>${esc(row.city)}</td>`
                + `<td>${row.total_slots}</td>`
                + `<td>${row.occupied}</td>`
                + `<td>${row.available}</td>`
                + `<td>${money(row.revenue)}</td>`
                + `</tr>`,
            )
            .join("")
        : emptyRow(6, "No report data");
    } catch (error) {
      toast(error.message);
    }
  }

  async function loadSettings() {
    try {
      const data = await api("/settings");
      Object.entries(data).forEach(([key, value]) => {
        const input = $(`#settingsForm [name="${key}"]`);
        if (input) input.value = value;
      });
    } catch (error) {
      toast(error.message);
    }
  }

  function openModal(title, fields, submit) {
    const dialog = $("#adminModal");
    $("#modalTitle").textContent = title;
    $("#modalFields").innerHTML = fields
      .map(
        (field) =>
          `<div class="form-field"><label>${esc(field.label)}</label>${
            field.type === "select"
              ? `<select name="${esc(field.name)}" ${field.required ? "required" : ""}>`
                + field.options
                    .map(
                      (opt) =>
                        `<option value="${esc(opt.value)}" ${
                          opt.value === field.value ? "selected" : ""
                        }>${esc(opt.label)}</option>`,
                    )
                    .join("")
                + `</select>`
              : `<input name="${esc(field.name)}" type="${esc(
                  field.type || "text",
                )}" value="${esc(field.value ?? "")}" placeholder="${esc(
                  field.placeholder || "",
                )}" ${field.required ? "required" : ""} ${
                  field.min !== undefined ? `min="${field.min}"` : ""
                }>`
          }</div>`,
      )
      .join("");
    $("#modalError").textContent = "";
    modalSubmitHandler = submit;
    if (!dialog.open) dialog.showModal();
  }

  $("#loginForm")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    try {
      const data = await api("/login", {
        method: "POST",
        body: JSON.stringify(values),
      });
      $("#loginError").textContent = "";
      showApp(data.name);
    } catch (error) {
      $("#loginError").textContent = error.message;
    }
  });

  $("#logoutBtn")?.addEventListener("click", async () => {
    try {
      await api("/logout", { method: "POST" });
    } catch {
      // Ignore logout errors
    }
    showLogin();
  });

  $$(".admin-tab[data-page]").forEach((btn) => {
    btn.addEventListener("click", () => navigate(btn.dataset.page));
  });
  $$("[data-goto]").forEach((btn) => {
    btn.addEventListener("click", () => navigate(btn.dataset.goto));
  });

  $("#refreshBtn")?.addEventListener("click", loadDashboard);
  $("#locationSearch")?.addEventListener("input", renderLocations);
  $("#locationFilter")?.addEventListener("change", renderLocations);
  $("#slotSearch")?.addEventListener("input", renderSlots);
  $("#slotLocation")?.addEventListener("change", renderSlots);
  $("#slotStatus")?.addEventListener("change", renderSlots);
  $("#bookingSearch")?.addEventListener("input", renderBookings);
  $("#bookingStatus")?.addEventListener("change", renderBookings);
  $("#userSearch")?.addEventListener("input", renderUsers);
  $("#userStatus")?.addEventListener("change", renderUsers);
  $("#paymentSearch")?.addEventListener("input", renderPayments);
  $("#paymentStatus")?.addEventListener("change", renderPayments);

  $("#locationsGrid")?.addEventListener("click", (event) => {
    const button = event.target.closest("[data-edit-location]");
    if (!button) return;
    const loc = cache.locations.find(
      (item) => item.id === Number(button.dataset.editLocation),
    );
    if (!loc) return;
    openModal(
      "Edit parking location",
      [
        { name: "name", label: "Location name", value: loc.name, required: true },
        { name: "address", label: "Street address", value: loc.address, required: true },
        { name: "city", label: "City", value: loc.city, required: true },
        {
          name: "hourly_rate",
          label: "Hourly rate (₹)",
          type: "number",
          min: 0,
          value: loc.hourly_rate,
          required: true,
        },
        {
          name: "status",
          label: "Status",
          type: "select",
          value: loc.status,
          options: [
            { value: "Active", label: "Active" },
            { value: "Inactive", label: "Inactive" },
          ],
        },
      ],
      (values) =>
        api(`/locations/${loc.id}`, {
          method: "PUT",
          body: JSON.stringify(values),
        }),
    );
  });

  $("#slotsTable")?.addEventListener("change", async (event) => {
    const select = event.target.closest("[data-slot-id]");
    if (!select) return;
    try {
      await api(`/slots/${select.dataset.slotId}`, {
        method: "PATCH",
        body: JSON.stringify({ status: select.value }),
      });
      toast("Slot status updated");
      loadSlots();
    } catch (error) {
      toast(error.message);
    }
  });

  $("#bookingsTable")?.addEventListener("change", async (event) => {
    const select = event.target.closest("[data-booking-id]");
    if (!select || !select.value) return;
    try {
      await api(`/bookings/${select.dataset.bookingId}`, {
        method: "PATCH",
        body: JSON.stringify({ status: select.value }),
      });
      toast("Reservation updated");
      loadBookings();
    } catch (error) {
      toast(error.message);
    }
  });

  $("#usersTable")?.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-toggle-user]");
    if (!button) return;
    try {
      await api(`/customers/${button.dataset.toggleUser}`, {
        method: "PATCH",
        body: JSON.stringify({ status: button.dataset.nextStatus }),
      });
      toast("Customer access updated");
      loadUsers();
    } catch (error) {
      toast(error.message);
    }
  });

  $("#addLocationBtn")?.addEventListener("click", () => {
    openModal(
      "Add parking location",
      [
        { name: "name", label: "Location name", required: true },
        { name: "address", label: "Street address", required: true },
        { name: "city", label: "City", value: "Pune", required: true },
        {
          name: "total_slots",
          label: "Number of parking slots",
          type: "number",
          min: 1,
          required: true,
        },
        {
          name: "hourly_rate",
          label: "Hourly rate (₹)",
          type: "number",
          min: 0,
          required: true,
        },
        {
          name: "status",
          label: "Status",
          type: "select",
          value: "Active",
          options: [
            { value: "Active", label: "Active" },
            { value: "Inactive", label: "Inactive" },
          ],
        },
      ],
      (values) =>
        api("/locations", {
          method: "POST",
          body: JSON.stringify(values),
        }),
    );
  });

  $("#addUserBtn")?.addEventListener("click", () => {
    openModal(
      "Add customer",
      [
        { name: "name", label: "Full name", required: true },
        { name: "email", label: "Email address", type: "email", required: true },
        { name: "phone", label: "Phone number" },
      ],
      (values) =>
        api("/customers", {
          method: "POST",
          body: JSON.stringify(values),
        }),
    );
  });

  $("#modalForm")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!modalSubmitHandler) return;
    try {
      await modalSubmitHandler(Object.fromEntries(new FormData(event.currentTarget)));
      $("#adminModal").close();
      toast("Changes saved successfully");
      const active = $(".admin-page.active")?.id?.replace("page-", "");
      const loaders = {
        locations: loadLocations,
        users: loadUsers,
        overview: loadDashboard,
      };
      (loaders[active] || loadLocations)();
    } catch (error) {
      $("#modalError").textContent = error.message;
    }
  });

  $("#modalClose")?.addEventListener("click", () => $("#adminModal").close());
  $("#modalCancel")?.addEventListener("click", () => $("#adminModal").close());

  $("#exportReport")?.addEventListener("click", () => {
    const rows = [
      ["Location", "City", "Total slots", "Occupied", "Available", "Revenue"],
      ...cache.reports.map((row) => [
        row.location,
        row.city,
        row.total_slots,
        row.occupied,
        row.available,
        row.revenue,
      ]),
    ];
    const csv = rows
      .map((row) =>
        row.map((val) => `"${String(val ?? "").replace(/"/g, '""')}"`).join(","),
      )
      .join("\n");
    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "parkease-facility-report.csv";
    link.click();
    URL.revokeObjectURL(url);
  });

  $("#settingsForm")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await api("/settings", {
        method: "PUT",
        body: JSON.stringify(Object.fromEntries(new FormData(event.currentTarget))),
      });
      toast("Settings saved successfully");
    } catch (error) {
      toast(error.message);
    }
  });

  boot();
})();
