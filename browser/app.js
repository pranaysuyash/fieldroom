const FIELD_TYPES = {
  text: { label: "Text", icon: "Aa", description: "A single-line answer such as a name, address, or identification number." },
  textarea: { label: "Text area", icon: "¶", description: "A multiline answer. Type the complete response once and it will export as a wrapped field." },
  date: { label: "Date", icon: "◷", description: "A calendar value. Use the date picker so the exported value stays consistent." },
  choice: { label: "Choice", icon: "☑", description: "A checkbox or a set of options detected in the document." },
  image: { label: "Photo", icon: "▧", description: "An image area. Add a photo by upload or drag and drop." },
  signature: { label: "Signature", icon: "✎", description: "A visual signature area. Draw, type, or upload the ink/image to place." },
  composite: { label: "Group", icon: "＋", description: "A grouped or multi-part area with coordinated answers." },
};
const FILTERS = [{ key: "all", label: "All" }, ...Object.entries(FIELD_TYPES).map(([key, type]) => ({ key, label: type.label })), { key: "review", label: "Review" }, { key: "rejected", label: "Rejected" }];
const state = { session: null, target: null, page: 1, zoom: 1, values: {}, filter: "all", searchQuery: "", sortMode: "document", showAllLabels: false, drawMode: false, drag: null, lastFile: null, saveChain: Promise.resolve(), justMoved: false, manifestRevision: 0, view: "fields", extractFilter: "all", selectedValueId: null, labels: { examples: [], families: [] }, labelRegionMode: false, regionDraft: null };
const $ = (id) => document.getElementById(id);

function normalizedKind(target) { return FIELD_TYPES[target.kind] ? target.kind : "composite"; }

function isValueMissing(target, value) {
  const candidate = value === undefined ? valueFor(target) : value;
  if (candidate === undefined || candidate === null) return true;
  if (target.kind === "signature" || target.kind === "image") {
    return !(typeof candidate === "string" && candidate.startsWith("data:"));
  }
  if (target.kind === "composite" && target.options?.length) {
    return !(typeof candidate === "object" && candidate !== null && Object.values(candidate).some((entry) => String(entry).trim() !== ""));
  }
  if (target.kind === "choice") {
    return candidate === "" || candidate === null || candidate === undefined;
  }
  if (typeof candidate === "string") {
    return candidate.trim() === "";
  }
  return false;
}

function compositeGroupLabel(target) {
  if (target.group_label) return target.group_label;
  const label = String(target.label || "").toLowerCase();
  if (label.includes("constituency")) return "Constituency group";
  if (label.includes("address") || label.includes("residence")) return "Address group";
  if (label.includes("aadhaar") || label.includes("epic") || label.includes("identity")) return "Identity group";
  if (label.includes("date") && label.includes("place")) return "Date + place group";
  if (label.includes("birth")) return "Birthplace group";
  if (label.includes("disability")) return "Disability group";
  if (label.includes("family") || label.includes("relative")) return "Family member group";
  if (label.includes("acknowledg")) return "Acknowledgement group";
  return "Grouped field";
}
function fieldType(target) {
  const kind = normalizedKind(target);
  const type = FIELD_TYPES[kind];
  if (kind === "choice") {
    const singleSelect = target.selection_mode === "radio" || target.editable_strategy === "acroform-radio";
    return { ...type, label: "Choice", subtype: singleSelect ? "single-select" : "multi-select", description: singleSelect ? "Choose one option from this choice group." : "Choose one or more options from this choice group." };
  }
  if (kind === "composite") return { ...type, label: compositeGroupLabel(target), subtype: "group" };
  return type;
}
function sourceLabel(target) { return (target.evidence?.[0]?.source || "detected").replaceAll("_", " "); }
function activeTargets() { return state.session.targets.filter((target) => target.status !== "rejected"); }
function isReviewed(target) { return target.status === "accepted"; }
function currentTarget() { return state.target ? state.session?.targets.find((target) => target.id === state.target.id) || null : null; }
function valueFor(target) { return state.values[target.id] ?? ""; }

function showToast(message) { const toast = $("toast"); toast.textContent = message; toast.classList.remove("hidden"); clearTimeout(showToast.timer); showToast.timer = setTimeout(() => toast.classList.add("hidden"), 3200); }
function displayError(message) { $("upload-error").textContent = message; $("upload-error").classList.remove("hidden"); }

function persistManifest() {
  if (!state.session) return;
  const snapshot = { revision: state.manifestRevision, targets: structuredClone(state.session.targets) };
  state.saveChain = state.saveChain.then(async () => {
    const response = await fetch(`/api/sessions/${state.session.session_id}/manifest`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(snapshot) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail?.message || data.detail || "Could not save review changes");
    state.manifestRevision = data.revision; state.session.targets = data.targets; state.target = currentTarget() || state.target; renderAll();
  }).catch((error) => showToast(error.message));
  return state.saveChain;
}

function renderSessionGovernance() {
  if (!state.session) return;
  const banner = $("session-banner");
  const resetBtn = $("reset-session");
  if (banner) {
    if (state.session.resumed) {
      banner.textContent = `Resumed saved review session (rev ${state.manifestRevision}).`;
      banner.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
    }
  }
  if (resetBtn) {
    resetBtn.classList.toggle("hidden", !state.lastFile && !state.session.resumed);
  }
  const secPill = $("security-pill");
  if (secPill) {
    const warnings = state.session.warnings || [];
    const laneErrors = warnings.filter((w) => /failed|error|unavailable/i.test(w));
    const sec = state.session.security || {};
    if (laneErrors.length) {
      secPill.textContent = `${laneErrors.length} detector warning${laneErrors.length === 1 ? "" : "s"}`;
      secPill.title = warnings.join(" • ");
      secPill.className = "security-pill warn";
    } else if (sec.active_content === "none" || sec.safe) {
      secPill.textContent = sec.qpdf === "passed" || sec.qpdf_available ? "Active-content & qpdf verified" : "Active-content gate passed";
      secPill.title = warnings.length ? warnings.join(" • ") : "Input PDF passed quarantine inspection; source file remains immutable.";
      secPill.className = "security-pill";
    } else {
      secPill.className = "security-pill hidden";
    }
  }
  const govLinks = $("governance-links");
  const candLink = $("candidates-link");
  const recLink = $("receipts-link");
  if (govLinks && candLink && recLink) {
    const sid = state.session.session_id;
    const candUrl = state.session.review_candidates_url || `/api/sessions/${sid}/review-candidates.jsonl`;
    const recUrl = state.session.review_receipts_url || `/api/sessions/${sid}/review-receipts.jsonl`;
    candLink.href = candUrl;
    recLink.href = recUrl;
    govLinks.classList.remove("hidden");
  }
}

