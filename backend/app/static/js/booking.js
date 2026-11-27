"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const bookingForm = $("booking-form");
  if (!bookingForm) return;

  const locationSelect = $("booking-location");
  const slotSelect = $("booking-slot");
  const dateInput = $("booking-date");
  const startInput = $("booking-start");
  const endInput = $("booking-end");
  const userIdInput = $("booking-user-id");
  const myUserIdInput = $("my-bookings-user-id");
  const availabilityMessage = $("availability-message");
  const bookingResult = $("booking-result");
  const lookupInput = $("lookup-booking-id");
  const lookupDetail = $("lookup-booking-detail");
  const lookupPayLink = $("lookup-pay-link");
  const myBookingsBody = $("my-bookings-body");
  const toast = $("toast");

  let locationsCache = [];
  let toastTimer;

  function showToast(message, isError = false) {
    if (!toast) return;
    toast.textContent = message;
    toast.classList.toggle("is-error", isError);
    toast.classList.add("is-visible");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove("is-visible"), 3000);
  }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[ch]));
  }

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

  async function requestJson(url, options = {}) {
    const response = await fetch(url, {
      ...options,
      headers: { ...authHeaders(), ...(options.headers || {}) },
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.message || data.error || `Request failed (${response.status})`);
    }
    return data;
  }

  function setDefaultDateAndTimes() {
    const tomorrow = new Date(Date.now() + 24 * 60 * 60 * 1000);
    const yyyy = tomorrow.getFullYear();
    const mm = String(tomorrow.getMonth() + 1).padStart(2, "0");
    const dd = String(tomorrow.getDate()).padStart(2, "0");
    if (dateInput) dateInput.value = `${yyyy}-${mm}-${dd}`;
    if (startInput) startInput.value = "10:00";
    if (endInput) endInput.value = "12:00";
  }

  function updateEstimate() {
    const loc = locationsCache.find(
      (item) => String(item.parking_id) === String(locationSelect.value),
    );
    const amountEl = $("booking-estimate-amount");
    const noteEl = $("booking-estimate-note");
    if (!loc || !startInput.value || !endInput.value) {
      amountEl.textContent = "--";
      noteEl.textContent = "Select location and times to preview";
      return;
    }
    const [sh, sm] = startInput.value.split(":").map(Number);
    const [eh, em] = endInput.value.split(":").map(Number);
    const minutes = eh * 60 + em - (sh * 60 + sm);
    if (minutes <= 0) {
      amountEl.textContent = "--";
      noteEl.textContent = "End time must be after start time";
      return;
    }
    const billedHours = Math.ceil(minutes / 60);
    const estimate = billedHours * Number(loc.price_per_hour || 0);
    amountEl.textContent = `₹${estimate.toFixed(2)}`;
    noteEl.textContent = `${billedHours} hour${billedHours === 1 ? "" : "s"} · ₹${loc.price_per_hour}/hr`;
  }

  async function loadSlotsForLocation(locationId) {
    if (!locationId) {
      slotSelect.replaceChildren(new Option("Select a location first", ""));
      return;
    }
    slotSelect.replaceChildren(new Option("Loading slots…", ""));
    try {
      const slots = await requestJson(`/api/parking/${encodeURIComponent(locationId)}/slots`);
      slotSelect.replaceChildren();
      const selectable = slots.filter((slot) => slot.status !== "Maintenance");
      const preferred = selectable.filter((slot) => slot.status === "Available");
      const ordered = [...preferred, ...selectable.filter((slot) => slot.status !== "Available")];
      if (!ordered.length) {
        slotSelect.add(new Option("No slots available", ""));
        return;
      }
      ordered.forEach((slot) => {
        slotSelect.add(
          new Option(`${slot.slot_number} (${slot.slot_type} · ${slot.status})`, slot.slot_id),
        );
      });
    } catch (error) {
      slotSelect.replaceChildren(new Option("Could not load slots", ""));
      showToast(error.message, true);
    }
  }

  async function loadLocations() {
    try {
      locationsCache = await requestJson("/api/parking");
      locationSelect.replaceChildren();
      if (!locationsCache.length) {
        locationSelect.add(new Option("No active parking locations", ""));
        return;
      }
      locationsCache.forEach((loc) => {
        locationSelect.add(
          new Option(
            `${loc.name} (${loc.available_slots} free · ₹${loc.price_per_hour}/hr)`,
            loc.parking_id,
          ),
        );
      });

      const params = new URLSearchParams(window.location.search);
      const preselected = params.get("parking_id");
      if (
        preselected
        && locationsCache.some((loc) => String(loc.parking_id) === preselected)
      ) {
        locationSelect.value = preselected;
      }
      updateEstimate();
      await loadSlotsForLocation(locationSelect.value);
    } catch (error) {
      locationSelect.replaceChildren(new Option("Locations unavailable", ""));
      showToast(error.message, true);
    }
  }

  async function prefillSignedInUser() {
    let token = null;
    try {
      token = sessionStorage.getItem("parkease.access-token");
    } catch {
      return;
    }
    if (!token) return;
    try {
      const data = await requestJson("/api/auth/me");
      if (data.user?.id) {
        userIdInput.value = String(data.user.id);
        myUserIdInput.value = String(data.user.id);
      }
    } catch {
      // Ignore if token is invalid or expired
    }
  }

  function bookingPayload() {
    return {
      user_id: Number(userIdInput.value),
      parking_location_id: Number(locationSelect.value),
      slot_id: Number(slotSelect.value),
      booking_date: dateInput.value,
      start_time: startInput.value,
      end_time: endInput.value,
    };
  }

  function renderCreatedBooking(booking) {
    bookingResult.hidden = false;
    bookingResult.innerHTML =
      `<div class="booking-result-head">`
      + `<strong>Booking confirmed · ${escapeHtml(booking.booking_id)}</strong>`
      + `<strong>₹${Number(booking.total_amount || 0).toFixed(2)}</strong>`
      + `</div>`
      + `<div class="booking-result-grid">`
      + `<div class="booking-result-item"><span>Location</span><span>${escapeHtml(booking.parking_location)}</span></div>`
      + `<div class="booking-result-item"><span>Slot</span><span>${escapeHtml(booking.slot_code || `#${booking.slot_id}`)}</span></div>`
      + `<div class="booking-result-item"><span>Date &amp; time</span><span>${escapeHtml(booking.booking_date)} · ${escapeHtml(booking.start_time)}–${escapeHtml(booking.end_time)}</span></div>`
      + `<div class="booking-result-item"><span>Status</span><span>${escapeHtml(booking.status)}</span></div>`
      + `</div>`
      + `<div class="booking-result-cta">`
      + `<a class="button button-primary button-small" href="/payments?booking_id=${encodeURIComponent(booking.id)}&user_id=${encodeURIComponent(booking.user_id)}">Pay for this booking →</a>`
      + `</div>`;
    lookupInput.value = booking.booking_id;
    renderLookupDetail(booking);
  }

  function renderLookupDetail(booking) {
    lookupDetail.classList.add("is-loaded");
    lookupDetail.innerHTML =
      `<strong>${escapeHtml(booking.booking_id)} · ${escapeHtml(booking.status)}</strong>`
      + `<span>${escapeHtml(booking.parking_location)} · Slot ${escapeHtml(booking.slot_code || `#${booking.slot_id}`)}</span>`
      + `<span>${escapeHtml(booking.booking_date)} · ${escapeHtml(booking.start_time)}–${escapeHtml(booking.end_time)} · ₹${Number(booking.total_amount || 0).toFixed(2)}</span>`;
    if (lookupPayLink) {
      lookupPayLink.hidden = booking.status.toLowerCase() === "cancelled";
      lookupPayLink.href = `/payments?booking_id=${encodeURIComponent(booking.id)}&user_id=${encodeURIComponent(booking.user_id)}`;
    }
  }

  async function loadMyBookings() {
    const userId = myUserIdInput.value || userIdInput.value || "1";
    myBookingsBody.innerHTML = '<tr><td colspan="7" class="table-message">Loading bookings…</td></tr>';
    try {
      const data = await requestJson(`/api/bookings/my?user_id=${encodeURIComponent(userId)}`);
      if (!data.bookings.length) {
        myBookingsBody.innerHTML =
          '<tr><td colspan="7" class="table-message">No bookings found for this user.</td></tr>';
        return;
      }
      myBookingsBody.innerHTML = data.bookings
        .map((booking) => {
          const cancelled = booking.status.toLowerCase() === "cancelled";
          const completed = booking.status.toLowerCase() === "completed";
          return (
            `<tr>`
            + `<td class="booking-code">${escapeHtml(booking.booking_id)}</td>`
            + `<td>${escapeHtml(booking.parking_location)}</td>`
            + `<td>${escapeHtml(booking.slot_code || `#${booking.slot_id || "-"}`)}</td>`
            + `<td>${escapeHtml(booking.booking_date)} · ${escapeHtml(booking.start_time)}–${escapeHtml(booking.end_time)}</td>`
            + `<td>₹${Number(booking.total_amount || 0).toFixed(2)}</td>`
            + `<td><span class="status-pill ${cancelled ? "cancelled" : ""}">${escapeHtml(booking.status)}</span></td>`
            + `<td><div class="row-actions">`
            + `<a class="text-button" href="/payments?booking_id=${encodeURIComponent(booking.id)}&user_id=${encodeURIComponent(booking.user_id)}">Pay</a>`
            + (!cancelled && !completed
                ? `<button class="text-button text-danger" type="button" data-cancel-id="${escapeHtml(booking.booking_id)}">Cancel</button>`
                : "")
            + `</div></td></tr>`
          );
        })
        .join("");
    } catch (error) {
      myBookingsBody.innerHTML = `<tr><td colspan="7" class="table-message">${escapeHtml(error.message)}</td></tr>`;
    }
  }

  locationSelect?.addEventListener("change", () => {
    updateEstimate();
    loadSlotsForLocation(locationSelect.value);
  });
  startInput?.addEventListener("change", updateEstimate);
  endInput?.addEventListener("change", updateEstimate);

  $("check-availability-btn")?.addEventListener("click", async () => {
    availabilityMessage.textContent = "";
    delete availabilityMessage.dataset.kind;
    try {
      const data = await requestJson("/api/bookings/check-availability", {
        method: "POST",
        body: JSON.stringify(bookingPayload()),
      });
      availabilityMessage.textContent = data.message;
      availabilityMessage.dataset.kind = data.available ? "success" : "error";
    } catch (error) {
      availabilityMessage.textContent = error.message;
      availabilityMessage.dataset.kind = "error";
    }
  });

  bookingForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!bookingForm.reportValidity()) return;
    const btn = $("create-booking-btn");
    btn.disabled = true;
    try {
      const data = await requestJson("/api/bookings", {
        method: "POST",
        body: JSON.stringify(bookingPayload()),
      });
      renderCreatedBooking(data.booking);
      showToast("Booking confirmed.");
      myUserIdInput.value = String(data.booking.user_id);
      await Promise.all([loadMyBookings(), loadSlotsForLocation(locationSelect.value)]);
    } catch (error) {
      availabilityMessage.textContent = error.message;
      availabilityMessage.dataset.kind = "error";
      showToast(error.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  async function inspectBooking(ref) {
    const id = (ref || lookupInput.value).trim();
    if (!id) {
      showToast("Enter a booking ID first.", true);
      return;
    }
    try {
      const data = await requestJson(`/api/bookings/${encodeURIComponent(id)}`);
      renderLookupDetail(data.booking);
      showToast("Booking loaded.");
    } catch (error) {
      showToast(error.message, true);
    }
  }

  async function cancelBookingById(ref) {
    const id = (ref || lookupInput.value).trim();
    if (!id) {
      showToast("Enter a booking ID first.", true);
      return;
    }
    try {
      const data = await requestJson(`/api/bookings/${encodeURIComponent(id)}/cancel`, {
        method: "PUT",
      });
      renderLookupDetail(data.booking);
      showToast("Booking cancelled.");
      await Promise.all([loadMyBookings(), loadSlotsForLocation(locationSelect.value)]);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  $("booking-lookup-form")?.addEventListener("submit", (event) => {
    event.preventDefault();
    inspectBooking();
  });
  $("lookup-status-btn")?.addEventListener("click", () => inspectBooking());
  $("lookup-cancel-btn")?.addEventListener("click", () => cancelBookingById());

  $("my-bookings-form")?.addEventListener("submit", (event) => {
    event.preventDefault();
    loadMyBookings();
  });

  myBookingsBody?.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-cancel-id]");
    if (btn) cancelBookingById(btn.dataset.cancelId);
  });

  setDefaultDateAndTimes();
  prefillSignedInUser().then(loadMyBookings);
  loadLocations();
})();
