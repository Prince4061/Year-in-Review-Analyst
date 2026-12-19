(() => {
  "use strict";

  const {
    state, el, announce, errorMessage, showStatus, hideStatus, setBusy, setSectionBusy,
    focusAndScroll, requestJson, uniqueId, saveSession, restoreSession,
  } = window.YRA;
  const {
    renderRecords, renderAnalysis, resetDerivedOutputs, updateAgentBadge,
    appendChatBubble, renderPlan, copyStory, slugify, resetExport,
  } = window.YRA.render;

  // ---------- Event handlers ----------

  el("status-close").addEventListener("click", hideStatus);

  document.querySelectorAll("[data-quick-prompt]").forEach((button) => {
    button.addEventListener("click", () => {
      const input = el("chat-input");
      input.value = button.dataset.quickPrompt || "";
      focusAndScroll(input, "center");
    });
  });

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
      saveSession();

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

      el("step-export").classList.remove("hidden");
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

  // Initial UI state, restoring the current tab's session after a refresh.
  const restored = restoreSession();
  renderRecords();
  resetExport();
  if (restored) {
    if (state.summary || state.insights.length) {
      renderAnalysis();
    }
    if (state.agent) {
      updateAgentBadge(state.agent);
    }
    state.chatHistory.forEach((entry) => {
      appendChatBubble(entry.role, entry.content);
    });
    showStatus("Session restored from this tab.", "info");
  }
})();
