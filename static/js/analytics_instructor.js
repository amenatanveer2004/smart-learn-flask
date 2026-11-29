document.addEventListener('DOMContentLoaded', function () {
    var gradeCanvas = document.getElementById('gradeChart');
    if (!gradeCanvas || typeof Chart === 'undefined') {
        return;
    }

    var css = getComputedStyle(document.documentElement);
    var info = (css.getPropertyValue('--info') || '#0284c7').trim();
    var warn = (css.getPropertyValue('--warning') || '#f59e0b').trim();
    var orange = '#f97316';
    var danger = (css.getPropertyValue('--danger') || '#dc2626').trim();

    var data = {
        A: Number(gradeCanvas.dataset.a || 0),
        B: Number(gradeCanvas.dataset.b || 0),
        C: Number(gradeCanvas.dataset.c || 0),
        D: Number(gradeCanvas.dataset.d || 0),
        F: Number(gradeCanvas.dataset.f || 0)
    };

    new Chart(gradeCanvas, {
        type: 'bar',
        data: {
            labels: ['A', 'B', 'C', 'D', 'F'],
            datasets: [{
                label: 'Students',
                data: [data.A, data.B, data.C, data.D, data.F],
                backgroundColor: ['#16a34a', info, warn, orange, danger],
                borderRadius: 10,
                borderSkipped: false
            }]
        },
        options: {
            responsive: true,
            plugins: {
                legend: { display: false },
                tooltip: {
                    callbacks: {
                        label: function (ctx) {
                            var v = Number(ctx.raw || 0);
                            return v === 1 ? '1 student' : (v + ' students');
                        }
                    }
                }
            },
            scales: {
                x: {
                    grid: { display: false },
                    ticks: { color: '#64748b', font: { weight: '700' } }
                },
                y: {
                    beginAtZero: true,
                    ticks: { precision: 0, color: '#64748b' },
                    grid: { color: 'rgba(148, 163, 184, 0.25)' }
                }
            }
        }
    });
});
