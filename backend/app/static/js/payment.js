"use strict";

(() => {
  const currency = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  });

  const paymentForm = document.querySelector("#payment-form");
  if (!paymentForm) return;

  const vehicleSelect = document.querySelector("#vehicle-type");
  const paymentResult = document.querySelector("#payment-result");
  const transactionInput = document.querySelector("#transaction-id");
  const transactionDetail = document.querySelector("#transaction-detail");
  const ratesBody = document.querySelector("#rates-body");
  const historyBody = document.querySelector("#history-body");
  const toast = document.querySelector("#toast");
  let toastTimer;

  function showToast(message, isError = false) {
    if (!toast) return;
    toast.textContent = message;
    toast.classList.toggle("is-error", isError);
    toast.classList.add("is-visible");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove("is-visible"), 3200);
  }

  async function requestJson(path, options = {}) {
    const response = await fetch(path, {
      ...options,
      headers: {
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...options.headers,
      },
    });
    let data;
    try {
      data = await response.json();
    } catch {
      data = {};
    }
    return { response, data };
  }

  function setApiStatus(online) {
    const indicator = document.querySelector("#api-indicator");
    const label = document.querySelector(".api-indicator-label");
    if (!indicator) return;
    indicator.classList.toggle("is-online", online);
    indicator.classList.toggle("is-offline", !online);
    if (label) label.textContent = online ? "Connected" : "API unavailable";
  }

  function localDateTimeValue(date) {
    const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
    return local.toISOString().slice(0, 16);
  }

  function setInitialDates() {
    const entry = new Date();
    entry.setHours(entry.getHours() - 3, 0, 0, 0);
    const exit = new Date();
    exit.setMinutes(0, 0, 0);
    const entryInput = document.querySelector("#entry-time");
    const exitInput = document.querySelector("#exit-time");
    if (entryInput) entryInput.value = localDateTimeValue(entry);
    if (exitInput) exitInput.value = localDateTimeValue(exit);
  }

  function textCell(value, className = "") {
    const cell = document.createElement("td");
    cell.textContent = value;
    if (className) cell.className = className;
    return cell;
  }

  function dateLabel(value) {
    if (!value) return "—";
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime())
      ? value
      : parsed.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
  }

  function setTableMessage(body, columns, message) {
    if (!body) return;
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = columns;
    cell.className = "table-message";
    cell.textContent = message;
    row.append(cell);
    body.replaceChildren(row);
  }

  async function prefillFromUrlOrSession() {
    const params = new URLSearchParams(window.location.search);
    const bookingParam = params.get("booking_id");
    const userParam = params.get("user_id");
    const bookingInput = document.querySelector("#payment-booking-id");
    const userIdInput = document.querySelector("#payment-user-id");
    const historyUserInput = document.querySelector("#history-user-id");
    if (bookingParam && bookingInput && !bookingInput.value) {
      bookingInput.value = bookingParam;
    }
    if (userParam) {
      if (userIdInput && !userIdInput.value) userIdInput.value = userParam;
      if (historyUserInput && !historyUserInput.value) historyUserInput.value = userParam;
    }
    await prefillSignedInUser();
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
      const { response, data } = await requestJson("/api/auth/me", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok || !data.user?.id) return;
      const userIdInput = document.querySelector("#payment-user-id");
      const historyUserInput = document.querySelector("#history-user-id");
      if (userIdInput && !userIdInput.value) userIdInput.value = String(data.user.id);
      if (historyUserInput && !historyUserInput.value) {
        historyUserInput.value = String(data.user.id);
      }
    } catch {
      // Ignore optional prefill failures
    }
  }

  async function loadRates() {
    try {
      const { response, data } = await requestJson("/api/payment/rates");
      if (!response.ok) throw new Error(data.error || "Could not load rates.");
      setApiStatus(true);
      ratesBody.replaceChildren();
      vehicleSelect.replaceChildren(new Option("Choose a vehicle", ""));
      data.forEach((rate) => {
        const label =
          rate.vehicle_type[0].toUpperCase() + rate.vehicle_type.slice(1);
        vehicleSelect.add(new Option(label, rate.vehicle_type));
        const row = document.createElement("tr");
        const vehicle = textCell(rate.vehicle_type, "vehicle-cell");
        row.append(
          vehicle,
          textCell(currency.format(rate.rate_per_hour)),
          textCell(rate.max_daily_rate ? currency.format(rate.max_daily_rate) : "No cap"),
        );
        ratesBody.append(row);
      });
      if (!data.length) setTableMessage(ratesBody, 3, "No active parking rates configured.");
    } catch (error) {
      setApiStatus(false);
      vehicleSelect.replaceChildren(new Option("Rates unavailable", ""));
      setTableMessage(ratesBody, 3, error.message);
    }
  }

  function paymentPayload() {
    const values = new FormData(paymentForm);
    const body = {
      booking_id: Number(values.get("booking_id")),
      user_id: Number(values.get("user_id")),
      vehicle_type: values.get("vehicle_type"),
      entry_time: values.get("entry_time"),
      exit_time: values.get("exit_time"),
      payment_method: values.get("payment_method"),
    };
    const forceResult = values.get("force_result");
    if (forceResult) body.force_result = forceResult;
    return body;
  }

  async function previewFee() {
    const payload = paymentPayload();
    if (!payload.vehicle_type || !payload.entry_time || !payload.exit_time) {
      showToast("Choose a vehicle and both parking times first.", true);
      return;
    }
    const button = document.querySelector("#preview-button");
    button.disabled = true;
    button.textContent = "Calculating…";
    try {
      const { response, data } = await requestJson("/api/payment/calculate-fee", {
        method: "POST",
        body: JSON.stringify({
          vehicle_type: payload.vehicle_type,
          entry_time: payload.entry_time,
          exit_time: payload.exit_time,
        }),
      });
      if (!response.ok) throw new Error(data.error || "Fee calculation failed.");
      document.querySelector("#fee-amount").textContent = currency.format(data.amount);
      document.querySelector("#fee-note").textContent =
        `${data.billed_hours} billed hour${data.billed_hours === 1 ? "" : "s"} · `
        + `${currency.format(data.rate_per_hour)} / hour`;
      setApiStatus(true);
    } catch (error) {
      showToast(error.message, true);
      if (error.message.includes("Failed to fetch")) setApiStatus(false);
    } finally {
      button.disabled = false;
      button.textContent = "Preview fee";
    }
  }

  function appendResultItem(grid, label, value) {
    const item = document.createElement("div");
    item.className = "result-item";
    const title = document.createElement("span");
    title.textContent = label;
    const detail = document.createElement("span");
    detail.textContent = value || "—";
    item.append(title, detail);
    grid.append(item);
  }

  function showTransactionDetail(payment) {
    transactionDetail.classList.add("is-loaded");
    const status = document.createElement("strong");
    status.textContent = `${payment.payment_status} · ${currency.format(payment.amount)}`;
    const id = document.createElement("span");
    id.textContent = payment.transaction_id;
    const paidAt = document.createElement("span");
    paidAt.textContent = payment.paid_at
      ? `Paid ${dateLabel(payment.paid_at)}`
      : `Created ${dateLabel(payment.created_at)}`;
    transactionDetail.replaceChildren(status, id, paidAt);
  }

  function renderPaymentResult(payment) {
    paymentResult.hidden = false;
    paymentResult.classList.toggle("is-failed", payment.payment_status !== "success");
    const heading = document.createElement("div");
    heading.className = "result-heading";
    const status = document.createElement("strong");
    status.textContent = `Payment ${payment.payment_status}`;
    const amount = document.createElement("span");
    amount.className = "result-amount";
    amount.textContent = currency.format(payment.amount);
    heading.append(status, amount);

    const grid = document.createElement("div");
    grid.className = "result-grid";
    appendResultItem(grid, "Transaction ID", payment.transaction_id);
    appendResultItem(grid, "Receipt", payment.receipt_number);
    appendResultItem(grid, "Duration", `${payment.duration_hours} hours`);
    appendResultItem(grid, "Paid at", dateLabel(payment.paid_at));

    paymentResult.replaceChildren(heading, grid);
    transactionInput.value = payment.transaction_id || "";
    showTransactionDetail(payment);
  }

  function renderReceipt(receipt) {
    paymentResult.hidden = false;
    paymentResult.classList.remove("is-failed");
    const heading = document.createElement("div");
    heading.className = "result-heading";
    const title = document.createElement("strong");
    title.textContent = `Receipt ${receipt.receipt_number}`;
    const amount = document.createElement("span");
    amount.className = "result-amount";
    amount.textContent = currency.format(receipt.amount);
    heading.append(title, amount);

    const grid = document.createElement("div");
    grid.className = "result-grid";
    appendResultItem(grid, "Transaction ID", receipt.transaction_id);
    appendResultItem(grid, "Booking ID", String(receipt.booking_id));
    appendResultItem(grid, "Vehicle", receipt.vehicle_type);
    appendResultItem(grid, "Duration", `${receipt.duration_hours} hours`);
    appendResultItem(grid, "Payment method", receipt.payment_method);
    appendResultItem(grid, "Paid at", dateLabel(receipt.paid_at));

    paymentResult.replaceChildren(heading, grid);
  }

  function setSubmitBusy(button, busy) {
    button.disabled = busy;
    button.classList.toggle("is-loading", busy);
    if (busy) {
      button.textContent = "Processing…";
      button.setAttribute("aria-busy", "true");
    } else {
      button.removeAttribute("aria-busy");
      const arrow = document.createElement("span");
      arrow.setAttribute("aria-hidden", "true");
      arrow.textContent = "→";
      button.replaceChildren(document.createTextNode("Process payment "), arrow);
    }
  }

  paymentForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!paymentForm.reportValidity()) return;
    const button = document.querySelector("#submit-payment");
    setSubmitBusy(button, true);
    try {
      const { data } = await requestJson("/api/payment/simulate", {
        method: "POST",
        body: JSON.stringify(paymentPayload()),
      });
      if (!data.transaction_id) {
        throw new Error(data.error || "Payment could not be processed.");
      }
      setApiStatus(true);
      renderPaymentResult(data);
      showToast(
        data.payment_status === "success"
          ? "Payment completed and receipt issued."
          : "Payment failed. Retry it from transaction tools.",
        data.payment_status !== "success",
      );
    } catch (error) {
      showToast(error.message, true);
      if (error.message.includes("Failed to fetch")) setApiStatus(false);
    } finally {
      setSubmitBusy(button, false);
    }
  });

  document.querySelector("#preview-button")?.addEventListener("click", previewFee);
  document.querySelector("#refresh-rates")?.addEventListener("click", loadRates);

  async function runTransactionAction(action) {
    const transactionId = transactionInput.value.trim();
    if (!transactionId) {
      showToast("Enter a transaction ID first.", true);
      return;
    }
    const paths = {
      status: ["GET", `/api/payment/status/${encodeURIComponent(transactionId)}`],
      receipt: ["GET", `/api/payment/receipt/${encodeURIComponent(transactionId)}`],
      retry: ["POST", `/api/payment/retry/${encodeURIComponent(transactionId)}`],
      refund: ["POST", `/api/payment/refund/${encodeURIComponent(transactionId)}`],
    };
    try {
      const [method, path] = paths[action];
      const { response, data } = await requestJson(path, { method });
      if (!response.ok) {
        throw new Error(data.error || `Could not ${action} this transaction.`);
      }
      setApiStatus(true);
      if (action === "receipt") {
        renderReceipt(data);
        showToast("Receipt loaded.");
      } else {
        if (action === "retry" || action === "refund") renderPaymentResult(data);
        else showTransactionDetail(data);
        showToast(
          action === "status"
            ? "Transaction status updated."
            : `Transaction ${data.payment_status}.`,
          data.payment_status === "failed",
        );
      }
    } catch (error) {
      showToast(error.message, true);
      if (error.message.includes("Failed to fetch")) setApiStatus(false);
    }
  }

  document.querySelector("#transaction-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    await runTransactionAction("status");
  });

  document.querySelectorAll("[data-transaction-action]").forEach((button) => {
    button.addEventListener("click", () => {
      runTransactionAction(button.dataset.transactionAction);
    });
  });

  document.querySelector("#history-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const userId = document.querySelector("#history-user-id").value;
    const status = document.querySelector("#history-status").value;
    const query = status ? `?status=${encodeURIComponent(status)}` : "";
    setTableMessage(historyBody, 8, "Loading payment history…");
    try {
      const { response, data } = await requestJson(
        `/api/payment/history/${encodeURIComponent(userId)}${query}`,
      );
      if (!response.ok) throw new Error(data.error || "Could not load payment history.");
      setApiStatus(true);
      historyBody.replaceChildren();
      data.forEach((payment) => {
        const row = document.createElement("tr");
        row.append(
          textCell(payment.transaction_id, "transaction-id-cell"),
          textCell(String(payment.booking_id)),
          textCell(payment.vehicle_type),
          textCell(`${payment.duration_hours} h`),
          textCell(currency.format(payment.amount)),
          textCell((payment.payment_method || "").replace("simulated_", "")),
        );
        const statusCell = document.createElement("td");
        const badge = document.createElement("span");
        badge.className = `status-pill ${payment.payment_status}`;
        badge.textContent = payment.payment_status;
        statusCell.append(badge);
        row.append(statusCell, textCell(dateLabel(payment.created_at)));

        const selectTransaction = () => {
          transactionInput.value = payment.transaction_id;
          showTransactionDetail(payment);
          document.querySelector("#transactions")?.scrollIntoView({
            behavior: "smooth",
            block: "center",
          });
        };
        row.addEventListener("click", selectTransaction);
        row.addEventListener("keydown", (keyEvent) => {
          if (keyEvent.key === "Enter" || keyEvent.key === " ") {
            keyEvent.preventDefault();
            selectTransaction();
          }
        });
        row.tabIndex = 0;
        row.setAttribute("role", "button");
        row.setAttribute("aria-label", `Open transaction ${payment.transaction_id}`);
        historyBody.append(row);
      });
      if (!data.length) {
        setTableMessage(historyBody, 8, "No payments found for this user.");
      }
      document.querySelector("#history-count").textContent =
        `${data.length} record${data.length === 1 ? "" : "s"} · User ${userId}`;
    } catch (error) {
      setTableMessage(historyBody, 8, error.message);
      showToast(error.message, true);
    }
  });

  const todayLabel = document.querySelector("#today-label");
  if (todayLabel) {
    todayLabel.textContent = new Date().toLocaleDateString("en-IN", {
      weekday: "short",
      day: "numeric",
      month: "short",
      year: "numeric",
    });
  }

  setInitialDates();
  loadRates();
  prefillFromUrlOrSession();
})();
