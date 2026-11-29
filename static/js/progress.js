document.addEventListener('DOMContentLoaded', function () {
    var chartEl = document.getElementById('overallProgressChart');
    if (!chartEl || typeof Chart === 'undefined') {
        return;
    }

    var raw = chartEl.dataset.progress || '[]';
    var progressData = [];
    try {
        progressData = JSON.parse(raw);
    } catch (err) {
        progressData = [];
    }

    var overallProgress = 0;
    if (progressData.length > 0) {
        overallProgress = progressData.map(function (p) { return p.progress || 0; }).reduce(function (a, b) { return a + b; }, 0) / progressData.length;
    }

    new Chart(chartEl, {
        type: 'doughnut',
        data: {
            labels: ['Completed', 'Remaining'],
            datasets: [{
                data: [overallProgress, 100 - overallProgress],
                backgroundColor: ['#4b6cb7', '#e9ecef'],
                borderWidth: 0
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: '70%',
            plugins: {
                legend: { display: false },
                tooltip: { enabled: false }
            }
        }
    });

    var byCourseEl = document.getElementById('courseProgressChart');
    if (!byCourseEl) {
        return;
    }

    var labels = progressData.map(function (p) { return p.course_title || 'Course'; });
    var values = progressData.map(function (p) { return Number(p.progress || 0); });

    new Chart(byCourseEl, {
        type: 'bar',
        data: {
            labels: labels,
            datasets: [{
                label: 'Progress (%)',
                data: values,
                backgroundColor: 'rgba(102, 126, 234, 0.85)',
                borderRadius: 10,
                borderSkipped: false
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                y: {
                    beginAtZero: true,
                    max: 100,
                    ticks: { callback: function (v) { return v + '%'; } }
                },
                x: {
                    ticks: { maxRotation: 0, autoSkip: true }
                }
            },
            plugins: {
                legend: { display: false },
                tooltip: {
                    callbacks: {
                        label: function (ctx) {
                            return (ctx.parsed && typeof ctx.parsed.y === 'number' ? ctx.parsed.y : 0) + '%';
                        }
                    }
                }
            }
        }
    });
});
