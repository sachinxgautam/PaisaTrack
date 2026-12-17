document.addEventListener("DOMContentLoaded", () => {
  const PT = window.PaisaTrack;
  const monthInput = document.getElementById("dashboard-month");
  if (!monthInput) return;
  monthInput.value = PT.monthKey();

  const palette = ["#9b8cff", "#5da8ff", "#57d7b5", "#f5b96a", "#f078a9", "#8aa0b9", "#6bd7e8"];
  let flowChart;
  let categoryChart;

  const showEmpty = (canvasId, emptyId, hasData) => {
    const canvas = document.getElementById(canvasId);
    const empty = document.getElementById(emptyId);
    canvas.classList.toggle("hidden", !hasData);
    empty.classList.toggle("hidden", hasData);
  };

  const renderFlow = async (focusMonth) => {
    const [year, month] = focusMonth.split("-").map(Number);
    const months = Array.from({ length: 6 }, (_, index) => PT.monthKey(new Date(year, month - 6 + index, 1)));
    const summaries = await Promise.all(months.map((item) => PT.api(`/api/summary/monthly?month=${item}`)));
    const hasData = summaries.some((item) => Number(item.income) || Number(item.expense));
    showEmpty("cashflow-chart", "cashflow-empty", hasData);
    if (!hasData || !window.Chart) return;
    flowChart?.destroy();
    flowChart = new Chart(document.getElementById("cashflow-chart"), {
      type: "bar",
      data: {
        labels: months.map((item) => PT.monthLabel(item)),
        datasets: [
          { label: "Income", data: summaries.map((item) => Number(item.income)), backgroundColor: "rgba(155,140,255,.82)", borderRadius: 6, maxBarThickness: 20 },
          { label: "Expenses", data: summaries.map((item) => Number(item.expense)), backgroundColor: "rgba(93,168,255,.78)", borderRadius: 6, maxBarThickness: 20 },
        ],
      },
      options: chartOptions(),
    });
  };

  const renderCategories = (categories) => {
    const total = categories.reduce((sum, item) => sum + Number(item.amount), 0);
    document.getElementById("donut-total").textContent = PT.money(total);
    const hasData = categories.length > 0;
    showEmpty("category-chart", "category-empty", hasData);
    if (hasData && window.Chart) {
      categoryChart?.destroy();
      categoryChart = new Chart(document.getElementById("category-chart"), {
        type: "doughnut",
        data: { labels: categories.map((item) => item.category), datasets: [{ data: categories.map((item) => Number(item.amount)), backgroundColor: palette, borderColor: "#141824", borderWidth: 4, hoverOffset: 5 }] },
        options: { responsive: true, maintainAspectRatio: false, cutout: "76%", plugins: { legend: { display: false }, tooltip: tooltipOptions() } },
      });
    }
    document.getElementById("category-legend").innerHTML = categories.slice(0, 5).map((item, index) => `<div class="category-legend-row"><span><i class="legend-dot" style="--dot:${palette[index % palette.length]}"></i>${PT.escapeHtml(item.category)}</span><strong>${PT.money(item.amount)}</strong></div>`).join("") || `<p class="subtle-empty">Your spending categories will appear here.</p>`;
  };

  const renderRecent = (items) => {
    const tbody = document.getElementById("recent-transactions");
    if (!items.length) {
      tbody.innerHTML = '<tr><td colspan="3"><div class="table-empty"><span class="empty-orbit">↕</span><strong>No activity yet</strong><small>Your transactions will show up here.</small></div></td></tr>';
      return;
    }
    tbody.innerHTML = items.slice(0, 5).map((item) => `<tr><td><div class="transaction-cell"><span class="transaction-glyph ${item.transaction_type}">${item.transaction_type === "income" ? "↙" : "↗"}</span><span><strong>${PT.escapeHtml(item.description || item.category)}</strong><small>${PT.escapeHtml(item.category)}</small></span></div></td><td class="date-cell">${PT.dateLabel(item.date, { day: "numeric", month: "short" })}</td><td class="amount-cell ${item.transaction_type}">${item.transaction_type === "income" ? "+" : "−"}${PT.money(item.amount)}</td></tr>`).join("");
  };

  const renderBudgets = (monthBudgets) => {
    const target = document.getElementById("dashboard-budgets");
    if (!monthBudgets.length) {
      target.innerHTML = '<div class="budget-empty"><span class="empty-orbit">◷</span><strong>No budgets set</strong><small>Give your categories a monthly plan.</small><a class="text-link" href="/budgets">Create a budget →</a></div>';
      return;
    }
    target.innerHTML = monthBudgets.slice(0, 4).map((budget) => {
      const limit = Number(budget.monthly_limit);
      const spent = Number(budget.used_amount || 0);
      const remaining = Number(budget.remaining_amount ?? (limit - spent));
      const percent = Number(budget.usage_percentage || 0);
      const state = limit <= 0 ? (spent > 0 ? "over" : "safe") : percent >= 100 ? "over" : percent >= 80 ? "warning" : "safe";
      const scope = budget.budget_scope === "overall" ? "All categories" : budget.category;
      const status = state === "over" ? `Over by ${PT.money(Math.abs(remaining))}` : state === "warning" ? "Approaching limit" : `${PT.money(remaining)} left`;
      return `<div class="budget-mini"><div class="budget-mini-head"><span>${PT.escapeHtml(scope)}</span><strong>${PT.money(spent)} <small>of ${PT.money(limit)}</small></strong></div><div class="progress-track"><span class="progress-fill ${state}" style="width:${Math.min(Math.max(percent, 0), 100)}%"></span></div><div class="budget-mini-foot"><span>${Math.round(percent)}% used</span><span class="budget-state ${state}">${PT.escapeHtml(status)}</span></div></div>`;
    }).join("");
  };

  const load = async () => {
    const month = monthInput.value || PT.monthKey();
    try {
      const [summary, transactions, categoryData, budgetData] = await Promise.all([
        PT.api(`/api/summary/monthly?month=${month}`),
        PT.api("/api/transactions"),
        PT.api(`/api/summary/categories?month=${month}`),
        PT.api(`/api/budgets?month=${month}`),
      ]);
      document.getElementById("metric-income").textContent = PT.money(summary.income);
      document.getElementById("metric-expense").textContent = PT.money(summary.expense);
      document.getElementById("metric-net").textContent = PT.money(summary.net);
      const savingsRate = Number(summary.income) ? (Number(summary.net) / Number(summary.income)) * 100 : 0;
      document.getElementById("metric-savings-rate").textContent = `${Math.round(savingsRate)}% saved`;
      renderRecent(transactions.transactions);
      renderCategories(categoryData.categories);
      renderBudgets(budgetData.budgets);
      await renderFlow(month);
      document.querySelectorAll(".metric-card").forEach((card, index) => window.setTimeout(() => card.classList.add("is-ready"), index * 70));
    } catch (error) {
      PT.toast(error.message, "error");
      document.getElementById("recent-transactions").innerHTML = '<tr><td colspan="3" class="loading-cell">Could not load your data. Please refresh to try again.</td></tr>';
    }
  };

  function chartOptions() {
    return {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { display: false }, tooltip: tooltipOptions() },
      scales: {
        x: { grid: { display: false }, border: { display: false }, ticks: { color: "#778197", font: { family: "DM Sans" } } },
        y: { beginAtZero: true, grid: { color: "rgba(145,157,181,.09)" }, border: { display: false }, ticks: { color: "#778197", callback: (value) => compactTick(value) } },
      },
    };
  }
  function tooltipOptions() {
    return { backgroundColor: "#202536", titleColor: "#f4f5fa", bodyColor: "#c8ccda", borderColor: "rgba(155,140,255,.25)", borderWidth: 1, padding: 12, callbacks: { label: (context) => `${context.dataset.label || context.label}: ${PT.money(context.raw)}` } };
  }
  function compactTick(value) { return new Intl.NumberFormat("en-IN", { notation: Math.abs(value) >= 100000 ? "compact" : "standard", maximumFractionDigits: 1 }).format(value); }

  monthInput.addEventListener("change", load);
  PT.onFinanceChanged(load);
  window.addEventListener("pageshow", (event) => { if (event.persisted) load(); });
  load();
});
