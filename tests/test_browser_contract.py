from pathlib import Path


ROOT = Path(__file__).parents[1]
APP = (ROOT / "browser" / "app.js").read_text(encoding="utf-8")
STYLES = (ROOT / "browser" / "styles.css").read_text(encoding="utf-8")


def test_browser_represents_zero_targets_as_abstention_with_manual_recovery():
    assert 'No editable targets found' in APP
    assert 'Draw a field manually' in APP
    assert 'setDrawMode(true)' in APP
    assert 'hasTargets ? `${percent}% reviewed` : "No editable targets found"' in APP


def test_browser_choice_taxonomy_keeps_behavior_as_a_subtype():
    assert 'label: "Choice", subtype: singleSelect ? "single-select" : "multi-select"' in APP
    assert '· ${type.subtype}' in APP
    assert 'Radio' not in APP.split('function fieldType', 1)[1].split('function sourceLabel', 1)[0]


def test_browser_names_composite_groups_from_semantic_labels():
    for label in ("Constituency group", "Address group", "Identity group", "Date + place group"):
        assert label in APP
    assert ".field-list-empty.no-targets" in STYLES


def test_browser_groups_use_perimeter_highlight_without_filled_child_boxes():
    assert ".target.target-grid { border:1px solid" in STYLES
    assert ".target.target-structured { border:1px solid" in STYLES
    assert ".target.target-grid .grid-region { position:absolute; border:0; background:transparent" in STYLES
    assert ".target.target-structured .option-region { position:absolute; border:0; background:transparent" in STYLES


def test_browser_review_targets_do_not_paint_over_source_document():
    assert ".target { position:absolute; display:flex; align-items:flex-start; justify-content:flex-start; padding:0; border:1px solid" in STYLES
    assert ".target.review { border-color:rgba(203,139,22,.68); background:transparent; }" in STYLES
    assert ".target:hover,.target.selected { border-color:rgba(23,107,98,.7); background:rgba(23,107,98,.02); box-shadow:none; }" in STYLES


def test_browser_review_triage_has_keyboard_flow_and_confidence_queue():
    assert 'document.addEventListener("keydown"' in APP
    assert "nextPendingTarget" in APP
    assert 'event.key === "j"' in APP
    assert 'event.key === "a"' in APP
    assert 'event.key === "x"' in APP
    assert 'state.sortMode === "confidence" ? "Worst confidence first" : "Document order"' in APP
    assert "(a.confidence - b.confidence)" in APP
    # Editing must never be hijacked: keys are ignored inside form controls.
    assert "node.closest(\"input, textarea, select, [contenteditable='true']\")" in APP
    assert ".filter-button.sort-toggle" in STYLES


def test_browser_surface_required_and_conditional_field_governance():
    assert 'id="field-flags"' in (ROOT / "browser" / "index.html").read_text(encoding="utf-8")
    assert "Mark required" in APP
    assert "Required at export" in APP
    assert "Conditional on" in APP
    assert ".field-flag.required" in STYLES


def test_browser_offers_values_download_after_export():
    assert 'id="values-link"' in (ROOT / "browser" / "index.html").read_text(encoding="utf-8")
    assert "data.values_url" in APP
    assert ".values-link.hidden" in STYLES


def test_browser_defines_all_critical_layout_and_component_styles():
    required_selectors = (
        ".canvas-column",
        ".canvas-toolbar",
        ".toolbar-actions",
        ".primary-button",
        ".secondary-button",
        ".canvas-scroll",
        "#page-image",
        ".inspector",
        ".empty-inspector",
        ".inspector-icon",
        ".control-label",
        ".control-input",
        ".field-meta",
        ".kind-pill",
        ".check-row",
        ".toast",
        ".security-pill",
        ".session-banner",
        ".governance-links",
        ".artifact-link",
        ".shortcuts-popover",
    )
    for selector in required_selectors:
        assert selector in STYLES, f"Missing CSS rule for {selector}"


def test_browser_exposes_review_governance_links_and_session_reset():
    html = (ROOT / "browser" / "index.html").read_text(encoding="utf-8")
    assert 'id="candidates-link"' in html
    assert 'id="receipts-link"' in html
    assert 'id="reset-session"' in html
    assert 'id="field-search"' in html
    assert "/api/sessions?fresh=true" in APP
    assert "review-candidates.jsonl" in APP
    assert "review-receipts.jsonl" in APP
    assert 'event.key === "k"' in APP
    assert "prevPendingTarget" in APP
    assert "openConditionalEditor" in APP
    assert "ctx.clearRect(0, 0, canvas.width, canvas.height)" in APP


