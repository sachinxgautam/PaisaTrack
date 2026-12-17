document.addEventListener("DOMContentLoaded", () => {
  const PT = window.PaisaTrack;
  const monthInput = document.getElementById("analytics-month");
  if (!monthInput) return;
  monthInput.value = PT.monthKey();
  const colors = ["#9b8cff", "#5da8ff", "#57d7b5", "#f5b96a", "#f078a9", "#8aa0b9", "#6bd7e8"];
  let trendChart;
  let categoryChart;

  const tooltip = { backgroundColor: "#202536", titleColor: "#f4f5fa", bodyColor: "#c8ccda", borderColor: "rgba(155,140,255,.25)", borderWidth: 1, padding: 12, callbacks: { label: (context) => `${context.dataset.label || context.label}: ${PT.money(context.raw)}` } };
  const showEmpty = (canvasId, emptyId, hasData) => {
    document.getElementById(canvasId).classList.toggle("hidden", !hasData);
    document.getElementById(emptyId).classList.toggle("hidden", hasData);
  };

  const load = async () => {
    const focus = monthInput.value || PT.monthKey();
    const [year, month] = focus.split("-").map(Number);
    const months = Array.from({ length: 6 }, (_, index) => PT.monthKey(new Date(year, month - 6 + index, 1)));
    try {
      const [summaries, categoryData] = await Promise.all([
        Promise.all(months.map((item) => PT.api(`/api/summary/monthly?month=${item}`))),
        PT.api(`/api/summary/categories?month=${focus}`),
      ]);
      const current = summaries.at(-1) || { income: "0", expense: "0" };
      const income = Number(current.income);
      const expense = Number(current.expense);
      document.getElementById("analytics-income").textContent = PT.money(income);
      document.getElementById("analytics-expense").textContent = PT.money(expense);
      document.getElementById("analytics-rate").textContent = `${Math.round(income ? ((income - expense) / income) * 100 : 0)}%`;

      const trendHasData = summaries.some((item) => Number(item.income) || Number(item.expense));
      showEmpty("analytics-trend-chart", "trend-empty", trendHasData);
      if (trendHasData && window.Chart) {
        trendChart?.destroy();
        trendChart = new Chart(document.getElementById("analytics-trend-chart"), {
          type: "line",
          data: {
            labels: months.map((item) => PT.monthLabel(item)),
            datasets: [
              { label: "Income", data: summaries.map((item) => Number(item.income)), borderColor: "#a69bff", backgroundColor: "rgba(155,140,255,.12)", fill: true, tension: .36, pointRadius: 3, pointHoverRadius: 5 },
              { label: "Expenses", data: summaries.map((item) => Number(item.expense)), borderColor: "#68adff", backgroundColor: "rgba(93,168,255,.08)", fill: true, tension: .36, pointRadius: 3, pointHoverRadius: 5 },
            ],
          },
          options: {
            responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
            plugins: { legend: { display: false }, tooltip },
            scales: {
              x: { grid: { display: false }, border: { display: false }, ticks: { color: "#778197" } },
              y: { beginAtZero: true, grid: { color: "rgba(145,157,181,.09)" }, border: { display: false }, ticks: { color: "#778197", callback: (value) => new Intl.NumberFormat("en-IN", { notation: Math.abs(value) >= 100000 ? "compact" : "standard", maximumFractionDigits: 1 }).format(value) } },
            },
          },
        });
      }

      const categories = categoryData.categories;
      const total = categories.reduce((sum, item) => sum + Number(item.amount), 0);
      document.getElementById("analytics-category-total").textContent = PT.money(total);
      showEmpty("analytics-category-chart", "analytics-category-empty", categories.length > 0);
      if (categories.length && window.Chart) {
        categoryChart?.destroy();
        categoryChart = new Chart(document.getElementById("analytics-category-chart"), {
          type: "doughnut",
          data: { labels: categories.map((item) => item.category), datasets: [{ data: categories.map((item) => Number(item.amount)), backgroundColor: colors, borderColor: "#141824", borderWidth: 4, hoverOffset: 5 }] },
          options: { responsive: true, maintainAspectRatio: false, cutout: "76%", plugins: { legend: { display: false }, tooltip } },
        });
      }
      document.getElementById("analytics-category-legend").innerHTML = categories.map((item, index) => `<div class="category-legend-row"><span><i class="legend-dot" style="--dot:${colors[index % colors.length]}"></i>${PT.escapeHtml(item.category)}</span><strong>${PT.money(item.amount)}</strong></div>`).join("") || '<p class="subtle-empty">No category totals to show yet.</p>';
    } catch (error) {
      PT.toast(error.message, "error");
      document.getElementById("trend-empty").textContent = "Could not load your analytics. Please try again.";
      document.getElementById("trend-empty").classList.remove("hidden");
    }
  };

  monthInput.addEventListener("change", load);
  load();
});
