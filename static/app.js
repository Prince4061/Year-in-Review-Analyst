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
    generation: 0,
  };

  const el = (id) => document.getElementById(id);
  const CLASSES = {
    recordPrivateButton:
      "shrink-0 inline-flex min-h-10 items-center justify-center px-3 py-1.5 rounded-lg text-xs font-semibold bg-rose-600 hover:bg-rose-700 text-white",
    recordPublicButton:
      "shrink-0 inline-flex min-h-10 items-center justify-center px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 hover:bg-slate-200 text-slate-800 border border-slate-300",
    insightPrivateButton:
      "inline-flex min-h-10 items-center justify-center px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold",
    insightPublicButton:
      "inline-flex min-h-10 items-center justify-center px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold",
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
      banner.className = `${base} bg-indigo-50 border-indigo-300 text-indigo-900`;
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

  function emptyRecordsMessage() {
    const empty = document.createElement("p");
    empty.id = "records-empty";
    empty.setAttribute("role", "listitem");
    empty.className = "p-6 text-sm text-slate-500 text-center";
    empty.textContent = "No records loaded yet. Click 'Load Sample Year Data' for an instant demo.";
    return empty;
  }

  function makePrivateTag() {
    const privateTag = document.createElement("span");
    privateTag.className = "px-2 py-0.5 rounded-full bg-rose-200 text-rose-900 font-semibold";
    privateTag.dataset.privateTag = "true";
    privateTag.textContent = "Private";
    return privateTag;
  }

  // XSS-safe record rendering: createElement + textContent, never raw HTML insertion.
  function renderRecords() {
    const container = el("records-container");
    container.textContent = "";
    updateCounts();

    if (!state.records.length) {
      container.appendChild(emptyRecordsMessage());
      return;
    }

    const fragment = document.createDocumentFragment();

    state.records.forEach((rec, index) => {
      const row = document.createElement("div");
      row.className =
        "p-3.5 flex flex-col sm:flex-row sm:items-start justify-between gap-3 " +
        (rec.private ? "bg-rose-50/70" : "bg-white");
      row.setAttribute("role", "listitem");

      const body = document.createElement("div");
      body.className = "space-y-1 flex-1 min-w-0";

      const meta = document.createElement("div");
      meta.className = "flex flex-wrap items-center gap-2 text-xs";
      meta.dataset.recordMeta = "true";

      const idBadge = document.createElement("span");
      idBadge.className = "font-mono font-bold px-2 py-0.5 rounded bg-slate-100 text-slate-800";
      idBadge.textContent = rec.id;

      const srcBadge = document.createElement("span");
      srcBadge.className = "text-slate-600 font-medium";
      srcBadge.textContent = rec.source;

      meta.appendChild(idBadge);
      meta.appendChild(srcBadge);
      if (rec.private) meta.appendChild(makePrivateTag());

      const content = document.createElement("p");
      content.className = "text-sm text-slate-800 break-words leading-snug";
      content.textContent = rec.content;

      body.appendChild(meta);
      body.appendChild(content);

      const toggleBtn = document.createElement("button");
      toggleBtn.type = "button";
      toggleBtn.className = rec.private
        ? CLASSES.recordPrivateButton
        : CLASSES.recordPublicButton;
      toggleBtn.setAttribute("aria-pressed", String(Boolean(rec.private)));
      toggleBtn.setAttribute("aria-label", `Private: ${rec.id}`);
      toggleBtn.textContent = rec.private ? "Private ✓" : "Mark as Private";
      toggleBtn.addEventListener("click", () => {
        // Update only this row: no full-list DOM rebuild and focus stays put.
        const record = state.records[index];
        record.private = !record.private;
        const isPrivate = record.private;

        row.classList.toggle("bg-rose-50/70", isPrivate);
        row.classList.toggle("bg-white", !isPrivate);
        const existingTag = meta.querySelector("[data-private-tag]");
        if (isPrivate && !existingTag) {
          meta.appendChild(makePrivateTag());
        } else if (!isPrivate && existingTag) {
          existingTag.remove();
        }
        toggleBtn.className = isPrivate
          ? CLASSES.recordPrivateButton
          : CLASSES.recordPublicButton;
        toggleBtn.setAttribute("aria-pressed", String(isPrivate));
        toggleBtn.textContent = isPrivate ? "Private ✓" : "Mark as Private";
        updateCounts();
        announce(
          isPrivate
            ? `${record.id} is now private and excluded from the shareable story.`
            : `${record.id} is now public and eligible for the shareable story.`
        );
      });

      row.appendChild(body);
      row.appendChild(toggleBtn);
      fragment.appendChild(row);
    });

    container.appendChild(fragment);
  }

  function confidenceClasses(level) {
    if (level === "High") return "bg-emerald-100 text-emerald-900 border-emerald-300";
    if (level === "Medium") return "bg-indigo-100 text-indigo-900 border-indigo-300";
    return "bg-amber-100 text-amber-900 border-amber-300";
  }

  function renderAnalysis() {
    const empty = el("analysis-empty");
    const content = el("analysis-content");
    if (!state.summary && !state.insights.length) {
      empty.classList.remove("hidden");
      content.classList.add("hidden");
      return;
    }

    empty.classList.add("hidden");
    content.classList.remove("hidden");
    el("analysis-summary").textContent = state.summary;

    const thinBox = el("thin-evidence-box");
    const thinList = el("thin-evidence-list");
    thinList.textContent = "";
    if (state.thinEvidenceAreas.length) {
      state.thinEvidenceAreas.forEach((item) => {
        const li = document.createElement("li");
        li.textContent = item;
        thinList.appendChild(li);
      });
      thinBox.classList.remove("hidden");
    } else {
      thinBox.classList.add("hidden");
    }

    const grid = el("insights-grid");
    grid.textContent = "";

    state.insights.forEach((ins, idx) => {
      const insightId = ins.id || `INS-${idx + 1}`;
      const card = document.createElement("article");
      card.className =
        "rounded-xl border p-4 flex flex-col gap-3 " +
        (ins.private ? "bg-rose-50/60 border-rose-300" : "bg-white border-slate-200");
      card.dataset.insightIndex = String(idx);
      card.setAttribute("aria-labelledby", `insight-title-${idx}`);

      const top = document.createElement("div");
      top.className = "flex flex-wrap items-center justify-between gap-2";

      const leftBadges = document.createElement("div");
      leftBadges.className = "flex flex-wrap items-center gap-1.5";

      const category = document.createElement("span");
      category.className = "text-xs font-bold px-2 py-0.5 rounded bg-slate-900 text-white";
      category.textContent = ins.category || "Insight";

      const confidence = document.createElement("span");
      confidence.className = `text-xs font-semibold px-2 py-0.5 rounded border ${confidenceClasses(ins.confidence)}`;
      confidence.textContent = `Confidence: ${ins.confidence || "Medium"}`;

      leftBadges.appendChild(category);
      leftBadges.appendChild(confidence);

      const idLabel = document.createElement("span");
      idLabel.className = "text-xs font-mono text-slate-500";
      idLabel.textContent = insightId;

      top.appendChild(leftBadges);
      top.appendChild(idLabel);

      const title = document.createElement("h3");
      title.id = `insight-title-${idx}`;
      title.className = "text-base font-bold text-slate-900";
      title.textContent = ins.title;

      const finding = document.createElement("p");
      finding.className = "text-sm text-slate-700 leading-relaxed";
      finding.textContent = ins.finding;

      const evWrap = document.createElement("div");
      evWrap.className = "rounded-lg bg-slate-50 border border-slate-200 p-3 space-y-1";
      const evTitle = document.createElement("p");
      evTitle.className = "text-xs font-bold uppercase tracking-wide text-slate-600";
      evTitle.textContent = "Evidence Citations";
      evWrap.appendChild(evTitle);

      const evList = document.createElement("ul");
      evList.className = "list-disc pl-4 space-y-1 text-xs text-slate-700";
      (ins.evidence || []).forEach((evidence) => {
        const li = document.createElement("li");
        li.textContent = evidence;
        evList.appendChild(li);
      });
      if (!(ins.evidence || []).length) {
        const li = document.createElement("li");
        li.textContent = "No direct citations provided (thin evidence).";
        evList.appendChild(li);
      }
      evWrap.appendChild(evList);

      const note = document.createElement("p");
      note.className = "text-xs italic text-slate-600";
      note.textContent = `Evidence note: ${ins.evidence_note || "None provided."}`;

      const actions = document.createElement("div");
      actions.className = "mt-auto pt-2 flex flex-wrap gap-2 border-t border-slate-100";

      const challengeBtn = document.createElement("button");
      challengeBtn.type = "button";
      challengeBtn.className =
        "inline-flex min-h-10 items-center justify-center px-3 py-1.5 rounded-lg bg-purple-100 hover:bg-purple-200 text-purple-900 text-xs font-semibold";
      challengeBtn.setAttribute("data-action", "challenge");
      challengeBtn.setAttribute(
        "aria-label",
        `Challenge or reshape insight: ${ins.title || insightId}`
      );
      challengeBtn.textContent = "Challenge / Reshape";
      challengeBtn.addEventListener("click", () => {
        state.challengeTarget = ins;
        state.challengeTriggerIndex = idx;
        el("challenge-target-text").textContent = `${insightId}: ${ins.title}`;
        el("challenge-target-banner").classList.remove("hidden");
        const input = el("chat-input");
        input.setAttribute("aria-describedby", "challenge-target-text chat-help");
        focusAndScroll(input, "center");
      });

      const privacyBtn = document.createElement("button");
      privacyBtn.type = "button";
      privacyBtn.setAttribute("data-action", "privacy");
      privacyBtn.setAttribute("aria-pressed", String(Boolean(ins.private)));
      privacyBtn.setAttribute("aria-label", `Private: ${insightId}`);
      privacyBtn.className = ins.private
        ? CLASSES.insightPrivateButton
        : CLASSES.insightPublicButton;
      privacyBtn.textContent = ins.private ? "Private Insight ✓" : "Mark Private";
      privacyBtn.addEventListener("click", () => {
        // Toggle this card in place instead of rebuilding every insight.
        const insight = state.insights[idx];
        insight.private = !insight.private;
        const isPrivate = insight.private;

        card.classList.toggle("bg-rose-50/60", isPrivate);
        card.classList.toggle("border-rose-300", isPrivate);
        card.classList.toggle("bg-white", !isPrivate);
        card.classList.toggle("border-slate-200", !isPrivate);
        privacyBtn.className = isPrivate
          ? CLASSES.insightPrivateButton
          : CLASSES.insightPublicButton;
        privacyBtn.setAttribute("aria-pressed", String(isPrivate));
        privacyBtn.textContent = isPrivate ? "Private Insight ✓" : "Mark Private";
        announce(
          isPrivate
            ? `Insight ${insightId} is now private and excluded from the shareable story.`
            : `Insight ${insightId} is now public and eligible for the shareable story.`
        );
      });

      actions.appendChild(challengeBtn);
      actions.appendChild(privacyBtn);

      card.appendChild(top);
      card.appendChild(title);
      card.appendChild(finding);
      card.appendChild(evWrap);
      card.appendChild(note);
      card.appendChild(actions);
      grid.appendChild(card);
    });
  }

  function appendChatBubble(role, text, citations = [], confidence = "") {
    const log = el("chat-log");
    const empty = el("chat-empty");
    if (empty) empty.remove();

    const bubble = document.createElement("div");
    bubble.className =
      role === "user"
        ? "ml-auto max-w-2xl rounded-xl bg-slate-900 text-white px-4 py-3 text-sm"
        : "mr-auto max-w-2xl rounded-xl bg-white border border-slate-200 text-slate-900 px-4 py-3 text-sm space-y-2";

    const label = document.createElement("p");
    label.className =
      role === "user"
        ? "text-[11px] font-bold uppercase tracking-wide text-slate-300 mb-1"
        : "text-[11px] font-bold uppercase tracking-wide text-indigo-700 mb-1";
    label.textContent =
      role === "user"
        ? "You"
        : `challenge-coach${confidence ? ` • ${confidence} confidence` : ""}`;

    const body = document.createElement("p");
    body.className = "whitespace-pre-wrap leading-relaxed";
    body.textContent = text;

    bubble.appendChild(label);
    bubble.appendChild(body);

    if (citations.length) {
      const citation = document.createElement("p");
      citation.className = "text-xs text-slate-500 border-t border-slate-100 pt-2";
      citation.textContent = `Citations: ${citations.join(" | ")}`;
      bubble.appendChild(citation);
    }

    log.appendChild(bubble);
    log.scrollTop = log.scrollHeight;
  }

  function resetChat() {
    const log = el("chat-log");
    log.textContent = "";
    const empty = document.createElement("p");
    empty.id = "chat-empty";
    empty.className = "text-sm text-slate-500 text-center py-6";
    empty.textContent =
      "Try asking: \"Which months drained me most, and why?\" or \"Where am I fooling myself based on the logs?\"";
    log.appendChild(empty);

    state.challengeTarget = null;
    state.challengeTriggerIndex = null;
    el("challenge-target-banner").classList.add("hidden");
    el("chat-input").value = "";
    el("chat-input").setAttribute("aria-describedby", "chat-help");
  }

  function resetExport() {
    state.storyMarkdown = "";
    state.storyTitle = "Year in Review";
    el("export-content").classList.add("hidden");
    el("export-empty").classList.remove("hidden");
    el("privacy-confirmation").classList.add("hidden");
    el("privacy-confirmation").textContent = "";
    el("plan-theme").textContent = "";
    el("plan-stop").textContent = "";
    el("plan-keep").textContent = "";
    el("plan-quarters").textContent = "";
    el("story-title").textContent = "";
    el("story-markdown").value = "";
  }

  function resetDerivedOutputs() {
    state.generation += 1;
    state.summary = "";
    state.insights = [];
    state.thinEvidenceAreas = [];
    state.chatHistory = [];
    el("analysis-agent-badge").textContent = "";
    el("analysis-agent-badge").classList.add("hidden");
    renderAnalysis();
    resetChat();
    resetExport();
  }

  function updateAgentBadge(agent) {
    const badge = el("analysis-agent-badge");
    badge.textContent = agent || "orchestrator -> evidence-analyst";
    badge.classList.remove("hidden");
  }

  function renderPlan(plan) {
    const safePlan = plan && typeof plan === "object" ? plan : {};
    el("plan-theme").textContent = safePlan.theme || "Focused & Sustainable Growth";

    const stopList = el("plan-stop");
    stopList.textContent = "";
    (Array.isArray(safePlan.stop_doing) ? safePlan.stop_doing : []).forEach((item) => {
      const li = document.createElement("li");
      li.textContent = item;
      stopList.appendChild(li);
    });

    const keepList = el("plan-keep");
    keepList.textContent = "";
    (Array.isArray(safePlan.keep_doing) ? safePlan.keep_doing : []).forEach((item) => {
      const li = document.createElement("li");
      li.textContent = item;
      keepList.appendChild(li);
    });

    const quarterWrap = el("plan-quarters");
    quarterWrap.textContent = "";
    (Array.isArray(safePlan.quarters) ? safePlan.quarters : []).forEach((quarter) => {
      const box = document.createElement("div");
      box.className = "rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5";

      const head = document.createElement("p");
      head.className = "text-xs font-bold text-slate-900";
      head.textContent = `${quarter.quarter}: ${quarter.focus}`;

      const body = document.createElement("p");
      body.className = "text-xs sm:text-sm text-slate-700 mt-0.5";
      body.textContent = quarter.milestone;

      box.appendChild(head);
      box.appendChild(body);
      quarterWrap.appendChild(box);
    });
  }

  function slugify(value) {
    const slug = String(value || "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 60);
    return slug || "year-in-review-story";
  }

  function legacyCopyStory() {
    const textarea = el("story-markdown");
    if (!textarea) return false;
    textarea.focus();
    textarea.select();
    try {
      return Boolean(document.execCommand && document.execCommand("copy"));
    } catch (_err) {
      return false;
    }
  }

  async function copyStory() {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      try {
        await navigator.clipboard.writeText(state.storyMarkdown);
        return true;
      } catch (_err) {
        // Permission or focus restrictions can reject the modern API; try the
        // selection-based fallback before reporting a failure to the user.
      }
    }
    return legacyCopyStory();
  }

  // ---------- Event handlers ----------

  el("status-close").addEventListener("click", hideStatus);

  el("btn-load-sample").addEventListener("click", async () => {
    const button = el("btn-load-sample");
    const token = state.generation;
    try {
      setBusy(button, true, "Loading sample...");
      setSectionBusy("step-ingest", true);
      showStatus("Loading sample year dataset...", "info", true);
      const data = await requestJson("/api/sample");
      if (token !== state.generation) return;

      state.records = Array.isArray(data.records) ? data.records : [];
      resetDerivedOutputs();
      renderRecords();
      const privateCount = state.records.filter((record) => record.private).length;
      showStatus(
        `Loaded ${state.records.length} sample records (${privateCount} private items included).`,
        "success"
      );
    } catch (err) {
      if (token === state.generation) {
        showStatus(errorMessage(err), "error");
      }
    } finally {
      setBusy(button, false);
      setSectionBusy("step-ingest", false);
    }
  });

  el("btn-clear-records").addEventListener("click", () => {
    state.records = [];
    resetDerivedOutputs();
    renderRecords();
    el("file-input").value = "";
    el("paste-input").value = "";
    hideStatus();
    showStatus("Cleared all records, insights, chat, and export data.", "info");
  });

  el("parse-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const button = el("btn-parse");
    const fileInput = el("file-input");
    const pasted = el("paste-input").value.trim();
    const formData = new FormData();

    for (const file of fileInput.files) {
      formData.append("files", file);
    }
    if (pasted) formData.append("pasted_text", pasted);

    if (!fileInput.files.length && !pasted) {
      showStatus("Please select a file or paste some notes first.", "error");
      return;
    }

    const token = state.generation;
    try {
      setBusy(button, true, "Parsing...");
      setSectionBusy("step-ingest", true);
      showStatus("Parsing and normalizing records...", "info", true);
      const data = await requestJson("/api/parse", { method: "POST", body: formData });
      if (token !== state.generation) return;

      const incoming = Array.isArray(data.records) ? data.records : [];
      const used = new Set(state.records.map((record) => String(record.id).toLowerCase()));
      const normalized = incoming.map((record, index) => ({
        ...record,
        id: uniqueId(
          record.id || `REC-${String(state.records.length + index + 1).padStart(3, "0")}`,
          used
        ),
      }));

      state.records.push(...normalized);
      resetDerivedOutputs();
      renderRecords();
      fileInput.value = "";
      el("paste-input").value = "";

      const warnings = Array.isArray(data.warnings) ? data.warnings : [];
      const suffix = warnings.length ? ` ${warnings.join(" ")}` : "";
      const message =
        `Added ${normalized.length} normalized record${normalized.length === 1 ? "" : "s"}.` +
        " Analysis was reset; run Run Analysis to refresh insights." +
        suffix;
      showStatus(message, warnings.length ? "info" : "success");
    } catch (err) {
      if (token === state.generation) {
        showStatus(errorMessage(err), "error");
      }
    } finally {
      setBusy(button, false);
      setSectionBusy("step-ingest", false);
    }
  });

  el("btn-analyze").addEventListener("click", async () => {
    if (!state.records.length) {
      showStatus("Load or parse records before running analysis.", "error");
      return;
    }

    const button = el("btn-analyze");
    const token = state.generation;
    try {
      setBusy(button, true, "Running analysis...");
      setSectionBusy("step-analysis", true);
      showStatus(
        "Orchestrator -> evidence-analyst is analyzing your records... (typically 3–8 seconds)",
        "info",
        true
      );
      const data = await requestJson("/api/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ records: state.records }),
      });
      if (token !== state.generation) return;

      state.summary = data.summary || "";
      state.insights = (Array.isArray(data.insights) ? data.insights : []).map((insight) => ({
        ...insight,
        private: Boolean(insight.private),
      }));
      state.thinEvidenceAreas = Array.isArray(data.thin_evidence_areas)
        ? data.thin_evidence_areas
        : [];

      updateAgentBadge(data.agent);
      renderAnalysis();
      focusAndScroll(el("heading-analysis"));
      showStatus(
        data.truncated
          ? "Analysis complete using the first part of your records (prompt budget reached)."
          : `Analysis complete: ${state.insights.length} evidence-backed insights extracted.`,
        data.truncated ? "info" : "success"
      );
    } catch (err) {
      if (token === state.generation) {
        showStatus(errorMessage(err), "error");
      }
    } finally {
      setBusy(button, false);
      setSectionBusy("step-analysis", false);
    }
  });

  el("btn-cancel-challenge").addEventListener("click", () => {
    const triggerIndex = state.challengeTriggerIndex;
    state.challengeTarget = null;
    state.challengeTriggerIndex = null;
    el("challenge-target-banner").classList.add("hidden");
    el("chat-input").setAttribute("aria-describedby", "chat-help");
    if (Number.isInteger(triggerIndex)) {
      const card = el("insights-grid").querySelector(
        `article[data-insight-index="${triggerIndex}"]`
      );
      const trigger = card ? card.querySelector("button[data-action='challenge']") : null;
      if (trigger) trigger.focus({ preventScroll: true });
    }
  });

  el("chat-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = el("chat-input");
    const question = input.value.trim();
    if (!question) return;
    if (question.length > 2000) {
      showStatus("Questions can be at most 2000 characters.", "error");
      return;
    }
    if (!state.records.length) {
      showStatus("Load your year records before asking questions.", "error");
      return;
    }

    const button = el("btn-chat-send");
    const token = state.generation;
    appendChatBubble(
      "user",
      state.challengeTarget ? `[Challenge ${state.challengeTarget.id}] ${question}` : question
    );
    input.value = "";

    try {
      setBusy(button, true, "Thinking...");
      setSectionBusy("step-chat", true);
      showStatus("Orchestrator -> challenge-coach is grounding your question in the records...", "info", true);
      const data = await requestJson("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          records: state.records,
          insights: state.insights,
          question,
          target_insight: state.challengeTarget,
          history: state.chatHistory.slice(-8),
        }),
      });
      if (token !== state.generation) return;

      appendChatBubble("assistant", data.answer || "", data.citations || [], data.confidence || "");
      state.chatHistory.push({ role: "user", content: question });
      state.chatHistory.push({ role: "assistant", content: data.answer || "" });
      if (state.chatHistory.length > 20) {
        state.chatHistory = state.chatHistory.slice(-20);
      }

      let reshaped = false;
      if (data.updated_insight && state.challengeTarget) {
        const targetId = state.challengeTarget.id;
        const index = state.insights.findIndex((insight) => insight.id === targetId);
        if (index !== -1) {
          state.insights[index] = {
            ...data.updated_insight,
            id: targetId,
            private: Boolean(state.insights[index].private),
          };
          renderAnalysis();
          reshaped = true;
        }
        state.challengeTarget = null;
        state.challengeTriggerIndex = null;
        el("challenge-target-banner").classList.add("hidden");
        input.setAttribute("aria-describedby", "chat-help");
      }

      if (reshaped) {
        showStatus(`Insight ${data.updated_insight.id} reshaped with your updated context.`, "success");
      } else {
        hideStatus();
      }
    } catch (err) {
      if (token === state.generation) {
        showStatus(errorMessage(err), "error");
      }
    } finally {
      setBusy(button, false);
      setSectionBusy("step-chat", false);
      if (token === state.generation) {
        input.focus({ preventScroll: true });
      }
    }
  });

  el("btn-export").addEventListener("click", async () => {
    if (!state.records.length) {
      showStatus("Load records before generating the plan and story.", "error");
      return;
    }

    const button = el("btn-export");
    const token = state.generation;
    try {
      setBusy(button, true, "Writing plan & story...");
      setSectionBusy("step-export", true);
      showStatus(
        "Filtering private entries and running plan + story generation in parallel...",
        "info",
        true
      );
      const data = await requestJson("/api/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          records: state.records,
          insights: state.insights,
          summary: state.summary,
        }),
      });
      if (token !== state.generation) return;

      const privacy = data.privacy && typeof data.privacy === "object" ? data.privacy : {};
      const excluded = Number(privacy.total_excluded) || 0;
      const confirmation = el("privacy-confirmation");
      confirmation.textContent =
        `${excluded} private item${excluded === 1 ? "" : "s"} excluded from the shareable story` +
        ` (${Number(privacy.public_records_used) || 0} public records and ` +
        `${Number(privacy.public_insights_used) || 0} public insights used).`;
      confirmation.classList.remove("hidden");

      renderPlan(data.plan);

      const story = data.story && typeof data.story === "object" ? data.story : {};
      state.storyTitle = story.title || "Year in Review";
      state.storyMarkdown = story.markdown || "";
      el("story-title").textContent = state.storyTitle;
      el("story-markdown").value = state.storyMarkdown;

      el("export-empty").classList.add("hidden");
      el("export-content").classList.remove("hidden");
      focusAndScroll(el("heading-export"));
      showStatus("Next-Year Plan and privacy-filtered Shareable Story generated.", "success");
    } catch (err) {
      if (token === state.generation) {
        showStatus(errorMessage(err), "error");
      }
    } finally {
      setBusy(button, false);
      setSectionBusy("step-export", false);
    }
  });

  el("btn-copy-story").addEventListener("click", async () => {
    if (!state.storyMarkdown) return;
    const button = el("btn-copy-story");
    const copied = await copyStory();
    if (copied) {
      button.focus({ preventScroll: true });
      announce("Shareable story copied to clipboard.");
      showStatus("Shareable Markdown story copied to clipboard.", "success");
    } else {
      showStatus("Copy failed — please select the story text and copy it manually.", "error");
    }
  });

  el("btn-download-story").addEventListener("click", () => {
    if (!state.storyMarkdown) return;
    const blob = new Blob([state.storyMarkdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${slugify(state.storyTitle)}.md`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  // Initial UI state.
  renderRecords();
  resetExport();
})();