function updateProgress() {
  if (!state.session) return;
  const targets = activeTargets(); const reviewed = targets.filter(isReviewed).length; const hasTargets = targets.length > 0; const percent = hasTargets ? Math.round(reviewed / targets.length * 100) : 0;
  $("completion-label").textContent = hasTargets ? `${percent}% reviewed` : "No editable targets found"; $("target-count").textContent = hasTargets ? `${targets.length} targets` : "0 targets"; $("progress-bar").style.width = `${hasTargets ? percent : 0}%`; $("field-index-count").textContent = targets.length; renderFieldSummary(); renderFieldList();
  renderSignatureAudit();
  renderSessionGovernance();
}
function renderSignatureAudit() {
  const root = $("signature-audit");
  if (!root || !state.session) return;
  const observations = state.session.signature_observations || [];
  root.replaceChildren();
  root.classList.toggle("hidden", !observations.length);
  if (!observations.length) return;

  const present = observations.filter((item) => item.status === "present").length;
  const missing = observations.filter((item) => item.status === "missing").length;
  const uncertain = observations.filter((item) => item.status === "uncertain").length;

  const title = document.createElement("strong");
  title.textContent = "Signature audit";
  const summary = document.createElement("span");
  summary.textContent = `${present} present · ${missing} missing${uncertain ? ` · ${uncertain} uncertain` : ""}`;

  const note = document.createElement("small");
  note.textContent = "Review-only evidence, not editable fields";
  const list = document.createElement("div");
  list.className = "signature-audit-list";

  observations.forEach((item) => {
    const row = document.createElement("button");
    row.className = `signature-audit-row signature-${item.status}`;
    row.type = "button";
    row.setAttribute("aria-label", `${item.signer}, ${item.role}, ${item.status}`);
    const marker = document.createElement("span");
    marker.className = "signature-audit-marker";
    marker.textContent = item.status === "present" ? "✓" : item.status === "missing" ? "!" : "?";
    const info = document.createElement("span");
    info.className = "signature-audit-info";
    const signer = document.createElement("strong");
    signer.textContent = `${item.signer} (${item.role})`;
    const details = document.createElement("small");
    details.textContent = `Page ${item.page} · ${item.status.toUpperCase()} · conf ${Math.round(item.confidence * 100)}%`;
    info.append(signer, details);
    row.append(marker, info);
    row.addEventListener("click", () => {
      state.page = item.page;
      renderPages();
      renderCanvas();
    });
    list.append(row);
  });

  root.append(title, summary, note, list);
}
function renderFieldSummary() { const summary = $("field-summary"); summary.replaceChildren(); const counts = new Map(); activeTargets().forEach((target) => { const kind = normalizedKind(target); counts.set(kind, (counts.get(kind) || 0) + 1); }); Object.entries(FIELD_TYPES).forEach(([kind, type]) => { const count = counts.get(kind) || 0; if (!count) return; const button = document.createElement("button"); button.className = "summary-chip"; button.title = `Show ${type.label.toLowerCase()} fields`; const icon = document.createElement("span"); icon.className = `type-icon type-${kind}`; icon.textContent = type.icon; const strong = document.createElement("strong"); strong.textContent = count; const label = document.createElement("span"); label.textContent = type.label; button.append(icon, strong, label); button.addEventListener("click", () => { state.filter = kind; renderFieldFilters(); renderFieldList(); }); summary.append(button); }); }
function renderFieldFilters() { const root = $("field-filters"); root.replaceChildren(); FILTERS.forEach((filter) => { const button = document.createElement("button"); button.className = "filter-button"; button.textContent = filter.label; button.role = "tab"; button.ariaSelected = state.filter === filter.key; button.classList.toggle("active", state.filter === filter.key); button.addEventListener("click", () => { state.filter = filter.key; renderFieldFilters(); renderFieldList(); }); root.append(button); }); const sortButton = document.createElement("button"); sortButton.className = "filter-button sort-toggle"; sortButton.type = "button"; sortButton.textContent = state.sortMode === "confidence" ? "Worst confidence first" : "Document order"; sortButton.title = "Sort the review queue by lowest confidence first"; sortButton.setAttribute("aria-pressed", state.sortMode === "confidence"); sortButton.addEventListener("click", () => { state.sortMode = state.sortMode === "confidence" ? "document" : "confidence"; renderFieldFilters(); renderFieldList(); }); root.append(sortButton); }
function matchesSearch(target) {
  const q = state.searchQuery.trim().toLowerCase();
  if (!q) return true;
  if (String(target.label || "").toLowerCase().includes(q)) return true;
  if (String(target.id || "").toLowerCase().includes(q)) return true;
  return (target.label_entities || []).some((ent) => String(ent.type || "").toLowerCase().includes(q));
}
function filteredTargets() { const source = state.filter === "rejected" ? state.session.targets.filter((target) => target.status === "rejected") : activeTargets(); const matched = source.filter((target) => (state.filter === "all" || state.filter === "rejected" || (state.filter === "review" ? !isReviewed(target) : normalizedKind(target) === state.filter)) && matchesSearch(target)); if (state.sortMode !== "confidence") return matched; return [...matched].sort((a, b) => (a.confidence - b.confidence) || String(a.id).localeCompare(String(b.id))); }
function renderFieldList() { const root = $("field-list"); if (!root || !state.session) return; root.replaceChildren(); const targets = filteredTargets(); if (!targets.length) { if (state.filter === "all" && !state.searchQuery.trim() && activeTargets().length === 0) { const empty = document.createElement("div"); empty.className = "field-list-empty no-targets"; const title = document.createElement("strong"); title.textContent = "No editable targets found"; const copy = document.createElement("span"); copy.textContent = "This document may be flat, scanned, or simply have no form affordances. Draw one manually to begin."; const action = document.createElement("button"); action.type = "button"; action.className = "secondary-button"; action.textContent = "＋ Draw a field manually"; action.addEventListener("click", () => setDrawMode(true)); empty.append(title, copy, action); root.append(empty); return; } const empty = document.createElement("p"); empty.className = "field-list-empty"; empty.textContent = state.searchQuery.trim() ? "No fields match your search." : state.filter === "review" ? "Everything is reviewed." : state.filter === "rejected" ? "No rejected targets." : "No fields of this type."; root.append(empty); return; } targets.forEach((target) => { const type = fieldType(target); const kind = normalizedKind(target); const button = document.createElement("button"); button.className = "field-row"; button.classList.toggle("selected", state.target?.id === target.id); button.classList.toggle("needs-review", !isReviewed(target) && target.status !== "rejected"); button.classList.toggle("rejected", target.status === "rejected"); button.setAttribute("aria-label", `${type.label}: ${target.label}, page ${target.page}`); const icon = document.createElement("span"); icon.className = `type-icon type-${kind}`; icon.textContent = type.icon; const copy = document.createElement("span"); copy.className = "field-row-copy"; const strong = document.createElement("strong"); strong.textContent = target.label; const small = document.createElement("small"); small.textContent = `Page ${target.page} · ${type.label}${type.subtype ? ` · ${type.subtype}` : ""}`; copy.append(strong, small); const status = document.createElement("span"); status.className = "field-row-status"; status.textContent = target.status === "rejected" ? "Rejected" : isReviewed(target) ? "Reviewed" : "Review"; button.append(icon, copy, status); button.addEventListener("click", () => selectTarget(target)); root.append(button); }); }
const EXTRACT_TYPES = ["date", "amount", "email", "phone", "tax_id", "siret", "invoice_number", "receipt_number", "reference_id", "name", "text"];
const EXTRACT_STATE_LABELS = { suggested: "Suggested", accepted: "Accepted", corrected: "Corrected", rejected: "Rejected", missing: "Not found" };
function extractValues() { return state.session?.extraction?.values || []; }
function extractValueById(valueId) { return extractValues().find((value) => value.id === valueId) || null; }
function selectedExtractValue() { return extractValueById(state.selectedValueId); }
function fetchLabels() {
  return fetch("/api/extraction-labels").then((response) => response.json()).then((data) => {
    state.labels = { examples: data.examples || [], families: data.families || [] };
    renderExtractionExamples();
  }).catch(() => {});
}
function applyExtractionSettings() {
  if (!state.session) return;
  const preset = $("extract-preset")?.value || null;
  const family = $("extract-family")?.value.trim() || null;
  fetch(`/api/sessions/${state.session.session_id}/extraction/settings`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ preset, family }) })
    .then(async (response) => { const data = await response.json(); if (!response.ok) throw new Error(data.detail || "Could not apply extraction settings"); state.session.extraction = data; state.session.extraction_preset = preset; state.session.extraction_family = family; if (!extractValueById(state.selectedValueId)) state.selectedValueId = null; const types = new Set(["all", ...extractValues().map((value) => value.entity_type)]); if (!types.has(state.extractFilter)) state.extractFilter = "all"; renderExtractionUI(); renderPages(); renderCanvas(); showToast("Extraction settings applied."); })
    .catch((error) => showToast(error.message));
}
function saveExtractionExample() {
  const value = selectedExtractValue();
  if (!value || !state.session) return;
  const family = $("extract-family")?.value.trim() || "";
  const scope = $("extract-example-scope")?.value || "document";
  if (!family) { showToast("Set a document family before saving an example."); $("extract-family")?.focus(); return; }
  if (!["accepted", "corrected"].includes(value.review_state)) { showToast("Accept or correct this value before saving it as an example."); return; }
  fetch("/api/extraction-labels", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_id: state.session.session_id, value_id: value.id, family, scope }) })
    .then(async (response) => { const data = await response.json(); if (!response.ok) throw new Error(data.detail || "Could not save example"); return fetchLabels().then(() => showToast("Example saved locally.")); })
    .catch((error) => showToast(error.message));
}
function deleteExtractionExample(exampleId) {
  fetch(`/api/extraction-labels/${exampleId}`, { method: "DELETE" })
    .then(async (response) => { const data = await response.json(); if (!response.ok) throw new Error(data.detail || "Could not delete example"); await fetchLabels(); showToast("Example deleted."); })
    .catch((error) => showToast(error.message));
}
function renderExtractionSettings() {
  const preset = $("extract-preset");
  const family = $("extract-family");
  if (preset) preset.value = state.session?.extraction?.preset?.name || "";
  if (family && document.activeElement !== family) family.value = state.session?.extraction_family || "";
}
function renderPresetFields() {
  const root = $("extract-preset-fields");
  if (!root) return;
  const preset = state.session?.extraction?.preset;
  root.replaceChildren();
  root.classList.toggle("hidden", !preset);
  if (!preset) return;
  const heading = document.createElement("div");
  heading.className = "eyebrow";
  heading.textContent = `Preset · ${preset.label || preset.name}`;
  root.append(heading);
  (preset.fields || []).forEach((field) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `preset-row status-${field.status}`;
    const copy = document.createElement("span");
    copy.className = "preset-row-copy";
    const strong = document.createElement("strong");
    strong.textContent = field.label;
    const small = document.createElement("small");
    const resolved = (field.value_ids || []).map((id) => extractValueById(id)).filter(Boolean);
    small.textContent = resolved.length ? resolved.map((value) => value.final_value ?? value.raw_text).join(" · ") : field.reason;
    copy.append(strong, small);
    const chip = document.createElement("span");
    chip.className = `preset-state ${field.status.replaceAll("_", "-")}`;
    chip.textContent = field.status === "not_found" ? "Not found" : field.status === "ambiguous" ? "Multiple" : "Found";
    button.append(copy, chip);
    if (resolved.length) {
      button.title = field.status === "ambiguous" ? "Multiple candidates; review each value chip" : "Select this value";
      button.addEventListener("click", () => {
        const value = resolved[0];
        state.selectedValueId = value.id;
        state.page = value.page;
        renderPages();
        renderExtractionUI();
        renderCanvas();
      });
    } else {
      button.disabled = true;
    }
    root.append(button);
  });
}
function renderLineItems() {
  const root = $("extract-line-items");
  if (!root) return;
  const items = state.session?.extraction?.line_items || [];
  root.replaceChildren();
  root.classList.toggle("hidden", !items.length);
  if (!items.length) return;
  const heading = document.createElement("div");
  heading.className = "eyebrow";
  heading.textContent = `Line items · ${items.length}`;
  root.append(heading);
  items.forEach((item, index) => {
    const row = document.createElement("div");
    row.className = "line-item-row";
    const copy = document.createElement("span");
    copy.className = "line-item-copy";
    const strong = document.createElement("strong");
    strong.textContent = item.description || `Item ${index + 1}`;
    const small = document.createElement("small");
    small.textContent = [item.quantity ? `Qty ${item.quantity}` : null, item.unit_price ? `Rate ${item.unit_price}` : null, item.amount ? `Amount ${item.amount}` : null].filter(Boolean).join(" · ");
    copy.append(strong, small);
    row.append(copy);
    root.append(row);
  });
}
function setLabelRegionMode(enabled) {
  state.labelRegionMode = Boolean(enabled);
  state.regionDraft = null;
  $("extract-label-region")?.classList.toggle("active", state.labelRegionMode);
  $("extract-label-region")?.setAttribute("aria-pressed", String(state.labelRegionMode));
  $("region-preview")?.remove();
  if (state.labelRegionMode) {
    if (state.view !== "extract") setView("extract");
    $("canvas-status").textContent = "Drag a rectangle around the text you want to label. Press Label a region again or Esc to cancel.";
  } else {
    $("canvas-status").textContent = state.view === "extract" ? "Select a value chip or draw a region to label." : "Select a highlighted region to type directly on the page.";
    $("manual-label-form")?.classList.add("hidden");
  }
}
function openManualLabelForm(box) {
  const root = $("manual-label-form");
  if (!root || !state.session) return;
  root.replaceChildren();
  root.classList.remove("hidden");
  const heading = document.createElement("div");
  heading.className = "eyebrow";
  heading.textContent = `Label this region · page ${state.page}`;
  const labelInput = document.createElement("input");
  labelInput.id = "manual-label-input";
  labelInput.className = "control-input";
  labelInput.type = "text";
  labelInput.maxLength = 120;
  labelInput.placeholder = "Label text, e.g. Voucher ID";
  const valueInput = document.createElement("input");
  valueInput.id = "manual-value-input";
  valueInput.className = "control-input";
  valueInput.type = "text";
  valueInput.maxLength = 4000;
  valueInput.placeholder = "Approved value";
  const typeSelect = document.createElement("select");
  typeSelect.id = "manual-entity-select";
  typeSelect.className = "control-input";
  EXTRACT_TYPES.forEach((type) => {
    const option = document.createElement("option");
    option.value = type;
    option.textContent = extractTypeLabel(type);
    typeSelect.append(option);
  });
  const scopeSelect = document.createElement("select");
  scopeSelect.id = "manual-scope-select";
  scopeSelect.className = "control-input";
  [["document", "This document only"], ["family", "This document family"]].forEach(([key, text]) => {
    const option = document.createElement("option");
    option.value = key;
    option.textContent = text;
    scopeSelect.append(option);
  });
  const actions = document.createElement("div");
  actions.className = "extract-detail-actions";
  const save = document.createElement("button");
  save.type = "button";
  save.className = "secondary-button";
  save.id = "manual-label-save";
  save.textContent = "Save example";
  save.addEventListener("click", () => saveManualLabel(box, labelInput.value, valueInput.value, typeSelect.value, scopeSelect.value));
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "ghost-button";
  cancel.textContent = "Cancel";
  cancel.addEventListener("click", () => { root.classList.add("hidden"); root.replaceChildren(); });
  actions.append(save, cancel);
  root.append(heading, labelInput, valueInput, typeSelect, scopeSelect, actions);
  labelInput.focus();
}
function saveManualLabel(box, rawLabel, rawValue, entityType, scope) {
  if (!state.session) return;
  const label = rawLabel.trim();
  const value = rawValue.trim();
  const family = $("extract-family")?.value.trim() || "";
  if (!label) { showToast("Enter the label text for this region."); return; }
  if (!value) { showToast("Enter the value for this region."); return; }
  if (!family) { showToast("Set a document family before saving an example."); $("extract-family")?.focus(); return; }
  fetch("/api/extraction-labels", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: state.session.session_id,
      family,
      scope,
      label,
      approved_value: value,
      entity_type: entityType,
      page: state.page,
      bbox: box,
    }),
  }).then(async (response) => {
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Could not save example");
    const form = $("manual-label-form");
    form?.classList.add("hidden");
    form?.replaceChildren();
    setLabelRegionMode(false);
    await fetchLabels();
    showToast(scope === "family" ? "Family example saved. Applying settings." : "Example saved locally.");
    if (scope === "family") applyExtractionSettings();
  }).catch((error) => showToast(error.message));
}
function renderExtractionExamples() {
  const root = $("extract-examples-list");
  if (!root) return;
  root.replaceChildren();
  const examples = state.labels?.examples || [];
  if (!examples.length) {
    const empty = document.createElement("span");
    empty.className = "extract-examples-empty";
    empty.textContent = "No saved examples yet. Accept a value, set a family, and save it.";
    root.append(empty);
    return;
  }
  examples.slice().reverse().forEach((example) => {
    const row = document.createElement("div");
    row.className = "extract-example-row";
    const copy = document.createElement("span");
    copy.className = "extract-example-copy";
    const strong = document.createElement("strong");
    strong.textContent = `${example.entity_type.replaceAll("_", " ")}: ${example.approved_value}`;
    const small = document.createElement("small");
    small.textContent = `${example.document_family} · ${example.scope === "family" ? "applies to family" : "this document only"}${example.label ? ` · label "${example.label}"` : ""}`;
    copy.append(strong, small);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "extract-example-delete";
    remove.textContent = "Delete";
    remove.setAttribute("aria-label", `Delete example ${example.approved_value}`);
    remove.addEventListener("click", () => deleteExtractionExample(example.id));
    row.append(copy, remove);
    root.append(row);
  });
}
function extractTypeLabel(type) { if (type === "siret") return "SIRET"; return String(type || "value").replaceAll("_", " "); }
function extractDisplayValue(value) { if (value.review_state === "missing") return "Not found in document"; if (value.review_state === "rejected") return value.raw_text; return value.final_value ?? value.raw_text; }
function applyViewVisibility() {
  const extract = state.view === "extract";
  $("fields-view")?.classList.toggle("hidden", extract);
  $("extract-view")?.classList.toggle("hidden", !extract);
  $("target-layer")?.classList.toggle("hidden", extract);
  $("inline-editor-layer")?.classList.toggle("hidden", extract);
  $("extraction-layer")?.classList.toggle("hidden", !extract);
  $("view-fields-tab")?.classList.toggle("active", !extract);
  $("view-extract-tab")?.classList.toggle("active", extract);
  $("view-fields-tab")?.setAttribute("aria-selected", String(!extract));
  $("view-extract-tab")?.setAttribute("aria-selected", String(extract));
}
function setView(view) { state.view = view === "extract" ? "extract" : "fields"; renderExtractionUI(); renderCanvas(); }
async function reviewExtractionValue(valueId, decision) {
  if (!state.session) return;
  try {
    const response = await fetch(`/api/sessions/${state.session.session_id}/extraction/review`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ value_id: valueId, ...decision }) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Could not save extraction review");
    state.session.extraction = data;
    renderExtractionUI();
    renderPages();
    renderCanvas();
    showToast("Saved value review.");
  } catch (error) { showToast(error.message); }
}
function copyExtractValue() {
  const value = selectedExtractValue();
  if (!value) return;
  const text = value.review_state === "corrected" ? (value.review_value || "") : (value.final_value ?? value.raw_text ?? "");
  if (!text) { showToast("This value has no text to copy."); return; }
  if (navigator.clipboard?.writeText) navigator.clipboard.writeText(text).then(() => showToast("Copied value.")).catch(() => showToast("Could not copy value."));
  else showToast("Clipboard is not available.");
}
function renderExtractionFilters() {
  const root = $("extract-filters");
  if (!root) return;
  root.replaceChildren();
  const types = ["all", ...new Set(extractValues().map((value) => value.entity_type))];
  types.forEach((type) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "filter-button";
    button.textContent = type === "all" ? "All" : extractTypeLabel(type);
    button.setAttribute("role", "tab");
    button.setAttribute("aria-selected", String(state.extractFilter === type));
    button.classList.toggle("active", state.extractFilter === type);
    button.addEventListener("click", () => { state.extractFilter = type; renderExtractionUI(); });
    root.append(button);
  });
}
function renderExtractDetail() {
  const root = $("extract-detail");
  if (!root) return;
  const value = selectedExtractValue();
  if (!value) { root.classList.add("hidden"); root.replaceChildren(); return; }
  root.classList.remove("hidden");
  root.replaceChildren();
  const head = document.createElement("div");
  head.className = "extract-detail-head";
  const title = document.createElement("strong");
  title.textContent = `${extractTypeLabel(value.entity_type)} · page ${value.page}`;
  const stateChip = document.createElement("span");
  stateChip.className = `extract-state state-${value.review_state}`;
  stateChip.textContent = EXTRACT_STATE_LABELS[value.review_state] || value.review_state;
  head.append(title, stateChip);
  const meta = document.createElement("div");
  meta.className = "extract-meta";
  [["Raw text", value.raw_text || "—"], ["Normalized", value.normalized_value || "—"], ["Source", value.source === "ocr" ? "OCR" : "Page text"], ["Method", value.method]].forEach(([name, text]) => {
    const row = document.createElement("div");
    const label = document.createElement("span");
    label.textContent = name;
    const strong = document.createElement("strong");
    strong.textContent = text;
    row.append(label, strong);
    meta.append(row);
  });
  const valueLabel = document.createElement("label");
  valueLabel.className = "control-label";
  valueLabel.textContent = "Value shown to you";
  const input = document.createElement("input");
  input.id = "extract-value-input";
  input.className = "control-input";
  input.type = "text";
  input.maxLength = 4000;
  input.value = value.review_state === "corrected" ? (value.review_value ?? "") : (value.final_value ?? value.raw_text ?? "");
  const typeLabel = document.createElement("label");
  typeLabel.className = "control-label";
  typeLabel.textContent = "Value type";
  const select = document.createElement("select");
  select.id = "extract-type-select";
  select.className = "control-input";
  [...new Set([value.entity_type, ...EXTRACT_TYPES])].forEach((type) => {
    const option = document.createElement("option");
    option.value = type;
    option.textContent = extractTypeLabel(type);
    option.selected = type === (value.review_entity_type || value.entity_type);
    select.append(option);
  });
  const actions = document.createElement("div");
  actions.className = "extract-detail-actions";
  const makeButton = (text, className, handler) => { const button = document.createElement("button"); button.type = "button"; button.className = className; button.textContent = text; button.addEventListener("click", handler); return button; };
  actions.append(
    makeButton("Accept", "secondary-button", () => reviewExtractionValue(value.id, { state: "accepted", entity_type: select.value })),
    makeButton("Save correction", "secondary-button", () => { const corrected = input.value.trim(); if (!corrected) { showToast("Enter a corrected value first."); return; } reviewExtractionValue(value.id, { state: "corrected", value: corrected, entity_type: select.value }); }),
    makeButton("Reject", "ghost-button", () => reviewExtractionValue(value.id, { state: "rejected", entity_type: select.value })),
    makeButton("Not found", "ghost-button", () => reviewExtractionValue(value.id, { state: "missing", entity_type: select.value })),
    makeButton("Copy value", "ghost-button", copyExtractValue),
  );
  root.append(head, meta, valueLabel, input, typeLabel, select, actions);
  if (value.review_state === "accepted" || value.review_state === "corrected") {
    const exampleActions = document.createElement("div");
    exampleActions.className = "extract-example-actions";
    const scope = document.createElement("select");
    scope.id = "extract-example-scope";
    scope.className = "control-input";
    scope.setAttribute("aria-label", "Example apply scope");
    [["document", "This document only"], ["family", "This document family"]].forEach(([valueKey, text]) => { const option = document.createElement("option"); option.value = valueKey; option.textContent = text; scope.append(option); });
    const save = document.createElement("button");
    save.type = "button";
    save.className = "secondary-button";
    save.textContent = "Save example";
    save.title = "Save this approved value locally for this document or family";
    save.addEventListener("click", saveExtractionExample);
    exampleActions.append(scope, save);
    root.append(exampleActions);
  }
}
function renderExtractionList() {
  const root = $("extract-list");
  if (!root || !state.session) return;
  root.replaceChildren();
  const all = extractValues();
  const values = state.extractFilter === "all" ? all : all.filter((value) => value.entity_type === state.extractFilter);
  if (!values.length) {
    const empty = document.createElement("p");
    empty.className = "field-list-empty";
    empty.textContent = all.length ? "No values of this type." : "No suggested values found in this document's text layer.";
    root.append(empty);
    return;
  }
  values.forEach((value) => {
    const row = document.createElement("button");
    row.type = "button";
    row.className = `extract-row state-${value.review_state}`;
    row.classList.toggle("selected", state.selectedValueId === value.id);
    row.setAttribute("aria-label", `${extractTypeLabel(value.entity_type)}: ${value.final_value ?? value.raw_text}, page ${value.page}, ${EXTRACT_STATE_LABELS[value.review_state] || value.review_state}`);
    const badge = document.createElement("span");
    badge.className = "extract-type";
    badge.textContent = extractTypeLabel(value.entity_type);
    const copy = document.createElement("span");
    copy.className = "extract-row-copy";
    const strong = document.createElement("strong");
    strong.textContent = extractDisplayValue(value);
    const small = document.createElement("small");
    small.textContent = `Page ${value.page} · ${EXTRACT_STATE_LABELS[value.review_state] || value.review_state}`;
    copy.append(strong, small);
    row.append(badge, copy);
    row.addEventListener("click", () => { state.selectedValueId = value.id; state.page = value.page; renderPages(); renderExtractionUI(); renderCanvas(); });
    root.append(row);
  });
}
function renderExtractionOverlays() {
  const layer = $("extraction-layer");
  if (!layer || !state.session) return;
  layer.replaceChildren();
  if (state.view !== "extract") return;
  const { x: scaleX, y: scaleY } = pageScale();
  extractValues().filter((value) => value.page === state.page).forEach((value) => {
    const box = document.createElement("button");
    box.type = "button";
    box.className = `extract-box state-${value.review_state}`;
    box.classList.toggle("selected", state.selectedValueId === value.id);
    box.title = `${extractTypeLabel(value.entity_type)}: ${value.final_value ?? value.raw_text}`;
    box.setAttribute("aria-label", `${extractTypeLabel(value.entity_type)}: ${value.final_value ?? value.raw_text}`);
    applyValueBox(box, value.bbox, scaleX, scaleY);
    const label = document.createElement("span");
    label.className = "extract-box-label";
    label.textContent = `${extractTypeLabel(value.entity_type)} · ${value.final_value ?? value.raw_text}`;
    box.append(label);
    box.addEventListener("click", () => { state.selectedValueId = value.id; renderExtractionUI(); renderCanvas(); });
    layer.append(box);
  });
}
function renderExtractionUI() {
  if (!state.session) return;
  applyViewVisibility();
  const values = extractValues();
  const count = $("extract-count");
  if (count) count.textContent = values.length;
  const link = $("extraction-export-link");
  if (link && state.session.session_id) link.href = `/api/sessions/${state.session.session_id}/extraction/export`;
  const csvLink = $("extraction-csv-link");
  if (csvLink && state.session.session_id) csvLink.href = `/api/sessions/${state.session.session_id}/extraction/export.csv`;
  renderExtractionSettings();
  renderPresetFields();
  renderLineItems();
  renderExtractionExamples();
  renderExtractionFilters();
  renderExtractionList();
  renderExtractDetail();
  renderExtractionOverlays();
}

