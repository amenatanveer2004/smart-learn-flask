document.addEventListener('DOMContentLoaded', function () {
    var appRoot = document.getElementById('course-playlist-app');
    if (!appRoot) {
        return;
    }

    var courseId = appRoot.dataset.courseId;
    var bucketSize = 5; // seconds
    var progressCache = {};
    var players = {};

    if (!window.YT && document.querySelector('iframe[src*="youtube.com/embed/"]')) {
        var tag = document.createElement('script');
        tag.src = 'https://www.youtube.com/iframe_api';
        var firstScriptTag = document.getElementsByTagName('script')[0];
        firstScriptTag.parentNode.insertBefore(tag, firstScriptTag);
    }

    function fetchExistingProgress() {
        return fetch('/course/' + courseId + '/progress', { method: 'GET' })
            .then(function (r) { return r.ok ? r.json() : {}; })
            .then(function (data) {
                progressCache = data || {};
                return progressCache;
            })
            .catch(function () {
                progressCache = {};
                return progressCache;
            });
    }

    function initProgressState(videoId) {
        if (!players[videoId].seenBuckets) {
            players[videoId].seenBuckets = new Set();
            players[videoId].dirtyBuckets = new Set();
        }
    }

    function markBucket(videoId, bucketIndex) {
        initProgressState(videoId);
        if (!players[videoId].seenBuckets.has(bucketIndex)) {
            players[videoId].seenBuckets.add(bucketIndex);
            players[videoId].dirtyBuckets.add(bucketIndex);
        }
    }

    function flushProgress(player, videoId) {
        initProgressState(videoId);
        if (!players[videoId].dirtyBuckets.size) {
            return;
        }
        var duration = Math.floor(player.getDuration() || 0);
        var current = Math.floor(player.getCurrentTime() || 0);

        var diff = Array.from(players[videoId].dirtyBuckets);
        players[videoId].dirtyBuckets.clear();

        fetch('/course/' + courseId + '/video/' + videoId + '/progress', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                bucket_size: bucketSize,
                duration_seconds: duration,
                last_position_seconds: current,
                seen_buckets: diff
            })
        }).then(function (r) { return r.ok ? r.json() : null; })
            .then(function (data) {
                // If completed, reload to update watched badges/buttons.
                if (data && data.watched) {
                    window.location.reload();
                }
            })
            .catch(function () { });
    }

    function onPlayerStateChange(event) {
        var player = event.target;
        var iframe = player.getIframe();
        var videoId = iframe.dataset.videoId;
        if (!players[videoId]) {
            players[videoId] = { player: player };
        }
        initProgressState(videoId);

        if (event.data === YT.PlayerState.PLAYING) {
            trackProgress(player, videoId);
        }
        if (event.data === YT.PlayerState.PAUSED || event.data === YT.PlayerState.ENDED) {
            flushProgress(player, videoId);
        }
    }

    function trackProgress(player, videoId) {
        if (player.progressInterval) {
            clearInterval(player.progressInterval);
        }

        player.progressInterval = setInterval(function () {
            if (player.getPlayerState() === YT.PlayerState.PLAYING) {
                var currentTime = player.getCurrentTime();
                var duration = player.getDuration();
                if (!duration) {
                    return;
                }
                var bucketIndex = Math.floor(currentTime / bucketSize);
                markBucket(videoId, bucketIndex);
                // Flush periodically to backend
                flushProgress(player, videoId);
            } else {
                clearInterval(player.progressInterval);
                player.progressInterval = null;
            }
        }, 2000);
    }

    window.onYouTubeIframeAPIReady = function () {
        fetchExistingProgress().then(function () {
            document.querySelectorAll('.video-card iframe[src*="youtube.com/embed/"]').forEach(function (iframe) {
                var videoId = iframe.dataset.videoId;
                var ytPlayer = new YT.Player(iframe, {
                    events: {
                        onStateChange: onPlayerStateChange,
                        onReady: function (e) {
                            // Resume from last position if available
                            var p = progressCache && progressCache[String(videoId)];
                            if (p && p.last_position_seconds && p.duration_seconds) {
                                var pos = Math.min(p.last_position_seconds, Math.max(0, p.duration_seconds - 5));
                                if (pos > 3 && !p.watched) {
                                    try { e.target.seekTo(pos, true); } catch (_) { }
                                }
                            }
                        }
                    }
                });
                players[videoId] = { player: ytPlayer, seenBuckets: new Set(), dirtyBuckets: new Set() };
            });
        });
    };

    document.querySelectorAll('.mark-watched-btn').forEach(function (button) {
        button.addEventListener('click', function () {
            var videoId = button.dataset.videoId;
            fetch('/course/' + courseId + '/video/' + videoId + '/watched', { method: 'POST' })
                .then(function (response) { return response.json(); })
                .then(function (data) {
                    if (data.success) {
                        window.location.reload();
                    }
                });
        });
    });

    window.addEventListener('beforeunload', function () {
        Object.keys(players).forEach(function (videoId) {
            var entry = players[videoId];
            if (entry && entry.player) {
                flushProgress(entry.player, videoId);
            }
        });
    });
});
