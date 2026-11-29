(() => {
  "use strict";

  const byId = (id) => document.getElementById(id);
  const elements = Object.freeze({
    loadStatus: byId("load-status"), projectSummary: byId("project-summary"),
    refreshContext: byId("refresh-context"), authorityStatus: byId("authority-status"),
    revisionStatus: byId("revision-status"), statusContent: byId("project-status-content"),
    featuresList: byId("features-list"), technicalContent: byId("technical-content"),
  });
  const technicalOpenState = new Map();
  let displayedRevision = null;
  let signaledRevision = null;
  let contextRequestInFlight = false;
  let contextRequestQueued = false;
  let pageHidden = false;
  let eventSource;
  let fallbackTimer;

  const objectValue = (value) => value && typeof value === "object" && !Array.isArray(value) ? value : {};
  const arrayValue = (value) => Array.isArray(value) ? value : [];
  const clear = (element) => element.replaceChildren();
  const create = (tagName, className, value) => {
    const element = document.createElement(tagName);
    if (className) element.className = className;
    if (value !== undefined) element.textContent = String(value);
    return element;
  };
  const appendEmpty = (element, message) => element.append(create("p", "empty-state", message));
  const setLoadStatus = (status) => { elements.loadStatus.textContent = status; };
  const statusTone = (status) => {
    const value = String(status || "").toUpperCase();
    if (["CLOSED", "CURRENT", "VERIFIED", "COMPLETED"].includes(value)) return "completed";
    if (["BLOCKED", "RECOVERY_REQUIRED", "DOCUMENT_CONFLICT", "DOCUMENT_RECONCILIATION_REQUIRED", "REJECTED"].includes(value)) return "blocked";
    if (["READY", "ACCEPTANCE_REQUIRED"].includes(value)) return "ready";
    return "waiting";
  };
  const statusText = (value) => value === null || value === undefined || value === "" ? "UNAVAILABLE" : String(value);

  function setAuthorityStatus(value) {
    elements.authorityStatus.textContent = value;
    elements.authorityStatus.dataset.status = statusTone(value);
  }

  function appendField(container, label, value) {
    const row = create("p", "projection-field");
    row.append(create("strong", "", `${label}: `), create("span", "", statusText(value)));
    container.append(row);
  }

  function renderCriteria(container, criteria) {
    if (!criteria.length) return;
    const section = create("section", "feature-detail");
    section.append(create("h4", "", "Criteria evidence"));
    const list = create("ul", "criteria-list");
    criteria.forEach((value) => {
      const criterion = objectValue(value);
      const row = create("li", "criteria-row");
      const description = criterion.description || criterion.id || "Criterion";
      row.append(create("span", "", description));
      const status = create("span", "status-label", statusText(criterion.evidence_status));
      status.dataset.status = statusTone(criterion.evidence_status);
      row.append(status);
      list.append(row);
    });
    section.append(list);
    container.append(section);
  }

  function renderTasks(container, tasks) {
    if (!tasks.length) return;
    const section = create("section", "feature-detail");
    section.append(create("h4", "", "Tasks"));
    const list = create("ul", "task-list");
    tasks.forEach((value) => {
      const task = objectValue(value);
      const row = create("li", "task-row");
      row.append(create("span", "", task.title || task.id || "Task"));
      const status = create("span", "status-label", statusText(task.status));
      status.dataset.status = statusTone(task.status);
      row.append(status);
      list.append(row);
    });
    section.append(list);
    container.append(section);
  }

  function renderDecisions(container, decisions) {
    if (!decisions.length) return;
    const section = create("section", "feature-detail");
    section.append(create("h4", "", "Recorded decisions"));
    const list = create("ul", "decision-list");
    decisions.forEach((value) => {
      const decision = objectValue(value);
      const row = create("li", "decision-row");
      row.append(
        create("strong", "", decision.question || "Decision"),
        create("span", "", decision.decision || "Recorded"),
      );
      list.append(row);
    });
    section.append(list);
    container.append(section);
  }

  function renderFeature(value, selected) {
    const feature = objectValue(value);
    const card = create("article", `feature-card${selected ? " selected-feature" : ""}`);
    card.append(create("h3", "feature-title", feature.title || feature.id || "Feature"));
    const details = create("div", "feature-summary");
    appendField(details, "Feature status", feature.status);
    const readiness = objectValue(feature.close_readiness);
    if (Object.keys(readiness).length) appendField(details, "Close readiness", readiness.status);
    if (Object.prototype.hasOwnProperty.call(feature, "acceptance")) {
      const acceptance = feature.acceptance;
      appendField(details, "Feature acceptance", acceptance === null ? "NOT_RECORDED" : objectValue(acceptance).status);
    }
    card.append(details);
    renderCriteria(card, arrayValue(feature.criteria));
    renderDecisions(card, arrayValue(feature.decisions));
    renderTasks(card, arrayValue(feature.tasks));
    const blockers = arrayValue(readiness.blockers);
    if (blockers.length) {
      const section = create("section", "feature-detail");
      section.append(create("h4", "", "Close blockers"));
      const list = create("ul", "blocker-list");
      blockers.forEach((blocker) => list.append(create("li", "", blocker)));
      section.append(list);
      card.append(section);
    }
    return card;
  }

  function renderTechnical(payload) {
    clear(elements.technicalContent);
    const projection = objectValue(payload);
    const section = create("details", "technical-record");
    section.id = "technical-raw";
    section.open = technicalOpenState.get(section.id) === true;
    section.append(create("summary", "", "Raw Composed JSON"));
    const raw = create("pre", "", JSON.stringify(payload, null, 2));
    section.append(raw);
    section.addEventListener("toggle", () => technicalOpenState.set(section.id, section.open));
    elements.technicalContent.append(section);
    if (projection.document_changes) {
      const diagnostics = create("details", "technical-record");
      diagnostics.id = "technical-document-changes";
      diagnostics.append(create("summary", "", "Document diagnostics"));
      diagnostics.append(create("pre", "", JSON.stringify(projection.document_changes, null, 2)));
      elements.technicalContent.prepend(diagnostics);
    }
  }

  function render(context) {
    if (context.mode !== "COMPOSED") {
      renderFailure("The endpoint did not return a Composed status projection.");
      return;
    }
    const revision = Number.isSafeInteger(context.revision) && context.revision >= 0 ? context.revision : null;
    displayedRevision = revision;
    if (signaledRevision !== null && revision !== null && revision >= signaledRevision) signaledRevision = null;
    elements.projectSummary.textContent = context.status === "UNINITIALIZED"
      ? "No Composed authority has been created."
      : revision === null ? "Composed authority revision is unavailable." : `Composed authority · revision ${revision}`;
    setAuthorityStatus(context.status || "COMPOSED");
    elements.revisionStatus.textContent = revision === null ? "Revision unavailable — no Composed revision was supplied." : `Revision ${revision}`;
    clear(elements.statusContent);
    clear(elements.featuresList);
    if (context.status === "UNINITIALIZED") {
      appendEmpty(elements.statusContent, "No Composed workflow authority exists yet.");
    } else if (context.status === "RECOVERY_REQUIRED") {
      appendEmpty(elements.statusContent, "A document publication is pending. This read did not run recovery.");
    } else if (["DOCUMENT_CONFLICT", "DOCUMENT_RECONCILIATION_REQUIRED"].includes(context.status)) {
      appendEmpty(elements.statusContent, "The Composed projection reports document changes that require reconciliation.");
    } else {
      const selected = objectValue(context.selected_feature);
      if (Object.keys(selected).length) {
        elements.statusContent.append(renderFeature(selected, true));
      } else {
        appendEmpty(elements.statusContent, "No selected Feature is available in this projection.");
      }
    }
    const features = arrayValue(context.features);
    if (!features.length) appendEmpty(elements.featuresList, "No Feature records are available in this projection.");
    features.forEach((feature) => {
      const selected = objectValue(context.selected_feature).id === objectValue(feature).id;
      elements.featuresList.append(renderFeature(feature, selected));
    });
    renderTechnical(context);
  }

  function renderFailure(message) {
    displayedRevision = null;
    signaledRevision = null;
    elements.projectSummary.textContent = "The Composed status projection could not be read.";
    setAuthorityStatus("REJECTED");
    elements.revisionStatus.textContent = "Revision unavailable.";
    clear(elements.statusContent);
    appendEmpty(elements.statusContent, message);
    clear(elements.featuresList);
    appendEmpty(elements.featuresList, "Feature data is hidden because Composed authority was rejected.");
    renderTechnical({ mode: "COMPOSED", status: "REJECTED", error: message });
  }

  function markUpdating() {
    setAuthorityStatus("UPDATING");
    elements.projectSummary.textContent = "Checking a newer Composed revision.";
  }

  const fallbackIntervalMs = 5000;
  const stopFallback = () => {
    if (fallbackTimer === undefined) return;
    clearInterval(fallbackTimer);
    fallbackTimer = undefined;
  };
  const startFallback = () => {
    if (fallbackTimer === undefined) fallbackTimer = setInterval(loadContext, fallbackIntervalMs);
  };

  async function loadContext() {
    if (pageHidden) return;
    if (contextRequestInFlight) {
      contextRequestQueued = true;
      return;
    }
    contextRequestInFlight = true;
    do {
      contextRequestQueued = false;
      try {
        const response = await fetch("/api/context", { headers: { Accept: "application/json" } });
        if (!response.ok) {
          let detail = `Composed status request failed with HTTP ${response.status}.`;
          try {
            const error = objectValue(await response.json()).error;
            if (typeof error === "string" && error.trim()) detail = error;
          } catch {}
          throw new Error(detail);
        }
        const context = objectValue(await response.json());
        const revision = Number.isSafeInteger(context.revision) && context.revision >= 0 ? context.revision : null;
        if (
          (signaledRevision !== null && revision !== null && revision < signaledRevision)
          || (displayedRevision !== null && revision !== null && revision < displayedRevision)
        ) {
          contextRequestQueued = true;
        }
        if (!contextRequestQueued && !pageHidden) render(context);
      } catch (error) {
        if (!contextRequestQueued && !pageHidden) {
          const detail = error instanceof Error ? error.message : String(error);
          renderFailure(detail);
          setLoadStatus("Unavailable");
        }
      }
    } while (contextRequestQueued && !pageHidden);
    contextRequestInFlight = false;
  }

  function connectEvents() {
    if (typeof EventSource === "undefined") {
      setLoadStatus("Polling");
      startFallback();
      return;
    }
    eventSource = new EventSource("/api/events");
    eventSource.addEventListener("open", () => {
      setLoadStatus("Live");
      stopFallback();
      loadContext();
    });
    eventSource.addEventListener("revision", (event) => {
      try {
        const revision = objectValue(JSON.parse(event.data)).revision;
        if (Number.isSafeInteger(revision) && revision >= 0) {
          if (displayedRevision === null || revision > displayedRevision) {
            signaledRevision = Math.max(signaledRevision === null ? revision : signaledRevision, revision);
            markUpdating();
          }
        }
      } catch {
        // An invalid revision event still requests a canonical Composed read.
      }
      loadContext();
    });
    eventSource.addEventListener("error", () => {
      setLoadStatus(eventSource.readyState === EventSource.CLOSED ? "Polling" : "Reconnecting");
      startFallback();
    });
  }

  window.addEventListener("pagehide", () => {
    pageHidden = true;
    if (eventSource) eventSource.close();
    stopFallback();
  });
  elements.refreshContext.addEventListener("click", loadContext);
  loadContext();
  connectEvents();
})();
