"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const parkingList = $("parkingList");
  if (!parkingList) return;

  const API = "/api";
  let parkingData = [];

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[ch]));
  }

  function toast(message) {
    const el = $("toast");
    if (!el) return;
    el.textContent = message;
    el.classList.add("is-visible");
    window.setTimeout(() => el.classList.remove("is-visible"), 2600);
  }

  function statusInfo(item) {
    if (item.available_slots <= 0) return ["Full", "full"];
    if (item.available_slots <= 5) return ["Limited availability", "limited"];
    return ["Available", "available"];
  }

  function updateStats(items) {
    $("totalLocations").textContent = items.length;
    $("availableSlots").textContent = items.reduce((n, p) => n + p.available_slots, 0);
    $("occupiedSlots").textContent = items.reduce((n, p) => n + p.occupied_slots, 0);
    $("startingPrice").textContent = items.length
      ? `₹${Math.min(...items.map((p) => Number(p.price_per_hour || 0))).toFixed(0)}`
      : "—";
  }

  function renderCards(items) {
    if (!items.length) {
      parkingList.innerHTML =
        '<div class="card empty-box">No parking locations match your search. Try changing your filters.</div>';
      return;
    }
    parkingList.innerHTML = items
      .map((item) => {
        const [label, cls] = statusInfo(item);
        const vehicles = (item.vehicle_types || ["Car"]).join(" & ");
        return (
          `<article class="card parking-card">`
          + `<div>`
          + `<h3 class="parking-name">${escapeHtml(item.name)}</h3>`
          + `<div class="parking-address">${escapeHtml(item.address)}, ${escapeHtml(item.city)}</div>`
          + `<div class="parking-meta">`
          + `<span>${item.available_slots} available / ${item.total_slots} slots</span>`
          + `<span>${escapeHtml(item.opening_time)} – ${escapeHtml(item.closing_time)}</span>`
          + `<span>${escapeHtml(vehicles)}</span>`
          + `</div>`
          + `<span class="status-pill ${cls}">${label}</span>`
          + `</div>`
          + `<div class="parking-price-col">`
          + `<div class="price">₹${Number(item.price_per_hour).toFixed(0)}<small>per hour</small></div>`
          + `<button class="button button-outline button-small" type="button" data-parking-id="${item.parking_id}">View details →</button>`
          + `</div>`
          + `</article>`
        );
      })
      .join("");
  }

  async function loadParking(endpoint = `${API}/parking`) {
    parkingList.innerHTML = '<div class="card empty-box">Loading parking locations…</div>';
    try {
      const response = await fetch(endpoint);
      if (!response.ok) throw new Error("Could not load parking locations.");
      parkingData = await response.json();
      renderCards(parkingData);
      updateStats(parkingData);
    } catch (error) {
      parkingList.innerHTML = `<div class="card empty-box">Unable to load parking locations (${escapeHtml(error.message)}).</div>`;
    }
  }

  async function search() {
    const q = $("searchInput").value.trim();
    const vehicle = $("vehicleSelect").value;
    let endpoint = `${API}/parking/search?q=${encodeURIComponent(q)}`;
    if (vehicle && !q) {
      endpoint = `${API}/parking/filter?vehicle_type=${encodeURIComponent(vehicle)}`;
    } else if (vehicle && q) {
      await loadParking(endpoint);
      const filtered = parkingData.filter((item) =>
        (item.vehicle_types || []).some(
          (type) => type.toLowerCase() === vehicle.toLowerCase(),
        ),
      );
      renderCards(filtered);
      updateStats(filtered);
      return;
    }
    await loadParking(endpoint);
  }

  async function applyFilters() {
    const params = new URLSearchParams();
    if ($("maxPrice").value) params.set("max_price", $("maxPrice").value);
    if ($("availableOnly").checked) params.set("available_only", "true");
    if ($("vehicleSelect").value) params.set("vehicle_type", $("vehicleSelect").value);
    await loadParking(`${API}/parking/filter?${params.toString()}`);
  }

  async function openDetails(id) {
    try {
      const [detailRes, availabilityRes] = await Promise.all([
        fetch(`${API}/parking/${id}`),
        fetch(`${API}/parking/${id}/availability`),
      ]);
      if (!detailRes.ok || !availabilityRes.ok) {
        throw new Error("Unable to load facility details.");
      }
      const p = await detailRes.json();
      const a = await availabilityRes.json();

      $("detailCity").textContent = `${p.city} · ₹${Number(p.price_per_hour).toFixed(0)}/hr`;
      $("detailTitle").textContent = p.name;
      $("detailAddress").textContent = `${p.address}, ${p.city} · Hours: ${p.opening_time} – ${p.closing_time}`;
      $("detailSummary").innerHTML =
        `<div class="detail-stat"><span>Available</span><strong>${a.available_slots}</strong></div>`
        + `<div class="detail-stat"><span>Occupied</span><strong>${a.occupied_slots}</strong></div>`
        + `<div class="detail-stat"><span>Reserved</span><strong>${a.reserved_slots}</strong></div>`;

      const sampleSlots = (p.slots || []).slice(0, 12);
      $("detailSlots").innerHTML = sampleSlots.length
        ? sampleSlots
            .map(
              (slot) =>
                `<span class="slot-chip">${escapeHtml(slot.slot_number)}: ${escapeHtml(slot.status)}</span>`,
            )
            .join("")
        : '<span class="parking-lede">No slots registered.</span>';

      const detailBookLink = $("detailBookLink");
      if (detailBookLink) detailBookLink.href = `/book?parking_id=${encodeURIComponent(p.parking_id)}`;
      const dialog = $("parkingDetailModal");
      if (dialog && !dialog.open) dialog.showModal();
    } catch (error) {
      toast(error.message);
    }
  }

  parkingList.addEventListener("click", (event) => {
    const button = event.target.closest("[data-parking-id]");
    if (button) openDetails(button.dataset.parkingId);
  });

  $("searchBtn")?.addEventListener("click", search);
  $("searchInput")?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") search();
  });

  $("filterBtn")?.addEventListener("click", () => {
    const row = $("filterRow");
    row.hidden = !row.hidden;
    $("filterBtn").setAttribute("aria-expanded", String(!row.hidden));
  });

  $("applyFilters")?.addEventListener("click", applyFilters);
  $("clearFilters")?.addEventListener("click", () => {
    $("searchInput").value = "";
    $("maxPrice").value = "";
    $("availableOnly").checked = false;
    $("vehicleSelect").value = "";
    loadParking();
  });

  $("sortSelect")?.addEventListener("change", () => {
    const sorted = [...parkingData];
    const mode = $("sortSelect").value;
    if (mode === "price") sorted.sort((a, b) => a.price_per_hour - b.price_per_hour);
    if (mode === "availability") sorted.sort((a, b) => b.available_slots - a.available_slots);
    renderCards(sorted);
  });

  $("detailClose")?.addEventListener("click", () => $("parkingDetailModal").close());
  $("detailDone")?.addEventListener("click", () => $("parkingDetailModal").close());

  loadParking();
})();