function renderPages() { const list = $("page-list"); list.replaceChildren(); state.session.pages.forEach((page) => { const pageTargets = activeTargets().filter((t) => t.page === page.number); const unreviewed = pageTargets.filter((t) => !isReviewed(t)).length; const pageValues = extractValues().filter((value) => value.page === page.number).length; const button = document.createElement("button"); button.className = "page-thumb"; button.classList.toggle("active", page.number === state.page); const image = document.createElement("img"); image.src = page.image_url; image.alt = ""; const copy = document.createElement("span"); copy.className = "page-thumb-copy"; const label = document.createElement("span"); label.textContent = `Page ${page.number}`; const meta = document.createElement("small"); meta.textContent = [pageTargets.length ? `${pageTargets.length} field${pageTargets.length === 1 ? "" : "s"} · ${unreviewed ? `${unreviewed} to review` : "all reviewed"}` : "No fields", pageValues ? `${pageValues} value${pageValues === 1 ? "" : "s"}` : ""].filter(Boolean).join(" · "); copy.append(label, meta); button.append(image, copy); button.addEventListener("click", () => { state.page = page.number; renderPages(); renderCanvas(); }); list.append(button); }); }

function pageScale() { const image = $("page-image"); const size = state.session.input.page_sizes[state.page - 1]; const rect = image.getBoundingClientRect(); const width = rect.width || image.clientWidth || size.width; const height = rect.height || image.clientHeight || size.height; return { x: width / size.width, y: height / size.height }; }
function renderCanvas() { const page = state.session.pages.find((item) => item.number === state.page); const size = state.session.input.page_sizes[state.page - 1]; $("page-title").textContent = `Page ${state.page}`; const image = $("page-image"); const baseWidth = Math.round(size.width * 1.15 * state.zoom); image.style.width = `${baseWidth}px`; $("zoom-label").textContent = `${Math.round(state.zoom * 100)}%`; if (image.getAttribute("src") !== page.image_url) { image.src = page.image_url; } image.onload = () => { renderTargets(); }; renderTargets(); }
function applyBox(element, box, scaleX, scaleY) { element.style.left = `${box.x * scaleX}px`; element.style.top = `${box.y * scaleY}px`; element.style.width = `${Math.max(24, box.width * scaleX)}px`; element.style.height = `${Math.max(22, box.height * scaleY)}px`; }
function applyValueBox(element, box, scaleX, scaleY) { element.style.left = `${box.x * scaleX}px`; element.style.top = `${box.y * scaleY}px`; element.style.width = `${Math.max(4, box.width * scaleX)}px`; element.style.height = `${Math.max(4, box.height * scaleY)}px`; }
function acceptButton(target, valueForCommit) { const button = document.createElement("button"); button.type = "button"; button.className = "inline-accept"; button.textContent = "✓"; button.title = "Accept and mark reviewed"; button.setAttribute("aria-label", `Accept ${fieldType(target).label} field`); button.addEventListener("click", (event) => { event.stopPropagation(); commitTarget(target, valueForCommit()); }); return button; }
function commitTarget(target, value) {
  const finalValue = value === undefined ? valueFor(target) : value;
  if (isValueMissing(target, finalValue)) {
    showToast(`Add ${fieldType(target).label.toLowerCase()} data before marking reviewed.`);
    if (currentTarget()?.id === target.id) $("field-confirmed").checked = false;
    return false;
  }
  state.values[target.id] = finalValue;
  target.status = "accepted";
  if (currentTarget()?.id === target.id) $("field-confirmed").checked = true;
  updateProgress();
  renderTargets();
  renderFieldList();
  persistManifest();
  showToast(`${fieldType(target).label} filled on page`);
  return true;
}
function pdfPoint(event) { const rect = $("page-stage").getBoundingClientRect(); const scale = pageScale(); return { x: (event.clientX - rect.left) / scale.x, y: (event.clientY - rect.top) / scale.y }; }
function clampBox(box) { const size = state.session.input.page_sizes[state.page - 1]; box.x = Math.max(0, Math.min(box.x, size.width - box.width)); box.y = Math.max(0, Math.min(box.y, size.height - box.height)); box.width = Math.max(4, Math.min(box.width, size.width - box.x)); box.height = Math.max(4, Math.min(box.height, size.height - box.y)); return box; }
function setDrawMode(enabled) { state.drawMode = Boolean(enabled); $("add-target").classList.toggle("active", state.drawMode); $("canvas-status").textContent = state.drawMode ? "Drag over a blank area to add a target. Press Add target or Esc to cancel." : "Select a highlighted region to type directly on the page."; }
function addManualTarget(box) { const target = { id: `manual-${crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`}`, page: state.page, label: "New field", kind: "text", component: "text-field", bbox: clampBox(box), editable_strategy: "acroform-text", status: "pending", required: false, conditional_on: null, options: [], evidence: [{ source: "manual", score: 1, detail: "Target added during browser review", observed: true }], confidence: 1, notes: ["Added manually; confirm type, label, position, and meaning."], input_mode: "single", max_length: null }; state.session.targets.push(target); setDrawMode(false); state.target = target; renderAll(); selectTarget(target); persistManifest(); showToast("Target added. Name it and choose its type."); }
function renderTargets() {
  const layer = $("target-layer");
  layer.replaceChildren();
  layer.classList.toggle("show-all-labels", state.showAllLabels);
  $("inline-editor-layer").replaceChildren();
  if (!state.session) return;
  const { x: scaleX, y: scaleY } = pageScale();
  (state.session.signature_observations || []).filter((item) => item.page === state.page).forEach((item) => {
    const observation = document.createElement("div");
    observation.className = `signature-observation signature-${item.status}`;
    observation.title = `Signature audit: ${item.label} · ${item.status}`;
    observation.setAttribute("role", "img");
    observation.setAttribute("aria-label", `Signature audit: ${item.label}, ${item.status}`);
    applyBox(observation, item.bbox, scaleX, scaleY);
    const badge = document.createElement("span");
    badge.className = "signature-observation-badge";
    badge.textContent = item.status === "present" ? "✓" : item.status === "missing" ? "!" : "?";
    const label = document.createElement("span");
    label.className = "signature-observation-label";
    label.textContent = `${item.signer} · ${item.status}`;
    observation.append(badge, label);
    layer.append(observation);
  });
  activeTargets().filter((target) => target.page === state.page).forEach((target) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `target target-${normalizedKind(target)}`;
    button.classList.toggle("review", !isReviewed(target));
    button.classList.toggle("selected", state.target?.id === target.id);
    const type = fieldType(target);
    button.title = `${type.label}: ${target.label}`;
    button.setAttribute("aria-label", `${type.label}: ${target.label}`);
    applyBox(button, target.bbox, scaleX, scaleY);
    const marker = document.createElement("span");
    marker.className = "target-marker";
    marker.textContent = type.icon;
    marker.setAttribute("aria-hidden", "true");
    const label = document.createElement("span");
    label.className = "target-label";
    label.textContent = `${type.label} · ${target.label}`;
    const handle = document.createElement("span");
    handle.className = "resize-handle";
    handle.title = "Resize target";
    handle.setAttribute("aria-label", "Resize target");
    const structuredRegions = target.grid_rows?.length
      ? target.grid_rows.map((row) => ({ ...row, regionClass: "grid-region" }))
      : target.options?.length
        ? target.options.map((option) => ({ ...option, regionClass: "option-region" }))
        : [];
    if (structuredRegions.length) {
      button.classList.add(target.grid_rows?.length ? "target-grid" : "target-structured");
      structuredRegions.forEach((item, index) => {
        const region = document.createElement("span");
        region.className = item.regionClass;
        const box = item.bbox;
        applyBox(region, { x: box.x - target.bbox.x, y: box.y - target.bbox.y, width: box.width, height: box.height }, scaleX, scaleY);
        if (index === 0) region.append(marker, label);
        button.append(region);
      });
      button.append(handle);
    } else {
      button.append(marker, label, handle);
    }
    button.addEventListener("pointerdown", (event) => {
      if (event.target === handle) {
        event.stopPropagation();
        startTransform(event, target, "resize");
      } else startTransform(event, target, "move");
    });
    button.addEventListener("click", () => {
      if (!state.justMoved) selectTarget(target);
      state.justMoved = false;
    });
    layer.append(button);
  });
  renderInlineEditor();
  renderExtractionOverlays();
}
function startTransform(event, target, mode) { if (state.drawMode) return; event.preventDefault(); state.drag = { target, mode, start: pdfPoint(event), original: { ...target.bbox }, moved: false }; }
document.addEventListener("pointermove", (event) => {
  if (!state.drag || state.drag.mode === "draw") return;
  const drag = state.drag;
  const point = pdfPoint(event);
  const dx = point.x - drag.start.x;
  const dy = point.y - drag.start.y;
  const next = { ...drag.original };
  if (drag.mode === "move") {
    next.x = Math.round(next.x + dx);
    next.y = Math.round(next.y + dy);
  } else {
    next.width = Math.round(next.width + dx);
    next.height = Math.round(next.height + dy);
  }
  drag.target.bbox = clampBox(next);
  drag.moved = Math.abs(dx) + Math.abs(dy) > 2;
  if (drag.moved) {
    state.justMoved = true;
    renderTargets();
    renderInspectorGeometry(drag.target);
  }
});
document.addEventListener("pointerup", () => { if (!state.drag) return; const changed = state.drag.moved; state.drag = null; if (changed) persistManifest(); });

function renderCommittedValue(target, root, scaleX, scaleY) {
  const value = valueFor(target);
  const hasValue = typeof value === "string" ? value.trim().length > 0 : value && typeof value === "object";
  if (!hasValue || target.kind === "choice" || target.kind === "image" || target.kind === "signature") return false;
  if (target.kind === "composite" && target.options?.length && typeof value === "object") {
    const group = document.createElement("div");
    group.className = "inline-committed inline-composite";
    applyBox(group, target.bbox, scaleX, scaleY);
    target.options.forEach((option) => {
      const text = String(value[option.value] || "").trim();
      if (!text) return;
      const part = document.createElement("span");
      part.className = "inline-filled-part";
      part.textContent = text;
      part.title = `${option.label || option.value}: ${text}`;
      const box = option.bbox;
      applyBox(part, { x: box.x - target.bbox.x, y: box.y - target.bbox.y, width: box.width, height: box.height }, scaleX, scaleY);
      group.append(part);
    });
    root.append(group);
    return true;
  }
  const filled = document.createElement("div");
  filled.className = `inline-committed inline-filled-${normalizedKind(target)}`;
  filled.textContent = String(value);
  filled.title = `${fieldType(target).label} filled: ${value}`;
  filled.setAttribute("role", "status");
  filled.setAttribute("aria-label", `${fieldType(target).label} filled: ${value}`);
  applyBox(filled, target.bbox, scaleX, scaleY);
  root.append(filled);
  return true;
}

function renderInlineEditor() { const target = currentTarget(); const root = $("inline-editor-layer"); if (!target || target.page !== state.page || !state.session) return; const { x: scaleX, y: scaleY } = pageScale(); const kind = normalizedKind(target); if (isReviewed(target) && renderCommittedValue(target, root, scaleX, scaleY)) return; if (target.kind === "composite" && target.options?.length) { const group = document.createElement("div"); group.className = "inline-editor inline-composite"; applyBox(group, target.bbox, scaleX, scaleY); const current = typeof valueFor(target) === "object" ? valueFor(target) : {}; target.options.forEach((option) => { const input = document.createElement("input"); input.type = "text"; input.className = "inline-part"; input.placeholder = option.label || option.value; input.value = current[option.value] || ""; input.setAttribute("aria-label", `${target.label}, ${option.label || option.value}`); const box = option.bbox; input.style.left = `${(box.x - target.bbox.x) * scaleX}px`; input.style.top = `${(box.y - target.bbox.y) * scaleY}px`; input.style.width = `${Math.max(28, box.width * scaleX)}px`; input.style.height = `${Math.max(25, box.height * scaleY)}px`; input.addEventListener("input", () => { const next = { ...(state.values[target.id] || {}) }; next[option.value] = input.value; state.values[target.id] = next; }); group.append(input); }); group.append(acceptButton(target, () => state.values[target.id] || current)); root.append(group); return; } const editor = document.createElement("div"); editor.className = `inline-editor inline-${kind}`; applyBox(editor, target.bbox, scaleX, scaleY); let value = valueFor(target); let control; if (target.kind === "choice" && target.options?.length && target.selection_mode === "radio") { const group = document.createElement("fieldset"); group.className = "inline-choice-options"; const legend = document.createElement("legend"); legend.textContent = target.label; group.append(legend); target.options.forEach((option) => { const label = document.createElement("label"); label.className = "inline-choice-option"; const input = document.createElement("input"); input.type = "radio"; input.name = `inline-${target.id}`; input.value = option.value; input.checked = value === option.value; input.addEventListener("change", () => { if (input.checked) state.values[target.id] = input.value; }); label.append(input, document.createTextNode(option.label || option.value)); group.append(label); }); editor.append(group); editor.append(acceptButton(target, () => valueFor(target))); root.append(editor); return; } if (target.kind === "choice") { control = target.options?.length ? document.createElement("select") : document.createElement("input"); if (target.options?.length) { control.className = "inline-select"; const placeholder = document.createElement("option"); placeholder.value = ""; placeholder.textContent = "Choose an option"; control.append(placeholder); target.options.forEach((option) => { const item = document.createElement("option"); item.value = option.value; item.textContent = option.label || option.value; control.append(item); }); control.value = typeof value === "string" ? value : ""; } else { control.type = "checkbox"; control.className = "inline-checkbox"; control.checked = Boolean(value); } control.setAttribute("aria-label", target.label); control.addEventListener("change", () => { state.values[target.id] = target.options?.length ? control.value : control.checked ? "selected" : ""; }); } else if (target.kind === "image") { const label = document.createElement("label"); label.className = "inline-asset"; label.innerHTML = `<strong>${value ? "Photo added" : "Add photo"}</strong><span>${value ? "Choose another" : "Upload or drop"}</span>`; control = document.createElement("input"); control.type = "file"; control.accept = "image/png,image/jpeg"; control.hidden = true; control.addEventListener("change", () => readAsset(control, target)); label.append(control); editor.append(label); } else if (target.kind === "signature") { const button = document.createElement("button"); button.type = "button"; button.className = "inline-signature"; button.textContent = value ? "Signature added" : "Open signature tools"; button.addEventListener("click", () => $("field-control").scrollIntoView({ behavior: "smooth", block: "center" })); editor.append(button); } else { control = document.createElement(target.kind === "composite" || target.kind === "textarea" ? "textarea" : "input"); control.className = "inline-input"; if (target.kind === "textarea") control.rows = 3; if (target.kind === "date") control.type = "date"; control.value = typeof value === "string" ? value : ""; control.placeholder = target.input_mode === "character-grid" ? "Type the full answer once" : "Type here"; control.setAttribute("aria-label", target.label); control.addEventListener("input", () => { state.values[target.id] = control.value; }); } if (control && target.kind !== "image" && target.kind !== "signature") editor.append(control); editor.append(acceptButton(target, () => target.kind === "choice" ? target.options?.length ? control.value : control.checked ? "selected" : "" : target.kind === "image" || target.kind === "signature" ? valueFor(target) : control.value)); root.append(editor); }
function readAsset(input, target) { const file = input.files?.[0]; if (!file) return; if (file.size > 8 * 1024 * 1024) { showToast("Image must be 8 MB or smaller"); return; } const reader = new FileReader(); reader.onload = () => { state.values[target.id] = reader.result; renderInlineEditor(); renderControl(target); }; reader.readAsDataURL(file); }
function typedSignature(text) { if (!String(text || "").trim()) return ""; const canvas = document.createElement("canvas"); canvas.width = 720; canvas.height = 240; const ctx = canvas.getContext("2d"); ctx.clearRect(0, 0, canvas.width, canvas.height); ctx.fillStyle = "#172d2a"; ctx.font = "italic 76px Georgia"; ctx.fillText(text || "", 34, 150); return canvas.toDataURL("image/png"); }
function drawSignature(canvas, target) { const ctx = canvas.getContext("2d"); let drawing = false; ctx.strokeStyle = "#172d2a"; ctx.lineWidth = 5; ctx.lineCap = "round"; const point = (event) => { const rect = canvas.getBoundingClientRect(); return [(event.clientX - rect.left) * canvas.width / rect.width, (event.clientY - rect.top) * canvas.height / rect.height]; }; canvas.addEventListener("pointerdown", (event) => { drawing = true; canvas.setPointerCapture(event.pointerId); const [x, y] = point(event); ctx.beginPath(); ctx.moveTo(x, y); }); canvas.addEventListener("pointermove", (event) => { if (!drawing) return; const [x, y] = point(event); ctx.lineTo(x, y); ctx.stroke(); }); canvas.addEventListener("pointerup", () => { drawing = false; state.values[target.id] = canvas.toDataURL("image/png"); renderInlineEditor(); }); }
function renderControl(target) { const root = $("field-control"); root.replaceChildren(); if (target.kind === "image" || target.kind === "signature") { renderAssetControl(root, target); return; } const hint = document.createElement("div"); hint.className = "inline-hint"; hint.innerHTML = "<strong>Type directly on the page</strong><span>Use the ✓ on the highlighted field when the answer looks right.</span>"; root.append(hint); }
function renderAssetControl(root, target) { const wrap = document.createElement("div"); wrap.className = "asset-control"; const tabs = document.createElement("div"); tabs.className = "asset-tabs"; const modes = target.kind === "signature" ? ["draw", "type", "upload"] : ["upload"]; const body = document.createElement("div"); const clearAsset = () => { delete state.values[target.id]; delete target._typed; renderInlineEditor(); renderControl(target); showToast("Cleared field asset."); }; const renderMode = (mode) => { tabs.querySelectorAll("button").forEach((button) => button.classList.toggle("active", button.dataset.mode === mode)); body.replaceChildren(); const current = valueFor(target); if (current && typeof current === "string" && current.startsWith("data:")) { const preview = document.createElement("img"); preview.className = "asset-preview"; preview.src = current; body.append(preview); } if (mode === "upload") { const label = document.createElement("label"); label.className = "asset-drop"; label.innerHTML = `<strong>${target.kind === "image" ? "Add a photo" : "Add signature ink"}</strong><span>Choose a PNG or JPG</span>`; const input = document.createElement("input"); input.type = "file"; input.accept = "image/png,image/jpeg"; input.hidden = true; input.addEventListener("change", () => readAsset(input, target)); label.append(input); body.append(label); } else if (mode === "type") { const label = document.createElement("label"); label.className = "control-label"; label.textContent = "Type your name"; const input = document.createElement("input"); input.className = "control-input"; input.placeholder = "Your name"; input.value = target._typed || ""; input.addEventListener("input", () => { target._typed = input.value; const rendered = typedSignature(input.value); if (rendered) state.values[target.id] = rendered; else delete state.values[target.id]; renderInlineEditor(); }); body.append(label, input); } else { const label = document.createElement("label"); label.className = "control-label"; label.textContent = "Draw inside the box"; const canvas = document.createElement("canvas"); canvas.className = "signature-canvas"; canvas.width = 720; canvas.height = 240; body.append(label, canvas); drawSignature(canvas, target); } const actions = document.createElement("div"); actions.className = "asset-actions"; const clearBtn = document.createElement("button"); clearBtn.type = "button"; clearBtn.className = "ghost-button"; clearBtn.textContent = "Clear"; clearBtn.addEventListener("click", clearAsset); actions.append(clearBtn); body.append(actions); }; modes.forEach((mode) => { const button = document.createElement("button"); button.className = "asset-tab"; button.dataset.mode = mode; button.textContent = mode[0].toUpperCase() + mode.slice(1); button.addEventListener("click", () => renderMode(mode)); tabs.append(button); }); wrap.append(tabs, body); root.append(wrap); renderMode(modes[0]); }
function renderInspectorGeometry(target) { if (!target) return; $("field-x").value = target.bbox.x; $("field-y").value = target.bbox.y; $("field-width").value = target.bbox.width; $("field-height").value = target.bbox.height; }
function renderLabelEntities(target) { const root = $("field-entities"); root.replaceChildren(); const entities = target.label_entities || []; if (!entities.length) { const empty = document.createElement("span"); empty.className = "entity-empty"; empty.textContent = "No explicit intent cue"; root.append(empty); return; } entities.forEach((entity) => { const chip = document.createElement("span"); chip.className = "entity-chip"; chip.title = entity.cue || entity.type; chip.textContent = entity.type.replaceAll("_", " "); root.append(chip); }); }
function selectTarget(target) { state.target = target; state.page = target.page; renderPages(); renderCanvas(); renderFieldList(); $("empty-inspector").classList.add("hidden"); $("field-inspector").classList.remove("hidden"); $("conditional-editor")?.classList.add("hidden"); const type = fieldType(target); $("field-label").textContent = target.label; $("field-label-input").value = target.label; $("field-kind").textContent = `${type.icon} ${type.label}${type.subtype ? ` · ${type.subtype}` : ""}`.toUpperCase(); $("field-description").textContent = type.description; renderLabelEntities(target); $("field-type").textContent = type.label; $("field-confidence").textContent = `${Math.round(target.confidence * 100)}%`; $("field-source").textContent = sourceLabel(target); renderFieldFlags(target); $("field-confirmed").checked = isReviewed(target); $("field-note").textContent = target.notes?.[0] || "Review this target before export."; $("reject-target").textContent = target.status === "rejected" ? "Restore target" : "Reject target"; const select = $("field-type-select"); select.replaceChildren(); Object.entries(FIELD_TYPES).forEach(([key, field]) => { const option = document.createElement("option"); option.value = key; option.textContent = field.label; option.selected = normalizedKind(target) === key; select.append(option); }); renderInspectorGeometry(target); renderControl(target); }
function openConditionalEditor(target) {
  const editor = $("conditional-editor");
  if (!editor) return;
  editor.replaceChildren();
  editor.classList.remove("hidden");
  const label = document.createElement("label");
  label.className = "control-label";
  label.textContent = "Condition rule (target_id=value)";
  const input = document.createElement("input");
  input.type = "text";
  input.className = "control-input";
  input.placeholder = "e.g. agree_terms=selected";
  input.value = target.conditional_on || "";
  const actions = document.createElement("div");
  actions.className = "conditional-editor-actions";
  const clearBtn = document.createElement("button");
  clearBtn.type = "button";
  clearBtn.className = "ghost-button";
  clearBtn.textContent = "Clear rule";
  clearBtn.addEventListener("click", () => {
    target.conditional_on = null;
    editor.classList.add("hidden");
    renderFieldFlags(target);
    persistManifest();
  });
  const saveBtn = document.createElement("button");
  saveBtn.type = "button";
  saveBtn.className = "secondary-button";
  saveBtn.textContent = "Save rule";
  saveBtn.addEventListener("click", () => {
    const val = input.value.trim();
    if (val && !val.includes("=")) {
      showToast("Condition must use target_id=expected_value format");
      return;
    }
    target.conditional_on = val || null;
    editor.classList.add("hidden");
    renderFieldFlags(target);
    persistManifest();
  });
  actions.append(clearBtn, saveBtn);
  editor.append(label, input, actions);
  input.focus();
}
function renderFieldFlags(target) { const root = $("field-flags"); if (!root) return; root.replaceChildren(); const requiredChip = document.createElement("span"); requiredChip.className = `field-flag${target.required ? " required" : ""}`; requiredChip.role = "button"; requiredChip.tabIndex = 0; requiredChip.textContent = target.required ? "Required at export" : "Mark required"; requiredChip.title = target.required ? "Export refuses empty values here. Click to clear." : "Export will refuse empty values here once marked."; requiredChip.addEventListener("click", () => { target.required = !target.required; renderFieldFlags(target); persistManifest(); }); root.append(requiredChip); const condChip = document.createElement("span"); condChip.className = "field-flag conditional"; condChip.role = "button"; condChip.tabIndex = 0; condChip.textContent = target.conditional_on ? `Conditional on ${target.conditional_on}` : "＋ Condition"; condChip.title = target.conditional_on ? "This field is only expected when its condition holds; click to edit or clear." : "Add a conditional_on rule (target_id=value) for this field."; condChip.addEventListener("click", () => openConditionalEditor(target)); root.append(condChip); if (target.kind === "choice") { const isSingle = target.selection_mode === "radio" || target.editable_strategy === "acroform-radio"; const modeChip = document.createElement("span"); modeChip.className = "field-flag"; modeChip.role = "button"; modeChip.tabIndex = 0; modeChip.textContent = isSingle ? "Mode: single-select" : "Mode: multi-select"; modeChip.title = "Toggle choice behavior between single-select (radio) and multi-select (checkbox)."; modeChip.addEventListener("click", () => { const nextSingle = !isSingle; target.selection_mode = nextSingle ? "radio" : "checkbox"; target.editable_strategy = nextSingle ? "acroform-radio" : "acroform-checkbox"; selectTarget(target); persistManifest(); }); root.append(modeChip); } }
const KIND_ORDER = ["text", "textarea", "date", "choice", "image", "signature", "composite"];

function nudgeTarget(dx, dy) {
  const target = currentTarget();
  if (!target) return;
  const next = { ...target.bbox, x: Math.round(target.bbox.x + dx), y: Math.round(target.bbox.y + dy) };
  target.bbox = clampBox(next);
  renderTargets();
  renderInspectorGeometry(target);
  clearTimeout(nudgeTarget.timer);
  nudgeTarget.timer = setTimeout(() => persistManifest(), 300);
}

function cycleFieldType() {
  const target = currentTarget();
  if (!target) return;
  const currentKind = normalizedKind(target);
  const nextIdx = (KIND_ORDER.indexOf(currentKind) + 1) % KIND_ORDER.length;
  const nextKind = KIND_ORDER[nextIdx];
  target.kind = nextKind;
  target.component = FIELD_TYPES[nextKind].label;
  target.editable_strategy = nextKind === "choice" ? "acroform-checkbox" : nextKind === "image" || nextKind === "signature" ? "visual-overlay-image" : "acroform-text";
  renderAll();
  persistManifest();
  showToast(`Type changed to ${FIELD_TYPES[nextKind].label}`);
}

function jumpPage(delta) {
  if (!state.session || !state.session.pages?.length) return;
  const total = state.session.pages.length;
  const next = Math.max(1, Math.min(total, state.page + delta));
  if (next !== state.page) {
    state.page = next;
    renderPages();
    renderCanvas();
    showToast(`Page ${next} of ${total}`);
  }
}

function focusInlineEditor() {
  const target = currentTarget();
  if (!target) return;
  const editor = $("inline-editor-layer");
  const input = editor?.querySelector("input, select, textarea");
  if (input) {
    input.focus();
    if (input.select && typeof input.select === "function") input.select();
  }
}

function batchAcceptPage(pageNumber) {
  if (!state.session) return;
  const pno = pageNumber || state.page;
  const pageTargets = activeTargets().filter((t) => t.page === pno && !isReviewed(t));
  if (!pageTargets.length) {
    showToast(`All fields on Page ${pno} are already reviewed.`);
    return;
  }
  pageTargets.forEach((t) => { t.status = "accepted"; });
  updateProgress();
  renderTargets();
  renderFieldList();
  persistManifest();
  showToast(`Accepted ${pageTargets.length} field(s) on Page ${pno}.`);
}

function batchAcceptHighConfidence(pageNumber, threshold = 0.8) {
  if (!state.session) return;
  const pno = pageNumber || state.page;
  const highConfTargets = activeTargets().filter((t) => t.page === pno && !isReviewed(t) && (t.confidence || 0) >= threshold);
  if (!highConfTargets.length) {
    showToast(`No unreviewed fields with ≥${Math.round(threshold * 100)}% confidence on Page ${pno}.`);
    return;
  }
  highConfTargets.forEach((t) => { t.status = "accepted"; });
  updateProgress();
  renderTargets();
  renderFieldList();
  persistManifest();
  showToast(`Accepted ${highConfTargets.length} high-confidence field(s) on Page ${pno}.`);
}

function nextPendingTarget() { const queue = filteredTargets().filter((target) => !isReviewed(target)); if (!queue.length) { showToast("Everything is reviewed."); return; } const index = queue.findIndex((target) => state.target && target.id === state.target.id); selectTarget(queue[(index + 1) % queue.length]); }
function prevPendingTarget() { const queue = filteredTargets().filter((target) => !isReviewed(target)); if (!queue.length) { showToast("Everything is reviewed."); return; } const index = queue.findIndex((target) => state.target && target.id === state.target.id); selectTarget(queue[(index - 1 + queue.length) % queue.length]); }
function toggleRejectCurrent() { const target = currentTarget(); if (!target) return; const restoring = target.status === "rejected"; target.status = restoring ? "pending" : "rejected"; state.filter = restoring ? "all" : "rejected"; renderAll(); selectTarget(target); persistManifest(); }
function toggleShortcutsPopover(force) { const pop = $("shortcuts-popover"); if (!pop) return; const nextHidden = force !== undefined ? !force : !pop.classList.contains("hidden"); pop.classList.toggle("hidden", nextHidden); }
document.addEventListener("keydown", (event) => {
  if (!state.session || event.metaKey || event.ctrlKey || event.altKey) return;
  const node = event.target;
  if (state.view === "extract") {
    if (event.key === "Escape") { setLabelRegionMode(false); toggleShortcutsPopover(false); return; }
    if (event.key === "?") { event.preventDefault(); toggleShortcutsPopover(); showToast("j/k: select · a: accept · c: correct · x: reject · m: not found"); return; }
    if (node && node.closest && node.closest("input, textarea, select, [contenteditable='true']")) return;
    const values = extractValues();
    if (!values.length) return;
    const index = values.findIndex((value) => value.id === state.selectedValueId);
    const selectAt = (nextIndex) => {
      const value = values[(nextIndex + values.length) % values.length];
      state.selectedValueId = value.id;
      state.page = value.page;
      renderPages();
      renderExtractionUI();
      renderCanvas();
    };
    const selected = selectedExtractValue();
    const entityType = selected ? (selected.review_entity_type || selected.entity_type) : null;
    if (event.key === "j" || event.key === "ArrowDown") { event.preventDefault(); selectAt(index < 0 ? 0 : index + 1); }
    else if (event.key === "k" || event.key === "ArrowUp") { event.preventDefault(); selectAt(index < 0 ? values.length - 1 : index - 1); }
    else if (event.key === "a" && selected) { event.preventDefault(); reviewExtractionValue(selected.id, { state: "accepted", entity_type: entityType }); }
    else if (event.key === "x" && selected) { event.preventDefault(); reviewExtractionValue(selected.id, { state: "rejected", entity_type: entityType }); }
    else if (event.key === "m" && selected) { event.preventDefault(); reviewExtractionValue(selected.id, { state: "missing", entity_type: entityType }); }
    else if (event.key === "c") { event.preventDefault(); $("extract-value-input")?.focus(); $("extract-value-input")?.select?.(); }
    return;
  }
  if (node && node.closest && node.closest("input, textarea, select, [contenteditable='true']")) return;
  if (event.key === "j") { event.preventDefault(); nextPendingTarget(); }
  else if (event.key === "k") { event.preventDefault(); prevPendingTarget(); }
  else if (event.key === "a") { event.preventDefault(); const target = currentTarget(); if (target && commitTarget(target, undefined)) nextPendingTarget(); }
  else if (event.key === "x") { event.preventDefault(); toggleRejectCurrent(); }
  else if (event.key === "r") { event.preventDefault(); cycleFieldType(); }
  else if (event.key === "ArrowUp") { event.preventDefault(); nudgeTarget(0, event.shiftKey ? -5 : -1); }
  else if (event.key === "ArrowDown") { event.preventDefault(); nudgeTarget(0, event.shiftKey ? 5 : 1); }
  else if (event.key === "ArrowLeft") { event.preventDefault(); nudgeTarget(event.shiftKey ? -5 : -1, 0); }
  else if (event.key === "ArrowRight") { event.preventDefault(); nudgeTarget(event.shiftKey ? 5 : 1, 0); }
  else if (event.key === "[") { event.preventDefault(); jumpPage(-1); }
  else if (event.key === "]") { event.preventDefault(); jumpPage(1); }
  else if (event.key === "Enter") { event.preventDefault(); focusInlineEditor(); }
  else if (event.key === "Escape") { if (state.drawMode) { setDrawMode(false); } toggleShortcutsPopover(false); }
  else if (event.key === "?") { event.preventDefault(); toggleShortcutsPopover(); showToast("j/k: navigate · a: accept · x: reject · r: type · arrows: nudge"); }
});
function renderAll() { if (!state.session) return; updateProgress(); renderPages(); renderCanvas(); renderFieldFilters(); renderExtractionUI(); if (currentTarget()) selectTarget(currentTarget()); }

$("field-search")?.addEventListener("input", (event) => {
  state.searchQuery = event.target.value || "";
  renderFieldList();
});
$("toggle-labels")?.addEventListener("click", () => {
  state.showAllLabels = !state.showAllLabels;
  $("toggle-labels").setAttribute("aria-pressed", String(state.showAllLabels));
  renderTargets();
});
$("batch-accept-page")?.addEventListener("click", () => batchAcceptPage(state.page));
$("batch-accept-high-conf")?.addEventListener("click", () => batchAcceptHighConfidence(state.page));
$("shortcuts-button")?.addEventListener("click", () => toggleShortcutsPopover());
$("close-shortcuts")?.addEventListener("click", () => toggleShortcutsPopover(false));
$("reset-session")?.addEventListener("click", () => {
  if (state.lastFile) upload(state.lastFile, { fresh: true });
});

$("field-label-input").addEventListener("change", (event) => {
  const target = currentTarget();
  if (!target) return;
  const label = event.target.value.trim();
  if (!label) {
    event.target.value = target.label;
    return;
  }
  target.label = label;
  $("field-label").textContent = label;
  renderTargets();
  renderFieldList();
  persistManifest();
});
$("field-type-select").addEventListener("change", (event) => {
  const target = currentTarget();
  if (!target) return;
  target.kind = event.target.value;
  target.component = FIELD_TYPES[target.kind].label;
  target.editable_strategy = target.kind === "choice" ? "acroform-checkbox" : target.kind === "image" || target.kind === "signature" ? "visual-overlay-image" : "acroform-text";
  renderAll();
  persistManifest();
});
["field-x", "field-y", "field-width", "field-height"].forEach((id) =>
  $(id).addEventListener("change", () => {
    const target = currentTarget();
    if (!target) return;
    target.bbox = clampBox({
      x: Number($("field-x").value),
      y: Number($("field-y").value),
      width: Number($("field-width").value),
      height: Number($("field-height").value),
    });
    renderTargets();
    renderInspectorGeometry(target);
    persistManifest();
  })
);
$("field-confirmed").addEventListener("change", (event) => {
  const target = currentTarget();
  if (!target) return;

  if (event.target.checked) {
    const committed = commitTarget(target, valueFor(target));
    if (!committed) {
      event.target.checked = false;
      return;
    }
    return;
  }

  target.status = "pending";
  updateProgress();
  renderTargets();
  renderFieldList();
  persistManifest();
});
$("reject-target").addEventListener("click", () => {
  const target = currentTarget();
  if (!target) return;
  const restoring = target.status === "rejected";
  target.status = restoring ? "pending" : "rejected";
  state.filter = restoring ? "all" : "rejected";
  renderAll();
  selectTarget(target);
  persistManifest();
  showToast(restoring ? "Target restored for review." : "Target rejected. It remains recoverable in the review manifest.");
});
$("page-stage").addEventListener("pointerdown", (event) => { if (state.view === "extract" && state.labelRegionMode) { if (event.target.closest("button")) return; event.preventDefault(); state.regionDraft = { start: pdfPoint(event), current: pdfPoint(event) }; return; } if (!state.drawMode || event.target.closest("button")) return; event.preventDefault(); state.drag = { mode: "draw", start: pdfPoint(event), current: pdfPoint(event), moved: false }; }); $("page-stage").addEventListener("pointermove", (event) => { if (state.regionDraft) { state.regionDraft.current = pdfPoint(event); const start = state.regionDraft.start; const current = state.regionDraft.current; const box = { x: Math.min(start.x, current.x), y: Math.min(start.y, current.y), width: Math.abs(current.x - start.x), height: Math.abs(current.y - start.y) }; const preview = $("region-preview") || document.createElement("div"); preview.id = "region-preview"; preview.className = "region-preview"; applyBox(preview, box, pageScale().x, pageScale().y); $("extraction-layer").append(preview); return; } if (!state.drag || state.drag.mode !== "draw") return; state.drag.current = pdfPoint(event); state.drag.moved = true; const start = state.drag.start; const current = state.drag.current; const box = { x: Math.min(start.x, current.x), y: Math.min(start.y, current.y), width: Math.abs(current.x - start.x), height: Math.abs(current.y - start.y) }; const preview = $("draw-preview") || document.createElement("div"); preview.id = "draw-preview"; preview.className = "draw-preview"; applyBox(preview, box, pageScale().x, pageScale().y); $("target-layer").append(preview); }); $("page-stage").addEventListener("pointerup", () => { if (state.regionDraft) { const { start, current } = state.regionDraft; state.regionDraft = null; $("region-preview")?.remove(); const box = { x: Math.min(start.x, current.x), y: Math.min(start.y, current.y), width: Math.abs(current.x - start.x), height: Math.abs(current.y - start.y) }; if (box.width >= 8 && box.height >= 8) openManualLabelForm(box); else showToast("Drag a larger region to label"); return; } if (!state.drag || state.drag.mode !== "draw") return; const { start, current } = state.drag; state.drag = null; $("draw-preview")?.remove(); const box = { x: Math.min(start.x, current.x), y: Math.min(start.y, current.y), width: Math.abs(current.x - start.x), height: Math.abs(current.y - start.y) }; if (box.width >= 8 && box.height >= 8) addManualTarget(box); else showToast("Drag a larger rectangle to add a target"); }); $("add-target").addEventListener("click", () => { setDrawMode(!state.drawMode); });
async function upload(file, options = {}) { $("upload-error").classList.add("hidden"); if (!file) return; if (file.size > 25 * 1024 * 1024) { displayError("PDF exceeds the 25 MB upload limit"); return; } state.lastFile = file; const body = new FormData(); body.append("file", file); $("drop-zone").classList.add("loading"); const endpoint = options.fresh ? "/api/sessions?fresh=true" : "/api/sessions"; try { const response = await fetch(endpoint, { method: "POST", body }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || "Upload failed"); state.session = { ...data, targets: data.manifest.targets }; state.manifestRevision = data.manifest.revision; state.page = 1; state.target = null; state.values = {}; state.filter = "all"; state.searchQuery = ""; state.view = "fields"; state.extractFilter = "all"; state.selectedValueId = null; state.labels = { examples: [], families: [] }; if ($("field-search")) $("field-search").value = ""; $("welcome").classList.add("hidden"); $("workspace").classList.remove("hidden"); $("empty-inspector").classList.remove("hidden"); $("field-inspector").classList.add("hidden"); $("file-name").textContent = data.filename; renderAll();
fetchLabels();
if (data.resumed) fetchLabels();
showToast(options.fresh ? "Session reset to initial detector output." : data.resumed ? "Resumed saved review session." : data.signature_observations?.length ? "PDF analyzed. Signature audit is ready for review." : "PDF analyzed. Review the highlighted targets."); } catch (error) { displayError(error.message); } finally { $("drop-zone").classList.remove("loading"); } }
async function exportPdf() { if (!state.session) return; const pending = activeTargets().filter((target) => !isReviewed(target)).length; if (pending) { showToast(`Review ${pending} target${pending === 1 ? "" : "s"} before export`); state.filter = "review"; renderFieldFilters(); renderFieldList(); return; } const button = $("export-button"); button.disabled = true; button.textContent = "Preparing…"; try { await state.saveChain; const values = Object.fromEntries(activeTargets().filter((target) => state.values[target.id] !== undefined).map((target) => [target.id, state.values[target.id]])); const response = await fetch(`/api/sessions/${state.session.session_id}/export`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ values }) }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || "Export failed"); const downloadPath = data.download_url; if (typeof downloadPath !== "string" || !downloadPath.startsWith("/api/sessions/") || downloadPath.includes("//")) throw new Error("Export download must be a same-origin API path"); const valuesLink = $("values-link"); if (typeof data.values_url === "string" && data.values_url.startsWith("/api/sessions/")) { valuesLink.href = data.values_url; valuesLink.classList.remove("hidden"); } window.location.assign(downloadPath); } catch (error) { showToast(error.message); } finally { button.disabled = false; button.textContent = "Export PDF"; } }
$("pdf-input").addEventListener("change", (event) => upload(event.target.files?.[0])); const dropZone = $("drop-zone"); ["dragenter", "dragover"].forEach((name) => dropZone.addEventListener(name, (event) => { event.preventDefault(); dropZone.classList.add("dragging"); })); ["dragleave", "drop"].forEach((name) => dropZone.addEventListener(name, (event) => { event.preventDefault(); dropZone.classList.remove("dragging"); })); dropZone.addEventListener("drop", (event) => upload(event.dataTransfer.files?.[0])); $("new-document").addEventListener("click", () => { state.session = null; state.target = null; state.values = {}; state.filter = "all"; state.searchQuery = ""; state.drawMode = false; state.view = "fields"; state.extractFilter = "all"; state.selectedValueId = null; $("workspace").classList.add("hidden"); $("welcome").classList.remove("hidden"); $("pdf-input").value = ""; $("values-link").classList.add("hidden"); $("security-pill")?.classList.add("hidden"); }); $("zoom-in").addEventListener("click", () => { state.zoom = Math.min(1.5, +(state.zoom + .1).toFixed(2)); renderCanvas(); }); $("zoom-out").addEventListener("click", () => { state.zoom = Math.max(.6, +(state.zoom - .1).toFixed(2)); renderCanvas(); }); $("zoom-fit")?.addEventListener("click", () => { state.zoom = 1; renderCanvas(); }); $("export-button").addEventListener("click", exportPdf);
$("view-fields-tab")?.addEventListener("click", () => setView("fields"));
$("view-extract-tab")?.addEventListener("click", () => setView("extract"));
$("extract-apply-settings")?.addEventListener("click", applyExtractionSettings);
$("extract-label-region")?.addEventListener("click", () => setLabelRegionMode(!state.labelRegionMode));
window.__fieldroom = { state, upload, selectTarget, persistManifest, setView };
const pageImage = $("page-image");
if (pageImage && "ResizeObserver" in window) {
  new ResizeObserver(() => {
    if (state.session && pageImage.getBoundingClientRect().width > 0) renderTargets();
  }).observe(pageImage);
}
