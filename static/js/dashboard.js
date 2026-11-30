document.addEventListener('DOMContentLoaded', () => {
    if (typeof Chart === 'undefined') {
        return;
    }

    const dashEl = document.getElementById('dashboard-chart-data');
    if (dashEl) {
        try {
            const data = JSON.parse(dashEl.textContent);
            const donutCanvas = document.getElementById('projectProgressDonut');
            if (donutCanvas) {
                new Chart(donutCanvas, {
                    type: 'doughnut',
                    data: {
                        labels: ['Actual Completion', 'Remaining'],
                        datasets: [
                            {
                                data: [data.overallActual, data.overallRemaining],
                                backgroundColor: ['#16a34a', '#a7f3d0'],
                                borderWidth: 0,
                                hoverOffset: 4,
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        cutout: '72%',
                        plugins: {
                            legend: { display: false },
                            tooltip: {
                                callbacks: { label: (ctx) => `${ctx.label}: ${ctx.parsed}%` },
                            },
                        },
                    },
                });
            }

            const barCanvas = document.getElementById('plannedVsActualChart');
            if (barCanvas && Array.isArray(data.labels) && data.labels.length > 0) {
                new Chart(barCanvas, {
                    type: 'bar',
                    data: {
                        labels: data.labels,
                        datasets: [
                            {
                                label: 'Planned %',
                                data: data.plannedSeries,
                                backgroundColor: '#93c5fd',
                                borderRadius: 6,
                            },
                            {
                                label: 'Approved Actual %',
                                data: data.actualSeries,
                                backgroundColor: '#16a34a',
                                borderRadius: 6,
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        scales: {
                            y: {
                                beginAtZero: true,
                                max: 100,
                                ticks: { callback: (value) => `${value}%` },
                            },
                        },
                        plugins: {
                            legend: { position: 'top', align: 'end' },
                        },
                    },
                });
            }
        } catch (err) {
            // Ignore malformed chart JSON
        }
    }

    const analyticsEl = document.getElementById('analytics-chart-data');
    if (analyticsEl) {
        try {
            const aData = JSON.parse(analyticsEl.textContent);

            const lineCanvas = document.getElementById('analyticsLineChart');
            if (lineCanvas && Array.isArray(aData.timeLabels) && aData.timeLabels.length > 0) {
                new Chart(lineCanvas, {
                    type: 'line',
                    data: {
                        labels: aData.timeLabels,
                        datasets: [
                            {
                                label: 'Planned',
                                data: aData.timePlanned,
                                borderColor: '#1660d3',
                                backgroundColor: 'rgba(22, 96, 211, 0.1)',
                                borderWidth: 2.5,
                                tension: 0.28,
                                pointRadius: 4,
                                pointBackgroundColor: '#1660d3',
                            },
                            {
                                label: 'Actual',
                                data: aData.timeActual,
                                borderColor: '#16a34a',
                                backgroundColor: 'rgba(22, 163, 74, 0.1)',
                                borderWidth: 2.5,
                                tension: 0.28,
                                pointRadius: 4,
                                pointBackgroundColor: '#16a34a',
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        scales: {
                            y: {
                                beginAtZero: true,
                                max: 100,
                                ticks: { callback: (val) => `${val}%` },
                            },
                        },
                        plugins: {
                            legend: { position: 'top' },
                        },
                    },
                });
            }

            const statusCanvas = document.getElementById('activityStatusDonut');
            if (statusCanvas && Array.isArray(aData.statusValues)) {
                const total = aData.statusValues.reduce((acc, v) => acc + v, 0);
                new Chart(statusCanvas, {
                    type: 'doughnut',
                    data: {
                        labels: total > 0 ? aData.statusLabels : ['No Activities'],
                        datasets: [
                            {
                                data: total > 0 ? aData.statusValues : [1],
                                backgroundColor:
                                    total > 0
                                        ? ['#1660d3', '#f59e0b', '#ef4444', '#cbd5e1']
                                        : ['#e2e8f0'],
                                borderWidth: 0,
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        cutout: '70%',
                        plugins: {
                            legend: { display: false },
                        },
                    },
                });
            }
        } catch (err) {
            // Ignore malformed analytics JSON
        }
    }
});
