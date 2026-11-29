document.addEventListener('DOMContentLoaded', function () {
    if (typeof Chart === 'undefined') {
        return;
    }

    var userRoleCanvas = document.getElementById('userRoleChart');
    if (userRoleCanvas) {
        new Chart(userRoleCanvas.getContext('2d'), {
            type: 'doughnut',
            data: {
                labels: ['Students', 'Instructors', 'Admins'],
                datasets: [{
                    label: 'User Roles',
                    data: [
                        parseInt(userRoleCanvas.dataset.student || '0', 10),
                        parseInt(userRoleCanvas.dataset.instructor || '0', 10),
                        parseInt(userRoleCanvas.dataset.admin || '0', 10)
                    ],
                    backgroundColor: ['#667eea', '#764ba2', '#f093fb'],
                    borderWidth: 0
                }]
            },
            options: {
                responsive: true,
                plugins: {
                    legend: {
                        position: 'bottom',
                        labels: {
                            padding: 20,
                            usePointStyle: true
                        }
                    }
                }
            }
        });
    }

    var metricsCanvas = document.getElementById('platformMetricsChart');
    if (metricsCanvas) {
        new Chart(metricsCanvas.getContext('2d'), {
            type: 'bar',
            data: {
                labels: ['Total Courses', 'Total Assignments'],
                datasets: [{
                    label: 'Counts',
                    data: [
                        parseInt(metricsCanvas.dataset.courses || '0', 10),
                        parseInt(metricsCanvas.dataset.assignments || '0', 10)
                    ],
                    backgroundColor: ['#667eea', '#764ba2'],
                    borderRadius: 5,
                    borderSkipped: false
                }]
            },
            options: {
                responsive: true,
                scales: {
                    y: { beginAtZero: true, grid: { display: false } },
                    x: { grid: { display: false } }
                },
                plugins: { legend: { display: false } }
            }
        });
    }
});