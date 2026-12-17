document.addEventListener("DOMContentLoaded", () => {
  const PT = window.PaisaTrack;
  const body = document.getElementById("transactions-body");
  if (!body) return;
  const modal = document.getElementById("transaction-modal");
  const form = document.getElementById("transaction-form");
  const records = new Map();
  let allTransactions = [];
  const todayIso = () => {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  };

  const openModal = (transaction = null) => {
    form.reset();
    document.getElementById("transaction-form-error").textContent = "";
    form.elements.id.value = transaction?.id || "";
    form.elements.transaction_type.value = transaction?.transaction_type || "expense";
    form.elements.amount.value = transaction?.amount || "";
    form.elements.category.value = transaction?.category || "";
    form.elements.date.value = transaction?.date || todayIso();
    form.elements.description.value = transaction?.description || "";
    document.getElementById("transaction-modal-title").textContent = transaction ? "Edit transaction" : "Add transaction";
    document.getElementById("transaction-submit").innerHTML = transaction ? "Save changes <span>→</span>" : "Save transaction <span>→</span>";
    modal.classList.remove("hidden");
    form.elements.amount.focus();
  };

  const render = () => {
    const search = document.getElementById("transaction-search").value.trim().toLowerCase();
    const type = document.getElementById("filter-type").value;
    const from = document.getElementById("filter-from").value;
    const to = document.getElementById("filter-to").value;
    const filtered = allTransactions.filter((item) => {
      const haystack = `${item.category} ${item.description} ${item.amount}`.toLowerCase();
      return (!search || haystack.includes(search))
        && (type === "all" || item.transaction_type === type)
        && (!from || item.date >= from)
        && (!to || item.date <= to);
    });
    document.getElementById("transaction-count").textContent = `${filtered.length} ${filtered.length === 1 ? "transaction" : "transactions"}`;
    if (!filtered.length) {
      const hasFilters = Boolean(search || type !== "all" || from || to);
      body.innerHTML = `<tr><td colspan="6"><div class="table-empty"><span class="empty-orbit">${hasFilters ? "⌕" : "↕"}</span><strong>${hasFilters ? "No matching transactions" : "No transactions yet"}</strong><small>${hasFilters ? "Try adjusting your filters." : "Your financial activity will appear here."}</small>${hasFilters ? "" : '<button class="text-link" type="button" data-open-transaction>Add your first transaction →</button>'}</div></td></tr>`;
      return;
    }
    body.innerHTML = filtered.map((item) => {
      records.set(String(item.id), item);
      const title = item.description || item.category;
      return `<tr><td><div class="transaction-cell"><span class="transaction-glyph ${item.transaction_type}">${item.transaction_type === "income" ? "↙" : "↗"}</span><span><strong>${PT.escapeHtml(title)}</strong><small>${item.description ? PT.escapeHtml(item.category) : item.transaction_type === "income" ? "Income" : "Expense"}</small></span></div></td><td><span class="category-tag">${PT.escapeHtml(item.category)}</span></td><td class="date-cell">${PT.dateLabel(item.date)}</td><td><span class="type-pill ${item.transaction_type}">${item.transaction_type === "income" ? "Income" : "Expense"}</span></td><td class="amount-cell ${item.transaction_type}">${item.transaction_type === "income" ? "+" : "−"}${PT.money(item.amount)}</td><td><div class="row-actions"><button class="icon-button row-action" type="button" data-edit="${item.id}" aria-label="Edit ${PT.escapeHtml(title)}" title="Edit">✎</button><button class="icon-button row-action danger-action" type="button" data-delete="${item.id}" aria-label="Delete ${PT.escapeHtml(title)}" title="Delete">×</button></div></td></tr>`;
    }).join("");
  };

  const load = async () => {
    body.innerHTML = '<tr><td colspan="6" class="loading-cell">Loading transactions…</td></tr>';
    try {
      const result = await PT.api("/api/transactions");
      allTransactions = result.transactions;
      render();
    } catch (error) {
      body.innerHTML = `<tr><td colspan="6" class="loading-cell error-text">${PT.escapeHtml(error.message)}</td></tr>`;
      PT.toast(error.message, "error");
    }
  };

  document.addEventListener("click", async (event) => {
    if (event.target.closest("[data-open-transaction]")) openModal();
    const edit = event.target.closest("[data-edit]");
    if (edit) openModal(records.get(edit.dataset.edit));
    const remove = event.target.closest("[data-delete]");
    if (remove) {
      const item = records.get(remove.dataset.delete);
      if (!item || !window.confirm(`Delete this ${item.transaction_type}? This cannot be undone.`)) return;
      remove.disabled = true;
      try {
        await PT.api(`/api/transactions/${item.id}`, { method: "DELETE" });
        PT.notifyFinanceChanged();
        PT.toast("Transaction deleted.");
        await load();
      } catch (error) {
        PT.toast(error.message, "error");
        remove.disabled = false;
      }
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!form.reportValidity()) return;
    const id = form.elements.id.value;
    const payload = {
      transaction_type: form.elements.transaction_type.value,
      amount: form.elements.amount.value,
      category: form.elements.category.value.trim(),
      date: form.elements.date.value,
      description: form.elements.description.value.trim(),
    };
    const button = document.getElementById("transaction-submit");
    PT.setButtonBusy(button, true, "Saving…");
    try {
      await PT.api(id ? `/api/transactions/${id}` : "/api/transactions", {
        method: id ? "PATCH" : "POST", body: payload,
      });
      PT.notifyFinanceChanged();
      modal.classList.add("hidden");
      PT.toast(id ? "Transaction updated." : "Transaction added.");
      await load();
    } catch (error) {
      document.getElementById("transaction-form-error").textContent = error.message;
    } finally {
      PT.setButtonBusy(button, false);
    }
  });

  ["transaction-search", "filter-type", "filter-from", "filter-to"].forEach((id) => {
    document.getElementById(id).addEventListener(id === "transaction-search" ? "input" : "change", render);
  });
  if (new URLSearchParams(location.search).get("new") === "1") openModal();
  load();
});
