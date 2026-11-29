(function () {
  if (window.__jarvisFloatingInit) return;
  window.__jarvisFloatingInit = true;

  var STORAGE_POS = "jarvis.pos.v1";
  var STORAGE_OPEN = "jarvis.open.v1";
  var STORAGE_MIN = "jarvis.min.v1";

  function readJSON(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      if (!raw) return fallback;
      return JSON.parse(raw);
    } catch (e) {
      return fallback;
    }
  }

  function writeJSON(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch (e) {
      // ignore
    }
  }

  function clamp(v, min, max) {
    return Math.max(min, Math.min(max, v));
  }

  function setVar(el, name, value) {
    el.style.setProperty(name, value);
  }

  function addBotMessage(text) {
    if (window.JarvisChat && typeof window.JarvisChat.addBotMessage === "function") {
      window.JarvisChat.addBotMessage(text);
      return;
    }
    var messagesContainer = document.getElementById("chat-messages");
    if (!messagesContainer) return;
    var div = document.createElement("div");
    div.className = "message bot-message";
    var avatar = document.createElement("div");
    avatar.className = "message-avatar";
    avatar.innerHTML = '<i class="fas fa-robot" aria-hidden="true"></i>';

    var content = document.createElement("div");
    content.className = "message-content";
    content.textContent = String(text || "");

    div.appendChild(avatar);
    div.appendChild(content);
    messagesContainer.appendChild(div);
    messagesContainer.scrollTop = messagesContainer.scrollHeight;
  }

  function init() {
    var root = document.getElementById("jarvis-root");
    var button = document.getElementById("jarvis-button");
    var panel = document.getElementById("jarvis-panel");
    var minimizeBtn = document.querySelector("[data-jarvis-minimize]");
    var closeBtn = document.querySelector("[data-jarvis-close]");
    var handle = document.getElementById("jarvis-drag-handle") || button;
    var input = document.getElementById("user-input");

    if (!root || !button || !panel) return;

    var pos = readJSON(STORAGE_POS, null);
    if (!pos || typeof pos.x !== "number" || typeof pos.y !== "number") {
      // Default bottom-right-ish with safe margin.
      pos = { x: Math.max(16, window.innerWidth - 92), y: Math.max(16, window.innerHeight - 92) };
    }
    setVar(root, "--jarvis-x", pos.x + "px");
    setVar(root, "--jarvis-y", pos.y + "px");

    var isOpen = !!readJSON(STORAGE_OPEN, false);
    var isMin = !!readJSON(STORAGE_MIN, false);
    var autoStartOpen = !!(document.body && document.body.dataset && document.body.dataset.jarvisAutostart === "open");

    function openPanel() {
      panel.classList.remove("jv-close");
      panel.classList.add("jv-open");
      panel.setAttribute("aria-hidden", "false");
      root.classList.remove("jv-minimized");
      button.classList.remove("jv-pulse");
      isOpen = true;
      isMin = false;
      writeJSON(STORAGE_OPEN, true);
      writeJSON(STORAGE_MIN, false);
      if (input) {
        window.setTimeout(function () { input.focus(); }, 50);
      }
    }

    function closePanel() {
      panel.classList.remove("jv-open");
      panel.classList.add("jv-close");
      panel.setAttribute("aria-hidden", "true");
      isOpen = false;
      isMin = false;
      writeJSON(STORAGE_OPEN, false);
      writeJSON(STORAGE_MIN, false);
      window.setTimeout(function () {
        panel.classList.remove("jv-close");
      }, 220);
    }

    function minimize() {
      root.classList.add("jv-minimized");
      panel.classList.remove("jv-open");
      panel.setAttribute("aria-hidden", "true");
      isOpen = true;
      isMin = true;
      writeJSON(STORAGE_OPEN, true);
      writeJSON(STORAGE_MIN, true);
    }

    if (isOpen && !isMin) openPanel();
    if (isOpen && isMin) {
      root.classList.add("jv-minimized");
      panel.setAttribute("aria-hidden", "true");
    }
    if (autoStartOpen && (!isOpen || isMin)) {
      openPanel();
    }

    var drag = {
      active: false,
      pointerId: null,
      startX: 0,
      startY: 0,
      baseX: pos.x,
      baseY: pos.y,
      moved: false,
      raf: 0,
      next: { x: pos.x, y: pos.y }
    };

    function commitPos() {
      pos = { x: drag.next.x, y: drag.next.y };
      writeJSON(STORAGE_POS, pos);
    }

    function applyPos() {
      drag.raf = 0;
      setVar(root, "--jarvis-x", drag.next.x + "px");
      setVar(root, "--jarvis-y", drag.next.y + "px");
    }

    function onPointerDown(e) {
      // Don't start dragging when interacting with buttons/inputs inside the header.
      try {
        var t = e.target;
        if (
          (t && t.closest && t.closest(".jarvis-actions")) ||
          (t && t.closest && t.closest("button")) ||
          (t && t.closest && t.closest("input")) ||
          (t && t.closest && t.closest("textarea")) ||
          (t && t.closest && t.closest("select"))
        ) {
          return;
        }
      } catch (_) {}

      drag.active = true;
      drag.pointerId = e.pointerId;
      drag.startX = e.clientX;
      drag.startY = e.clientY;
      drag.baseX = pos.x;
      drag.baseY = pos.y;
      drag.moved = false;
      try { handle.setPointerCapture(e.pointerId); } catch (_) {}
    }

    function onPointerMove(e) {
      if (!drag.active || e.pointerId !== drag.pointerId) return;
      var dx = e.clientX - drag.startX;
      var dy = e.clientY - drag.startY;
      if (!drag.moved && Math.hypot(dx, dy) > 4) drag.moved = true;

      var maxX = Math.max(16, window.innerWidth - 92);
      var maxY = Math.max(16, window.innerHeight - 92);
      drag.next.x = clamp(drag.baseX + dx, 16, maxX);
      drag.next.y = clamp(drag.baseY + dy, 16, maxY);

      if (!drag.raf) drag.raf = window.requestAnimationFrame(applyPos);
    }

    function onPointerUp(e) {
      if (!drag.active || e.pointerId !== drag.pointerId) return;
      drag.active = false;
      drag.pointerId = null;
      if (drag.raf) {
        window.cancelAnimationFrame(drag.raf);
        drag.raf = 0;
      }
      commitPos();
    }

    handle.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", onPointerUp);

    button.addEventListener("click", function () {
      // Don't treat a drag as a click-open.
      if (drag.moved) return;
      if (isOpen && !isMin) {
        closePanel();
      } else {
        openPanel();
      }
    });

    if (minimizeBtn) minimizeBtn.addEventListener("click", minimize);
    if (closeBtn) closeBtn.addEventListener("click", closePanel);

    // Allow any page element to open the assistant without inline JS.
    document.addEventListener("click", function (e) {
      var el = e.target && e.target.closest ? e.target.closest("[data-jarvis-open]") : null;
      if (!el) return;
      e.preventDefault();
      openPanel();
    });

    // Proactive demo message after 8 seconds.
    window.setTimeout(function () {
      addBotMessage("You have pending assignments to complete.");
      if (!isOpen || isMin) {
        button.classList.add("jv-pulse");
      }
    }, 8000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
