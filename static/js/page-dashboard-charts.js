/**
 * Dashboard Charts
 * 1. Production Overview (Bar Chart)
 *    - Grouped bar chart of daily inspected, rejected, and passed quantities.
 *    - Supports data range selection: Last 7 days / This Month.
 * 2. PO Status Distribution (Doughnut Chart)
 * 3. Batch Status Distribution (Doughnut Chart)
 * All charts use the AdminLTE Chart.js theme (dev-chartjs-theme.js) for consistent styling.
 */

(function () {
    'use strict';

    const canvas = document.getElementById('prod-overview-chart');
    const selectEl = document.getElementById('prod-overview-select');
    const dataEl = document.getElementById('prod-overview-data');
    if (!canvas || !selectEl || !dataEl) return;

    // Data injected from template
    const rawData = JSON.parse(dataEl.textContent || '[]');

    if (!rawData.length) {
        // No data - show a message on the canvas
        const ctx = canvas.getContext('2d');
        const root = document.documentElement;
        const textColor = getComputedStyle(root).getPropertyValue('--bs-secondary-color').trim() || '#6c757d';
        ctx.font = '14px system-ui, sans-serif';
        ctx.fillStyle = textColor;
        ctx.textAlign = 'center';
        ctx.fillText('No production data available', canvas.width / 2, canvas.height / 2);
        selectEl.disabled = true;
        return;
    }

    // Aggregate by date (SQL groups by datetime, not date - may have multiple rows per day)
    const byDate = new Map();
    for (const row of rawData) {
        const date = row.date;
        if (!byDate.has(date)) {
            byDate.set(date, { date, inspected: 0, rejected: 0, passed: 0 });
        }
        const agg = byDate.get(date);
        agg.inspected += Number(row.inspected) || 0;
        agg.rejected += Number(row.rejected) || 0;
        agg.passed += Number(row.passed) || 0;
    }
    let allData = Array.from(byDate.values());

    // Sort by date
    allData.sort((a, b) => a.date.localeCompare(b.date));

    // Determine the maximum date in the dataset
    const maxDateStr = allData[allData.length - 1].date;
    const maxDate = new Date(maxDateStr + 'T00:00:00'); // local midnight

    let chartInstance = null;

    // Helper to parse YYYY-MM-DD to Date (local)
    const parseDate = (s) => new Date(s + 'T00:00:00');

    // Filter data based on selection
    function filterData(data, mode) {
        if (mode === 'last7') {
            // Last 7 days from max date (inclusive)
            const cutoff = new Date(maxDate);
            cutoff.setDate(cutoff.getDate() - 6); // 7 days total: maxDate - 6 days
            return data.filter(d => parseDate(d.date) >= cutoff);
        } else if (mode === 'thisMonth') {
            // Current month relative to max date
            const year = maxDate.getFullYear();
            const month = maxDate.getMonth();
            const monthStart = new Date(year, month, 1);
            const monthEnd = new Date(year, month + 1, 0); // last day of month
            return data.filter(d => {
                const dte = parseDate(d.date);
                return dte >= monthStart && dte <= monthEnd;
            });
        }
        return data;
    }

    // Build chart datasets from filtered data
    function buildChartData(data) {
        const labels = data.map(d => d.date);
        const inspected = data.map(d => d.inspected);
        const rejected = data.map(d => d.rejected);
        const passed = data.map(d => d.passed);
        return { labels, inspected, rejected, passed };
    }

    // Resolve theme colors from CSS variables
    function getThemeColors() {
        const root = document.documentElement;
        const cssVar = (name, fallback) =>
            getComputedStyle(root).getPropertyValue(name).trim() || fallback;

        const primary = cssVar('--bs-primary', '#0d6efd');
        const danger = cssVar('--bs-danger', '#dc3545');
        const info = cssVar('--bs-info', '#0dcaf0');

        const alpha = (color, opacity) => {
            let hex = String(color).trim().replace(/^#/, '');
            if (!/^[\da-f]{3}([\da-f]{3})?$/i.test(hex)) return color;
            if (hex.length === 3) hex = [...hex].map(c => c + c).join('');
            const [r, g, b] = [0, 2, 4].map(i => Number.parseInt(hex.slice(i, i + 2), 16));
            return `rgba(${r}, ${g}, ${b}, ${opacity})`;
        };

        return {
            inspected: { bg: alpha(primary, 0.7), border: primary },
            rejected: { bg: alpha(danger, 0.7), border: danger },
            passed: { bg: alpha(info, 0.7), border: info },
        };
    }

    // Render or update chart - minimal options, rely on AdminLTE theme defaults
    function renderChart(data) {
        const colors = getThemeColors();
        const { labels, inspected, rejected, passed } = buildChartData(data);

        const ctx = canvas.getContext('2d');

        if (chartInstance) {
            chartInstance.data.labels = labels;
            chartInstance.data.datasets[0].data = inspected;
            chartInstance.data.datasets[1].data = rejected;
            chartInstance.data.datasets[2].data = passed;
            // Update colors in case theme changed
            chartInstance.data.datasets[0].backgroundColor = colors.inspected.bg;
            chartInstance.data.datasets[0].borderColor = colors.inspected.border;
            chartInstance.data.datasets[1].backgroundColor = colors.rejected.bg;
            chartInstance.data.datasets[1].borderColor = colors.rejected.border;
            chartInstance.data.datasets[2].backgroundColor = colors.passed.bg;
            chartInstance.data.datasets[2].borderColor = colors.passed.border;
            chartInstance.update();
        } else {
            chartInstance = new Chart(ctx, {
                type: 'bar',
                data: {
                    labels: labels,
                    datasets: [
                        {
                            label: 'Inspected',
                            data: inspected,
                            backgroundColor: colors.inspected.bg,
                            borderColor: colors.inspected.border,
                            borderWidth: 1,
                        },
                        {
                            label: 'Rejected',
                            data: rejected,
                            backgroundColor: colors.rejected.bg,
                            borderColor: colors.rejected.border,
                            borderWidth: 1,
                        },
                        {
                            label: 'Passed',
                            data: passed,
                            backgroundColor: colors.passed.bg,
                            borderColor: colors.passed.border,
                            borderWidth: 1,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        tooltip: {
                            callbacks: {
                                label: (context) => `${context.dataset.label}: ${context.raw.toLocaleString()}`,
                            },
                        },
                    },
                    scales: {
                        x: {
                            ticks: {
                                maxRotation: 45,
                                minRotation: 45,
                                autoSkip: labels.length > 14,
                            },
                        },
                        y: {
                            beginAtZero: true,
                            ticks: {
                                callback: (value) => value.toLocaleString(),
                            },
                            title: {
                                display: true,
                                text: 'Quantity',
                            },
                        },
                    },
                },
            });
        }
    }

    // Initial render with default selection (Last 7 days)
    let currentMode = 'last7';
    renderChart(filterData(allData, currentMode));

    // Handle selection change
    selectEl.addEventListener('change', function () {
        currentMode = this.value; // 'last7' or 'thisMonth'
        renderChart(filterData(allData, currentMode));
    });

    // Re-render on theme change (color mode toggle)
    const root = document.documentElement;
    new MutationObserver(() => {
        if (chartInstance) {
            renderChart(filterData(allData, currentMode));
        }
    }).observe(root, { attributes: true, attributeFilter: ['data-bs-theme'] });

})();

/**
 * Status Distribution Doughnut Charts
 * Renders doughnut charts for Purchase Order status and Production Batch status
 * distributions. Data is injected from the template via JSON script tags
 * (#po-status-dist-data and #batch-status-dist-data), each row shaped {status, count}.
 */
(function () {
    'use strict';

    // Colors per known status matching .badge text colors from styles.css.
    const STATUS_COLORS = {
        'drafted': '#969494',
        'received': '#f5cc51',
        'planned': '#55e9f7',
        'sampling': '#55e9f7',
        'in-production': '#61e67e',
        'in production': '#61e67e',
        'partially completed': '#52a7f7',
        'completed': '#52a7f7',
        'canceled': '#f35b6b',
        'cancelled': '#f35b6b',
    };
    const FALLBACK_PALETTE = ['#0d6efd', '#6610f2', '#6f42c1', '#d63384', '#fd7e14', '#ffc107', '#20c997', '#0dcaf0'];

    // Build a doughnut chart inside one card, or draw a "no data" message.
    function buildStatusDoughnut(canvasId, dataElId) {
        const canvas = document.getElementById(canvasId);
        const dataEl = document.getElementById(dataElId);
        if (!canvas || !dataEl) return;

        const rows = JSON.parse(dataEl.textContent || '[]');
        const labels = rows.map(r => r.status);
        const counts = rows.map(r => Number(r.count) || 0);

        if (!rows.length) {
            const ctx = canvas.getContext('2d');
            const root = document.documentElement;
            const textColor = getComputedStyle(root).getPropertyValue('--bs-secondary-color').trim() || '#6c757d';
            ctx.font = '14px system-ui, sans-serif';
            ctx.fillStyle = textColor;
            ctx.textAlign = 'center';
            ctx.fillText('No data available', canvas.width / 2, canvas.height / 2);
            return;
        }

        // lteChartTheme is provided by dev-chartjs-theme.js
        const cssVar = globalThis.lteChartTheme?.cssVar
            || ((name, fallback) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback);
        const surface = cssVar('--bs-body-bg', '#fff');

        const backgroundColor = rows.map((row, i) => {
            const key = String(row.status).toLowerCase();
            return STATUS_COLORS[key] || FALLBACK_PALETTE[i % FALLBACK_PALETTE.length];
        });

        return new Chart(canvas.getContext('2d'), {
            type: 'doughnut',
            data: {
                labels: labels,
                datasets: [{
                    data: counts,
                    backgroundColor: backgroundColor,
                    borderColor: surface,
                    borderWidth: 2,
                    hoverOffset: 6,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: '62%',
                plugins: {
                    legend: {
                        position: 'bottom',
                    },
                    tooltip: {
                        callbacks: {
                            label: (context) => {
                                const total = context.dataset.data.reduce((s, v) => s + v, 0) || 1;
                                const pct = Math.round((context.raw / total) * 100);
                                return `Count: ${context.raw.toLocaleString()} (${pct}%)`;
                            },
                        },
                    },
                },
            },
        });
    }

    buildStatusDoughnut('po-status-dist-chart', 'po-status-dist-data');
    buildStatusDoughnut('batch-status-dist-chart', 'batch-status-dist-data');

    // Keep the slice borders in step with the surface color on theme change.
    const rootEl = document.documentElement;
    new MutationObserver(() => {
        const surface = getComputedStyle(rootEl).getPropertyValue('--bs-body-bg').trim() || '#fff';
        for (const chart of Object.values(Chart.instances)) {
            if (chart.config.type !== 'doughnut') continue;
            chart.data.datasets.forEach(ds => { ds.borderColor = surface; });
            chart.update('none');
        }
    }).observe(rootEl, { attributes: true, attributeFilter: ['data-bs-theme'] });

})();