(() => {
  "use strict";

  const state = {
    records: [],
    summary: "",
    insights: [],
    thinEvidenceAreas: [],
    chatHistory: [],
    challengeTarget: null,
    challengeTriggerIndex: null,
    storyMarkdown: "",
    storyTitle: "Year in Review",
    agent: "",
    generation: 0,
  };

  const SESSION_KEY = "year-in-review-session-v1";

  const el = (id) => document.getElementById(id);
  const CLASSES = {
    recordPrivateButton:
      "shrink-0 inline-flex min-h-10 items-center justify-center px-3 py-1.5 rounded-lg text-xs font-semibold bg-rose-600 hover:bg-rose-700 text-white",
    recordPublicButton:
      "shrink-0 inline-flex min-h-10 items-center justify-center px-3 py-1.5 rounded-lg text-xs font-semibold bg-orange-50 hover:bg-orange-100 text-orange-900 border border-orange-200",
    insightPrivateButton:
      "inline-flex min-h-10 items-center justify-center px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold",
    insightPublicButton:
      "inline-flex min-h-10 items-center justify-center px-3 py-1.5 rounded-lg bg-orange-50 hover:bg-orange-100 text-orange-900 text-xs font-semibold",
  };
  const prefersReducedMotion = Boolean(
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
  const motionBehavior = () => (prefersReducedMotion ? "auto" : "smooth");

  let announceTimer = 0;

  function announce(message) {
    const node = el("sr-announcer");
    if (!node) return;
    window.clearTimeout(announceTimer);
    node.textContent = "";
    announceTimer = window.setTimeout(() => {
      node.textContent = message;
    }, 50);
  }

  function errorMessage(err) {
    return err instanceof Error && err.message
      ? err.message
      : "Something went wrong. Please try again.";
  }

  function showStatus(message, type = "info", loading = false) {
    const banner = el("status-banner");
    const spinner = el("status-spinner");
    const messageNode = el("status-message");
    if (!banner || !spinner || !messageNode) return;

    const base =
      "rounded-xl px-4 py-3 text-sm font-medium border flex flex-wrap items-center justify-between gap-3";
    if (type === "error") {
      banner.className = `${base} bg-rose-50 border-rose-300 text-rose-900`;
    } else if (type === "success") {
      banner.className = `${base} bg-emerald-50 border-emerald-300 text-emerald-900`;
    } else {
      banner.className = `${base} bg-orange-50 border-orange-300 text-orange-900`;
    }

    messageNode.setAttribute("role", type === "error" ? "alert" : "status");
    messageNode.setAttribute("aria-live", type === "error" ? "assertive" : "polite");
    messageNode.textContent = message;
    spinner.classList.toggle("hidden", !loading);
    banner.classList.remove("hidden");
  }

  function hideStatus() {
    const banner = el("status-banner");
    if (banner) banner.classList.add("hidden");
  }

  function setBusy(button, busy, busyLabel = "") {
    if (!button) return;
    if (busy) {
      if (!button.dataset.originalText) {
        button.dataset.originalText = button.textContent;
      }
      button.textContent = busyLabel;
      button.disabled = true;
      button.setAttribute("aria-busy", "true");
    } else {
      if (button.dataset.originalText) {
        button.textContent = button.dataset.originalText;
        delete button.dataset.originalText;
      }
      button.disabled = false;
      button.removeAttribute("aria-busy");
    }
  }

  function setSectionBusy(sectionId, busy) {
    const section = el(sectionId);
    if (section) section.setAttribute("aria-busy", String(Boolean(busy)));
  }

  function focusAndScroll(element, block = "start") {
    if (!element) return;
    element.focus({ preventScroll: true });

    const feed = el("conversation-feed");
    if (feed && feed.contains(element) && feed.scrollHeight > feed.clientHeight + 1) {
      // Scroll the chat feed itself so the outer app shell never jumps.
      const feedRect = feed.getBoundingClientRect();
      const elementRect = element.getBoundingClientRect();
      const offset =
        block === "center"
          ? (feedRect.height - elementRect.height) / 2
          : 16;
      const top = feed.scrollTop + elementRect.top - feedRect.top - offset;
      feed.scrollTo({ top: Math.max(0, top), behavior: motionBehavior() });
      return;
    }

    if (typeof element.scrollIntoView === "function") {
      element.scrollIntoView({ behavior: motionBehavior(), block });
    }
  }

  async function requestJson(url, options) {
    let response;
    try {
      response = await fetch(url, options);
    } catch (_err) {
      throw new Error("Network error. Check your connection and try again.");
    }

    let data = null;
    try {
      data = await response.json();
    } catch (_err) {
      data = null;
    }

    if (!response.ok) {
      const message =
        data && typeof data.error === "string" && data.error
          ? data.error
          : `Request failed (${response.status}). Please try again.`;
      throw new Error(message);
    }
    if (!data || typeof data !== "object") {
      throw new Error("The server returned an unexpected response. Please try again.");
    }
    return data;
  }

  function uniqueId(baseId, used) {
    const base = String(baseId || "REC").trim() || "REC";
    let candidate = base;
    let suffix = 2;
    while (used.has(candidate.toLowerCase())) {
      candidate = `${base}-${suffix}`;
      suffix += 1;
    }
    used.add(candidate.toLowerCase());
    return candidate;
  }

  function updateCounts() {
    const total = state.records.length;
    const privateCount = state.records.filter((record) => Boolean(record.private)).length;
    const publicCount = total - privateCount;
    el("badge-total").textContent = `${total} total record${total === 1 ? "" : "s"}`;
    el("badge-public").textContent = `${publicCount} public`;
    el("badge-private").textContent = `${privateCount} private`;
  }

  function saveSession() {
    try {
      window.sessionStorage.setItem(
        SESSION_KEY,
        JSON.stringify({
          version: 1,
          records: state.records,
          summary: state.summary,
          insights: state.insights,
          thinEvidenceAreas: state.thinEvidenceAreas,
          chatHistory: state.chatHistory,
          agent: state.agent,
        })
      );
    } catch (_error) {
      // Storage can be unavailable or full; the app still works in memory.
    }
  }

  function restoreSession() {
    try {
      const raw = window.sessionStorage.getItem(SESSION_KEY);
      if (!raw) return false;
      const snapshot = JSON.parse(raw);
      if (!snapshot || snapshot.version !== 1) return false;
      state.records = Array.isArray(snapshot.records) ? snapshot.records : [];
      state.summary = typeof snapshot.summary === "string" ? snapshot.summary : "";
      state.insights = Array.isArray(snapshot.insights) ? snapshot.insights : [];
      state.thinEvidenceAreas = Array.isArray(snapshot.thinEvidenceAreas)
        ? snapshot.thinEvidenceAreas
        : [];
      state.chatHistory = Array.isArray(snapshot.chatHistory) ? snapshot.chatHistory : [];
      state.agent = typeof snapshot.agent === "string" ? snapshot.agent : "";
      return true;
    } catch (_error) {
      return false;
    }
  }

  window.YRA = {
    state, el, CLASSES, announce, errorMessage, showStatus, hideStatus,
    setBusy, setSectionBusy, focusAndScroll, requestJson, uniqueId, updateCounts,
    saveSession, restoreSession,
  };
})();