def test_browser_keyboard_triage_shortcuts_cover_nudge_cycle_and_page_jump():
    assert "nudgeTarget" in APP
    assert 'event.key === "r"' in APP
    assert "cycleFieldType" in APP
    assert 'event.key === "ArrowUp"' in APP
    assert 'event.key === "ArrowDown"' in APP
    assert 'event.key === "ArrowLeft"' in APP
    assert 'event.key === "ArrowRight"' in APP
    assert 'event.key === "["' in APP
    assert 'event.key === "]"' in APP
    assert 'event.key === "Enter"' in APP
    assert "focusInlineEditor" in APP


def test_browser_batch_review_operations_support_page_and_confidence_bulk_actions():
    html = (ROOT / "browser" / "index.html").read_text(encoding="utf-8")
    assert 'id="batch-accept-page"' in html
    assert 'id="batch-accept-high-conf"' in html
    assert "batchAcceptPage" in APP
    assert "batchAcceptHighConfidence" in APP




def test_browser_extraction_supports_presets_family_rules_examples_and_csv():
    html = (ROOT / "browser" / "index.html").read_text(encoding="utf-8")
    assert 'id="extract-preset"' in html
    assert 'id="extract-family"' in html
    assert 'id="extract-apply-settings"' in html
    assert 'id="extract-preset-fields"' in html
    assert 'id="extract-examples-list"' in html
    assert 'id="labels-export-link"' in html
    assert 'id="extraction-csv-link"' in html
    assert 'value="invoice_receipt"' in html
    assert 'value="report"' in html
    assert "applyExtractionSettings" in APP
    assert "/extraction/settings" in APP
    assert "/extraction/export.csv" in APP
    assert "/api/extraction-labels" in APP
    assert "saveExtractionExample" in APP
    assert "deleteExtractionExample" in APP
    assert "fetchLabels" in APP
    assert "renderPresetFields" in APP
    assert "Preset · ${preset.label || preset.name}" in APP
    assert "Found" in APP and "Not found" in APP and "Multiple" in APP
    assert "Save example" in APP
    assert "This document family" in APP
    assert "This document only" in APP
    assert '"name", "text"' in APP
    assert ".extract-settings" in STYLES
    assert ".preset-row" in STYLES
    assert ".preset-state.ambiguous" in STYLES
    assert ".extract-examples-list" in STYLES


def test_browser_extraction_supports_line_items_manual_region_labels_and_keyboard():
    html = (ROOT / "browser" / "index.html").read_text(encoding="utf-8")
    assert 'id="extract-line-items"' in html
    assert 'id="extract-label-region"' in html
    assert 'id="manual-label-form"' in html
    assert "j</kbd>/<kbd>k</kbd> select" in html
    assert "renderLineItems" in APP
    assert "setLabelRegionMode" in APP
    assert "openManualLabelForm" in APP
    assert "saveManualLabel" in APP
    assert "state.labelRegionMode" in APP
    assert "manual.region.v1" not in APP  # the server owns the manual method label
    assert "approved_value: value" in APP
    assert 'if (state.view === "extract") {' in APP
    assert 'event.key === "ArrowDown"' in APP
    assert 'event.key === "m" && selected' in APP
    assert 'event.key === "c"' in APP
    assert "${item.description}" in APP or "item.description ||" in APP
    assert ".line-items" in STYLES
    assert ".line-item-row" in STYLES
    assert ".manual-label-form" in STYLES
    assert ".region-preview" in STYLES


def test_browser_extraction_overlays_use_exact_source_boxes_and_follow_layout():
    assert "applyValueBox" in APP
    assert "applyValueBox(box, value.bbox, scaleX, scaleY)" in APP
    assert "Math.max(4, box.width * scaleX)" in APP
    assert "Math.max(4, box.height * scaleY)" in APP
    assert "image.getBoundingClientRect()" in APP
    assert "new ResizeObserver" in APP
    assert "pageImage.getBoundingClientRect().width > 0" in APP

