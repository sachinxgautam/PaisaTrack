document.addEventListener("DOMContentLoaded", () => {
  const PT = window.PaisaTrack;
  const monthInput = document.getElementById("budget-month");
  const list = document.getElementById("budget-list");
  if (!monthInput || !list) return;
  monthInput.value = PT.monthKey();
  const modal = document.getElementById("budget-modal");
  const form = document.getElementById("budget-form");
  let budgets = [];
  const records = new Map();

  const openModal = (budget = null) => {
    form.reset();
    document.getElementById("budget-form-error").textContent = "";
    form.elements.id.value = budget?.id || "";
    form.elements.category.value = budget?.category || "";
    form.elements.monthly_limit.value = budget?.monthly_limit || "";
    form.elements.month.value = budget?.month || monthInput.value;
    document.getElementById("budget-modal-title").textContent = budget ? "Edit budget" : "Create budget";
    modal.classList.remove("hidden");
    form.elements.category.focus();
  };

  const render = (spending) => {
    const current = budgets;
    const planned = current.reduce((sum, item) => sum + Number(item.monthly_limit), 0);
    const spent = spending.categories.reduce((sum, item) => sum + Number(item.amount), 0);
    document.getElementById("budget-planned").textContent = PT.money(planned);
    document.getElementById("budget-spent").textContent = PT.money(spent);
    document.getElementById("budget-remaining").textContent = PT.money(planned - spent);
    document.getElementById("budget-count").textContent = `${current.length} ${current.length === 1 ? "budget" : "budgets"}`;

    if (!current.length) {
      list.innerHTML = '<article class="panel budget-empty-card"><span class="empty-orbit">◷</span><h3>A little structure can go a long way</h3><p>Set a monthly limit for a category you care about. Your spending will be compared automatically.</p><button class="button button-secondary" type="button" data-open-budget>Create your first budget <span>→</span></button></article>';
      return;
    }
    list.innerHTML = current.map((budget, index) => {
      records.set(String(budget.id), budget);
      const limit = Number(budget.monthly_limit);
      const amount = Number(budget.used_amount || 0);
      const remaining = Number(budget.remaining_amount ?? (limit - amount));
      const percent = Number(budget.usage_percentage || 0);
      const ratio = percent / 100;
      const state = limit <= 0 ? (amount > 0 ? "over" : "safe") : ratio >= 1 ? "over" : ratio >= 0.8 ? "warning" : "safe";
      const status = state === "over" ? `Over by ${PT.money(Math.abs(remaining))}` : state === "warning" ? "Nearly at your limit" : `${PT.money(remaining)} remaining`;
      const scope = budget.budget_scope === "overall" ? "ALL CATEGORIES" : "CATEGORY PLAN";
      return `<article class="panel budget-card" style="--card-delay:${index * 45}ms"><div class="budget-card-top"><span class="budget-card-icon budget-icon-${index % 5}">${budget.category.trim().charAt(0).toUpperCase()}</span><div class="budget-card-menu"><button class="icon-button row-action" type="button" data-edit-budget="${budget.id}" aria-label="Edit ${PT.escapeHtml(budget.category)} budget" title="Edit">✎</button><button class="icon-button row-action danger-action" type="button" data-delete-budget="${budget.id}" aria-label="Delete ${PT.escapeHtml(budget.category)} budget" title="Delete">×</button></div></div><span class="eyebrow">${PT.escapeHtml(budget.month)} · ${scope}</span><h3>${PT.escapeHtml(budget.category)}</h3><div class="budget-card-numbers"><strong>${PT.money(amount)}</strong><span>of ${PT.money(limit)}</span></div><div class="progress-track progress-track-large"><span class="progress-fill ${state}" style="width:${Math.min(Math.max(ratio * 100, 0), 100)}%"></span></div><div class="budget-card-foot"><span>${Math.round(percent)}% used</span><span class="budget-state ${state}">${PT.escapeHtml(status)}</span></div></article>`;
    }).join("");
  };

  const load = async () => {
    list.innerHTML = '<article class="panel loading-card">Loading your budgets…</article>';
    try {
      const [budgetData, spending] = await Promise.all([
        PT.api(`/api/budgets?month=${monthInput.value}`),
        PT.api(`/api/summary/categories?month=${monthInput.value}`),
      ]);
      budgets = budgetData.budgets;
      render(spending);
    } catch (error) {
      list.innerHTML = `<article class="panel loading-card error-text">${PT.escapeHtml(error.message)}</article>`;
      PT.toast(error.message, "error");
    }
  };

  document.addEventListener("click", async (event) => {
    if (event.target.closest("[data-open-budget]")) openModal();
    const edit = event.target.closest("[data-edit-budget]");
    if (edit) openModal(records.get(edit.dataset.editBudget));
    const remove = event.target.closest("[data-delete-budget]");
    if (remove) {
      const budget = records.get(remove.dataset.deleteBudget);
      if (!budget || !window.confirm(`Delete the ${budget.category} budget for ${budget.month}?`)) return;
      remove.disabled = true;
      try {
        await PT.api(`/api/budgets/${budget.id}`, { method: "DELETE" });
        PT.notifyFinanceChanged();
        PT.toast("Budget deleted.");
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
      category: form.elements.category.value.trim(),
      monthly_limit: form.elements.monthly_limit.value,
      month: form.elements.month.value,
    };
    const submit = form.querySelector('[type="submit"]');
    PT.setButtonBusy(submit, true, "Saving…");
    try {
      await PT.api(id ? `/api/budgets/${id}` : "/api/budgets", { method: id ? "PATCH" : "POST", body: payload });
      PT.notifyFinanceChanged();
      modal.classList.add("hidden");
      monthInput.value = payload.month;
      PT.toast(id ? "Budget updated." : "Budget created.");
      await load();
    } catch (error) {
      document.getElementById("budget-form-error").textContent = error.message;
    } finally {
      PT.setButtonBusy(submit, false);
    }
  });
  monthInput.addEventListener("change", load);
  PT.onFinanceChanged(load);
  window.addEventListener("pageshow", (event) => { if (event.persisted) load(); });
  load();
});
