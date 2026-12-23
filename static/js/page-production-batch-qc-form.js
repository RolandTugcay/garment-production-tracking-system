//=========================== INSPECTION QUANTITY LIMIT ===========================
// The inspection quantity may not be 0/negative and may not exceed the quantity
// of the selected PO item (color/size line). The max comes from
// data-item-quantity on the selected <option> of #purchase-order-item-id and is
// applied to #inspection-quantity. Invalid entries are rejected as they are
// typed and a message is shown below the field.

(function () {
    const poItemSelect = document.getElementById("purchase-order-item-id");
    const quantityInput = document.getElementById("inspection-quantity");

    if (!poItemSelect || !quantityInput) {
        return;
    }

    // Reinspection mode: the quantity is locked to the parent's rejected
    // quantity (the PO item is disabled too), so the remaining-quantity
    // clamping below does not apply.
    if (document.getElementById("inspection-type")?.value === "Reinspection") {
        return;
    }

    // View-inspection mode: the quantity is already saved and locked; the
    // max guard must not run (its message would flag the stored value).
    if ((document.getElementById("inspection-id")?.value || "").trim() !== "") {
        return;
    }

    // Message element below the field; created once, hidden by default.
    let messageEl = document.getElementById("inspection-quantity-message");
    if (!messageEl) {
        messageEl = document.createElement("div");
        messageEl.id = "inspection-quantity-message";
        messageEl.className = "form-text fs-7 text-danger d-none";
        quantityInput.insertAdjacentElement("afterend", messageEl);
    }

    function selectedMax() {
        const selectedOption = poItemSelect.selectedOptions[0];
        const maxQuantity = selectedOption ? Number(selectedOption.dataset.itemRemQty) : NaN;
        return !maxQuantity || Number.isNaN(maxQuantity) ? null : maxQuantity;
    }

    function showMessage(text) {
        messageEl.textContent = text;
        messageEl.classList.remove("d-none");
    }

    function hideMessage() {
        messageEl.classList.add("d-none");
    }

    function applyQuantityMax() {
        const maxQuantity = selectedMax();

        if (maxQuantity === null) {
            // No PO item selected (or option carries no quantity): uncap the field
            // and leave validation to the required/empty check.
            quantityInput.removeAttribute("max");
            hideMessage();
            return;
        }

        quantityInput.max = maxQuantity;

        // Clamp an existing value that already exceeds the new max.
        if (quantityInput.value !== "" && Number(quantityInput.value) > maxQuantity) {
            quantityInput.value = maxQuantity;
            showMessage(`Quantity cannot exceed ${maxQuantity} (selected line quantity).`);
            return;
        }

        hideMessage();
    }

    // Reject 0, negatives, and values above max as they are typed.
    quantityInput.addEventListener("input", function () {
        if (this.value === "") {
            hideMessage();
            return;
        }

        const value = Number(this.value);
        const maxQuantity = selectedMax();

        if (!Number.isInteger(value) || value < 1) {
            showMessage("Quantity must be a whole number of at least 1.");
            // Revert to the last valid value (or empty).
            this.value = this.dataset.lastValid || "";
            return;
        }

        if (maxQuantity !== null && value > maxQuantity) {
            showMessage(`Quantity cannot exceed ${maxQuantity} (remaining line quantity).`);
            this.value = this.dataset.lastValid || "";
            return;
        }

        hideMessage();
        this.dataset.lastValid = this.value;
    });

    poItemSelect.addEventListener("change", applyQuantityMax);

    // Apply on load (edit mode: the PO item is preselected).
    applyQuantityMax();
})();

//=========================== INSPECTED-AT CONFIRMATION POPUP ===========================
// Clicking the read-only Inspected At field asks the user to confirm before
// proceeding (the inspection is already saved at that point).

(function () {
    const inspectedAtInput = document.getElementById("inspection-inspected-at");
    const confirmMessage = document.getElementById("inspection-inspected-at-confirm");

    if (!inspectedAtInput) {
        return;
    }

    inspectedAtInput.addEventListener("click", () => {
        const confirmed = window.confirm(
            "This inspection is already saved. Proceed with the inspection dated "
            + inspectedAtInput.value + "?"
        );
        if (confirmMessage) {
            confirmMessage.classList.toggle("d-none", confirmed);
        }
    });
})();

//=========================== REJECTIONS TABLE ===========================
// Mirrors the purchase order line items pattern:
// - Inspection not yet saved: rows are created/saved/deleted locally with
//   per-row Save and Remove buttons; a new row can only be added once the
//   current row is saved (row gating).
// - Inspection saved: rows are persisted records; each row has a Void button
//   that opens the void-reason modal with a textarea.

(function () {
    const rejectionsTable = document.getElementById("rejections-table");
    const rejectionsBody = document.getElementById("rejections-table-body");
    const addRejectionButton = document.getElementById("btn-add-rejection");
    const inspectionIdInput = document.getElementById("inspection-id");

    if (!rejectionsTable || !rejectionsBody || !addRejectionButton) {
        return;
    }

    const inspectionSaved = Boolean((inspectionIdInput?.value || "").trim());
    const form = rejectionsTable.closest("form");
    const newRejectionsInput = document.getElementById("new-rejections");
    const poItemSelect = document.getElementById("purchase-order-item-id");
    const quantityInput = document.getElementById("inspection-quantity");

    // Option lists for building job assignment lines client-side (mirrors the
    // server-rendered dropdowns; the panel embeds them as JSON).
    const jobsDataEl = document.getElementById("rejection-jobs-data");
    let workerOptionsHtml = "";
    let jobOptionsHtml = "";
    if (jobsDataEl) {
        try {
            const jobsData = JSON.parse(jobsDataEl.textContent);
            workerOptionsHtml = (jobsData.workers || []).map(
                (w) => `<option value="${w.id}">${w.label}</option>`
            ).join("");
            jobOptionsHtml = (jobsData.jobs || []).map(
                (j) => `<option value="${j.id}">${j.label}</option>`
            ).join("");
        } catch (e) {
            console.warn("Could not parse rejection jobs data", e);
        }
    }

    const getRows = () =>
        Array.from(rejectionsBody.querySelectorAll("tr[data-row-saved]:not(#rejection-template-row)"));
    const getRowField = (row, name) => row.querySelector(`[name="${name}"]`);
    let currentRow = getRows().at(-1) || null;

    // Detect "add rejections to saved inspection" mode: inspection is saved,
    // inspector owns it, not yet re-inspected. In this mode we allow adding
    // new rejection rows (staged locally) while keeping existing rows locked.
    const addRejectionsMode =
        inspectionSaved &&
        document.getElementById("btn-save-rejections") !== null;

    // A row is complete when the quantity is filled in. Job assignments
    // (worker + job + reason) are optional lines managed in the panel.
    const rowIsComplete = (row) =>
        Boolean(getRowField(row, "rejection_quantity")?.value);

    // ---- Job assignment panel helpers ----
    // Each rejection row has a sibling <tr data-jobs-row> with assignment
    // lines. Unsaved rows keep editable worker/job selects + reason inputs;
    // saved rows (inspection saved) render read-only lines with void buttons.
    const getJobsRow = (row) => row.nextElementSibling;

    const getJobLines = (row) => {
        const jobsRow = getJobsRow(row);
        return jobsRow
            ? Array.from(jobsRow.querySelectorAll("[data-job-line]"))
            : [];
    };

    // Read the staged assignments of a row (unsaved editing mode): each line
    // holds select[name='job_worker_id'], select[name='job_garment_job_id'],
    // input[name='job_reason'].
    const readStagedJobs = (row) =>
        getJobLines(row).map((line) => ({
            worker_id: line.querySelector("select[name='job_worker_id']")?.value || "",
            garment_job_id: line.querySelector("select[name='job_garment_job_id']")?.value || "",
            reason: line.querySelector("input[name='job_reason']")?.value.trim() || "",
        })).filter((j) => j.worker_id && j.garment_job_id);

    // Refresh the chip count + summary on the main row.
    const refreshJobsChip = (row) => {
        const count = getJobLines(row).filter((line) => {
            const w = line.querySelector("select[name='job_worker_id']");
            const j = line.querySelector("select[name='job_garment_job_id']");
            // Saved (read-only) lines carry inputs, not selects.
            if (w && j) return w.value && j.value;
            return Boolean(line.querySelector("input[name='rejection_job_id']")?.value);
        }).length;
        const chip = row.querySelector("[data-jobs-count]");
        if (chip) chip.textContent = String(count);
    };

    // Toggle panel visibility.
    rejectionsBody.addEventListener("click", (event) => {
        const toggle = event.target.closest("[data-jobs-toggle]");
        if (!toggle) return;
        const row = toggle.closest("tr[data-row-saved]");
        const jobsRow = getJobsRow(row);
        if (!jobsRow) return;
        const show = jobsRow.hidden;
        jobsRow.hidden = !show;
        toggle.setAttribute("aria-expanded", show ? "true" : "false");
        // Rotate the chevron while the panel is open.
        toggle.querySelector("i")?.classList.toggle("rotate-90", show);
    });

    // Add / remove assignment lines when inspection inputs and the
    // rejection row are both filled (but not yet saved to the database).
    // Disable otherwise — match the main add-rejection gating logic.
    rejectionsBody.addEventListener("click", (event) => {
        const addBtn = event.target.closest("[data-jobs-add]");
        if (addBtn && !addBtn.hidden) {
            const jobsRow = addBtn.closest("tr[data-jobs-row]");
            const row = jobsRow?.previousElementSibling;
            // Disable if no row exists.
            if (!row) return;
            // In addRejectionsMode, inspection inputs are locked but we already
            // validated them when the inspection was originally saved.
            // Allow adding job assignments if inspection is saved OR inputs are filled.
            if (!addRejectionsMode) {
                const poSelected = poItemSelect.selectedOptions[0] && poItemSelect.selectedOptions[0].value !== "";
                const qtyEntered = quantityInput.value.trim() !== "";
                if (!poSelected || !qtyEntered) return;
            }
            // Also disable if the rejection row quantity is 0 or empty.
            const rejQtyInput = row.querySelector("input[name='rejection_quantity']");
            const rejQty = rejQtyInput?.value?.trim();
            if (!rejQty || rejQty === "0") return;

            const line = document.createElement("div");
            line.className = "d-flex flex-wrap align-items-center gap-2 mb-2";
            line.dataset.jobLine = "";
            line.innerHTML =
                '<select class="form-select form-select-sm fs-7" style="width: 320px;" name="job_worker_id">' +
                '<option value="">-- No worker selected --</option>' +
                workerOptionsHtml +
                "</select>" +
                '<select class="form-select form-select-sm fs-7" style="width: 220px;" name="job_garment_job_id">' +
                '<option value="">-- No job selected --</option>' +
                jobOptionsHtml +
                "</select>" +
                '<input type="text" class="form-control form-control-sm fs-7" style="width: 200px;" name="job_reason" maxlength="50" placeholder="Reason (optional)">' +
                '<button type="button" class="btn btn-sm btn-outline-danger" data-jobs-remove aria-label="Remove assignment">&times;</button>';
            jobsRow.querySelector("[data-jobs-panel]").appendChild(line);
            refreshJobsChip(row);
            return;
        }

        const removeBtn = event.target.closest("[data-jobs-remove]");
        if (removeBtn) {
            const line = removeBtn.closest("[data-job-line]");
            const jobsRow = removeBtn.closest("tr[data-jobs-row]");
            const row = jobsRow?.previousElementSibling;
            // Assignments can be removed until the inspection is saved in the
            // database; a locally-saved row is still editable.
            // In addRejectionsMode, locally-saved rows remain editable.
            if (inspectionSaved && !addRejectionsMode) return;
            line?.remove();
            if (row) refreshJobsChip(row);
        }
    });

    // Validation state per row: track last valid quantity value
    const rowValidQuantities = {};

    // Helper: find the message element for a rejection quantity field
    function findQuantityMessage(row) {
        const id = row.querySelector("input[name='rejection_quantity']")?.id;
        if (!id) return null;
        return document.getElementById(`rejection-quantity-message-${id}`);
    }

    // Helper: show error message below a rejection quantity field
    function showQuantityMessage(messageEl, text) {
        messageEl.textContent = text;
        messageEl.classList.remove("d-none");
    }

    // Helper: hide error message
    function hideQuantityMessage(messageEl) {
        messageEl.classList.add("d-none");
    }

    // Update row editability, button states, and add-row availability.
    // Declared with let so the add-button gating block below can wrap it.
    let refreshRejections = () => {
        const rows = getRows();

        rows.forEach((row) => {
            const saved = row.dataset.rowSaved === "true";
            const voidButton = row.querySelector("[data-row-void]");
            const saveButton = row.querySelector("[data-row-save]");
            const removeButton = row.querySelector("[data-row-remove]");

            if (inspectionSaved && !addRejectionsMode) {
                // Persisted rejections (view mode, no additions): only void is available, fields locked.
                // Job assignment read-only lines keep their void buttons.
                row.querySelectorAll("select, input:not([name='rejection_id']):not([name='rejection_jobs_json'])").forEach((field) => {
                    field.disabled = true;
                });
                // Enable the Jobs toggle so users can view (and void) the
                // rejection's saved job assignments.
                const jobsToggle = row.querySelector("[data-jobs-toggle]");
                if (jobsToggle) {
                    jobsToggle.disabled = false;
                }
                // Disable void button if this rejection is already voided.
                // The template pre-disables the button for Users who are not
                // the inspector or when the inspection has a re-inspection;
                // respect that state instead of re-enabling it.
                const alreadyVoided = row.querySelector("input[name='rejection_voided_at']")?.value?.trim() !== "";
                if (voidButton && !voidButton.disabled) {
                    voidButton.disabled = !saved || alreadyVoided;
                }
            } else if (addRejectionsMode) {
                // Add-rejections mode: existing saved rows (from DB) stay locked with void;
                // newly added rows (rowSaved=false) are editable with save/remove.
                if (saved) {
                    // DB-saved row: lock fields, enable jobs toggle, keep void button
                    row.querySelectorAll("select, input:not([name='rejection_id']):not([name='rejection_jobs_json'])").forEach((field) => {
                        field.disabled = true;
                    });
                    const jobsToggle = row.querySelector("[data-jobs-toggle]");
                    if (jobsToggle) {
                        jobsToggle.disabled = false;
                    }
                    const alreadyVoided = row.querySelector("input[name='rejection_voided_at']")?.value?.trim() !== "";
                    if (voidButton && !voidButton.disabled) {
                        voidButton.disabled = !saved || alreadyVoided;
                    }
                    if (saveButton) saveButton.disabled = true;
                    if (removeButton) removeButton.disabled = true;
                } else {
                    // Locally added row: editable (quantity, notes, jobs panel)
                    row.querySelectorAll(
                        "select, input:not([name='rejection_id']):not([name='rejection_code']):not([name='rejection_void_request_by']):not([name='rejection_void_requested_at']):not([name='rejection_voided_by']):not([name='rejection_voided_at']):not([name='rejection_void_reason']):not([name='rejection_jobs_json'])",
                    ).forEach((field) => {
                        field.disabled = false;
                    });
                    const jobsRow = getJobsRow(row);
                    if (jobsRow) {
                        jobsRow.querySelectorAll("[data-jobs-add]").forEach((btn) => {
                            btn.hidden = false;
                        });
                        const jobsToggle = row.querySelector("[data-jobs-toggle]");
                        if (jobsToggle) {
                            jobsToggle.disabled = false;
                        }
                        jobsRow.querySelectorAll("[data-job-line] select, [data-job-line] input[name='job_reason']").forEach((field) => {
                            field.disabled = false;
                        });
                    }
                    if (saveButton) saveButton.disabled = !rowIsComplete(row);
                    if (removeButton) removeButton.disabled = false;
                }
            } else {
                // Unsaved inspection: edit/delete locally; saved rows lock their fields.
                // Voided By / Voided At / Void Reason stay disabled at all times —
                // they are never manually entered.
                row.querySelectorAll(
                    "select, input:not([name='rejection_id']):not([name='rejection_code']):not([name='rejection_void_request_by']):not([name='rejection_void_requested_at']):not([name='rejection_voided_by']):not([name='rejection_voided_at']):not([name='rejection_void_reason']):not([name='rejection_jobs_json'])",
                ).forEach((field) => {
                    field.disabled = saved;
                });
                // Job assignment panel: the add button shows only once the
                // rejection row is saved in the table (not in the database);
                // the Jobs toggle enables at the same point. DB-saved rows
                // (inspection saved) keep the toggle for voiding but hide add.
                const jobsRow = getJobsRow(row);
                if (jobsRow) {
                    jobsRow.querySelectorAll("[data-jobs-add]").forEach((btn) => {
                        btn.hidden = !saved || inspectionSaved;
                    });
                    const jobsToggle = row.querySelector("[data-jobs-toggle]");
                    if (jobsToggle) {
                        jobsToggle.disabled = inspectionSaved ? false : !saved;
                    }
                    // Job line fields follow the row's saved state both ways.
                    if (!inspectionSaved) {
                        jobsRow.querySelectorAll("[data-job-line] select, [data-job-line] input[name='job_reason']").forEach((field) => {
                            field.disabled = saved;
                        });
                    }
                }
                if (saveButton) saveButton.disabled = saved || !rowIsComplete(row);
                if (removeButton) removeButton.disabled = false;
            }
        });

        // Row gating: a new row may only be added when the last row is saved.
        // In addRejectionsMode, we also allow adding if the last row is saved
        // (whether it's a DB row or a locally saved row).
        const lastRow = rows.at(-1);
        addRejectionButton.disabled = !(
            lastRow && lastRow.dataset.rowSaved === "true"
        );
    };

    // Add a rejection row cloned from the template row.
    addRejectionButton.addEventListener("click", () => {
        if (addRejectionButton.disabled) return;

        // In addRejectionsMode, use the dedicated hidden template row.
        // Otherwise, clone the first visible row (new inspection mode).
        let templateRow;
        let templateJobsRow;
        if (addRejectionsMode) {
            templateRow = document.getElementById("rejection-template-row");
            templateJobsRow = document.getElementById("rejection-template-jobs-row");
            if (!templateRow || !templateJobsRow) {
                console.warn("Add-rejections template rows not found");
                return;
            }
        } else {
            const rows = getRows();
            templateRow = rows[0];
            if (!templateRow) return;
            templateJobsRow = templateRow.nextElementSibling?.matches?.("tr[data-jobs-row]")
                ? templateRow.nextElementSibling
                : null;
        }

        const newRow = templateRow.cloneNode(true);
        newRow.removeAttribute("id"); // remove template id
        newRow.hidden = false; // make visible
        newRow.dataset.rowSaved = "false";

        newRow.querySelectorAll("input[name='rejection_id']").forEach((input) => {
            input.value = "";
        });
        newRow.querySelectorAll("select").forEach((select) => {
            select.value = "";
        });
        newRow.querySelectorAll("input[name='rejection_code']").forEach((input) => {
            input.value = "";
        });
        newRow.querySelectorAll("input[name='rejection_quantity'], input[name='rejection_notes'], input[name='rejection_voided_at']").forEach((input) => {
            input.value = "";
        });

        // cloneNode(true) on the row alone does not clone the jobs panel
        // (it lives in a sibling <tr data-jobs-row>): clone it separately so
        // the new row gets its own panel, then reset it — the copied toggle
        // also carries the template row's job count text ("2 job(s)").
        rejectionsBody.appendChild(newRow);
        if (templateJobsRow) {
            const freshJobsRow = templateJobsRow.cloneNode(true);
            freshJobsRow.removeAttribute("id");
            freshJobsRow.hidden = true;
            freshJobsRow.querySelectorAll("[data-job-line]").forEach((line) => line.remove());
            freshJobsRow.querySelectorAll("input[name='rejection_job_id']").forEach((input) => input.remove());
            const details = freshJobsRow.querySelector("[data-job-void-details]");
            if (details) details.value = "";
            freshJobsRow.querySelectorAll("[data-jobs-add]").forEach((btn) => { btn.hidden = true; });
            newRow.after(freshJobsRow);
        }

        // Reset the toggle: no assignments yet, so it stays disabled at 0.
        const newToggle = newRow.querySelector("[data-jobs-toggle]");
        if (newToggle) {
            newToggle.disabled = true;
            newToggle.setAttribute("aria-expanded", "false");
            const count = newToggle.querySelector("[data-jobs-count]");
            if (count) count.textContent = "0";
        }

        currentRow = newRow;
        refreshRejections();
    });

    // Save (local) or remove (local) rows when the inspection is not yet saved.
    rejectionsBody.addEventListener("click", (event) => {
        const saveButton = event.target.closest("[data-row-save]");
        const removeButton = event.target.closest("[data-row-remove]");

        if (saveButton && !saveButton.disabled) {
            const row = saveButton.closest("tr[data-row-saved]");
            if (!row) return;

            if (addRejectionsMode) {
                // In add-rejections mode: don't mark as rowSaved=true.
                // Keep it staged (rowSaved=false) so the final Save Rejections collects it.
                // Just disable editing to lock the row.
                row.querySelectorAll(
                    "select, input:not([name='rejection_id']):not([name='rejection_code']):not([name='rejection_void_request_by']):not([name='rejection_void_requested_at']):not([name='rejection_voided_by']):not([name='rejection_voided_at']):not([name='rejection_void_reason']):not([name='rejection_jobs_json'])",
                ).forEach((field) => {
                    field.disabled = true;
                });
                const jobsRow = row.nextElementSibling?.matches?.("tr[data-jobs-row]")
                    ? row.nextElementSibling
                    : null;
                if (jobsRow) {
                    jobsRow.querySelectorAll("[data-jobs-add]").forEach((btn) => { btn.hidden = true; });
                    jobsRow.querySelectorAll("[data-job-line] select, [data-job-line] input[name='job_reason']").forEach((field) => { field.disabled = true; });
                }
                if (saveButton) saveButton.disabled = true;
                if (removeButton) removeButton.disabled = false;
                refreshRejections();
                return;
            }

            // Normal new inspection mode: mark as saved locally.
            row.dataset.rowSaved = "true";
            currentRow = row;
            refreshRejections();
            return;
        }

        if (removeButton && !removeButton.disabled) {
            const row = removeButton.closest("tr[data-row-saved]");
            if (!row) return;

            const jobsRow = row.nextElementSibling?.matches?.("tr[data-jobs-row]")
                ? row.nextElementSibling
                : null;

            if (getRows().length === 1) {
                // Keep one empty row in the table.
                row.querySelectorAll("input[name='rejection_id']").forEach((input) => {
                    input.value = "";
                });
                row.querySelectorAll("select").forEach((select) => {
                    select.value = "";
                });
                row.querySelectorAll("input[name='rejection_code']").forEach((input) => {
                    input.value = "";
                });
                row.querySelectorAll("input[name='rejection_quantity'], input[name='rejection_notes'], input[name='rejection_voided_at']").forEach((input) => {
                    input.value = "";
                });
                row.dataset.rowSaved = "false";
                currentRow = row;
            } else {
                row.remove();
                currentRow = getRows().at(-1) || null;
            }

            // The row's job assignments go with it: wipe the panel on the
            // kept empty row, or drop the panel row with the removed row.
            if (jobsRow) {
                if (getRows().length === 1) {
                    // Kept empty row: clear its panel contents.
                    jobsRow.hidden = true;
                    jobsRow.querySelectorAll("[data-job-line]").forEach((line) => line.remove());
                    jobsRow.querySelectorAll("input[name='rejection_job_id']").forEach((input) => input.remove());
                    const details = jobsRow.querySelector("[data-job-void-details]");
                    if (details) details.value = "";
                    const toggle = row.querySelector("[data-jobs-toggle]");
                    if (toggle) {
                        toggle.disabled = true;
                        toggle.setAttribute("aria-expanded", "false");
                        const count = toggle.querySelector("[data-jobs-count]");
                        if (count) count.textContent = "0";
                    }
                } else if (jobsRow.isConnected) {
                    // Removed row: its jobs panel leaves the table with it.
                    jobsRow.remove();
                }
            }

            refreshRejections();
        }
    });

    // Editing any field refreshes the table: a saved row becomes unsaved again,
    // and an unsaved row's Save button re-evaluates as fields are completed
    // (local mode only). In addRejectionsMode we also allow editing locally-saved rows.
    rejectionsBody.addEventListener("input", (event) => {
        if (inspectionSaved && !addRejectionsMode) return;
        const row = event.target.closest("tr[data-row-saved]");
        if (!row) return;
        if (row.dataset.rowSaved === "true") {
            row.dataset.rowSaved = "false";
            currentRow = row;
        }
        refreshRejections();
    });

    rejectionsBody.addEventListener("change", (event) => {
        if (inspectionSaved && !addRejectionsMode) return;
        const row = event.target.closest("tr[data-row-saved]");
        if (!row) return;
        if (row.dataset.rowSaved === "true") {
            row.dataset.rowSaved = "false";
            currentRow = row;
        }
        refreshRejections();
    });

    // Void flow — three modes:
    // - "request" (role "User"): collects void request reason, POSTs to
    //   .../rejections/<id>/request-void.
    // - "approve" (role "Manager" on pending request): shows requester's
    //   reason (read-only), POSTs to .../rejections/<id>/void.
    // - "manager-direct" (role "Manager" on own inspection, no pending):
    //   collects void reason, POSTs directly to .../rejections/<id>/void.
    const voidModal = document.getElementById("modal-void-rejection");
    const voidForm = document.getElementById("void-rejection-form");
    const voidCodeLabel = document.getElementById("modal-void-rejection-code");
    const voidReasonInput = document.getElementById("modal-void-rejection-request-reason");
    const voidRequestByGroup = document.getElementById("modal-void-rejection-request-by-group");
    const voidRequestedByInput = document.getElementById("void-requested-by");
    const voidRequestedAtInput = document.getElementById("void-requested-at");
    const voidSubmitButton = document.getElementById("modal-void-rejection-submit");
    const voidMessage = document.getElementById("modal-void-rejection-message");
    const voidManagerMode = voidForm?.dataset.userRole === "Manager";
    let voidTargetRow = null;

    let voidTargetJobLine = null;

    rejectionsBody.addEventListener("click", (event) => {
        const voidButton = event.target.closest("[data-row-void], [data-job-void]");
        if (!voidButton || voidButton.disabled) return;

        voidTargetJobLine = voidButton.hasAttribute("data-job-void")
            ? voidButton.closest("[data-job-line]")
            : null;
        if (voidTargetJobLine) {
            // Job assignment void: target is the parent rejection row.
            voidTargetRow = voidButton.closest("tr[data-jobs-row]")?.previousElementSibling;
            if (voidCodeLabel) {
                voidCodeLabel.textContent = voidTargetRow?.querySelector("input[name='rejection_code']")?.value || "";
            }
        } else {
            voidTargetRow = voidButton.closest("tr[data-row-saved]");
            if (voidCodeLabel) {
                voidCodeLabel.textContent = voidButton.dataset.rejectionCode || "";
            }
        }
        if (voidReasonInput) voidReasonInput.value = "";

        const voidMode = voidButton.dataset.voidMode || "request";
        const rejectRequestButton = document.getElementById("modal-void-rejection-reject");

        // "Reject Request" only makes sense when approving a pending request;
        // hide it in the request and manager-direct modes. (The template also
        // hides it outright for non-Managers.)
        if (rejectRequestButton) {
            rejectRequestButton.hidden = voidMode !== "approve";
        }

        // Word the modal per target: a job-assignment void talks about the
        // job assignment, not the rejection.
        const targetNoun = voidTargetJobLine ? "job assignment" : "rejection";

        if (voidMode === "approve") {
            // Manager approving a pending request (any user's inspection).
            if (voidRequestByGroup) voidRequestByGroup.classList.remove("d-none");
            if (voidRequestedByInput) {
                voidRequestedByInput.value =
                    voidButton.dataset.voidRequestedBy || "(unknown user)";
            }
            if (voidRequestedAtInput) {
                voidRequestedAtInput.value =
                    voidButton.dataset.voidRequestedAt || "";
            }
            const voidRequestedAtGroup = voidRequestedAtInput?.closest("#modal-void-rejection-request-at-group");
            if (voidRequestedAtGroup) voidRequestedAtGroup.classList.remove("d-none");
            if (voidReasonInput) {
                voidReasonInput.value = voidButton.dataset.voidRequestReason || "(no reason given)";
                voidReasonInput.disabled = true;
                voidReasonInput.required = false;
            }
            if (voidMessage) {
                voidMessage.textContent =
                    `Approving will mark the ${targetNoun} as voided and can no longer be edited.`;
            }
            if (voidSubmitButton) voidSubmitButton.textContent = "Approve Void";
        } else if (voidMode === "manager-direct") {
            // Manager direct-void on their own inspection.
            if (voidRequestByGroup) voidRequestByGroup.classList.add("d-none");
            if (voidRequestedAtInput) voidRequestedAtInput.closest("#modal-void-rejection-request-at-group")?.classList.add("d-none");
            if (voidReasonInput) {
                voidReasonInput.disabled = false;
                voidReasonInput.required = true;
            }
            if (voidMessage) {
                voidMessage.textContent =
                    `This will immediately void the ${targetNoun}.`;
            }
            if (voidSubmitButton) voidSubmitButton.textContent = "Void Rejection";
        } else {
            // User requesting a void.
            if (voidRequestByGroup) voidRequestByGroup.classList.add("d-none");
            if (voidRequestedAtInput) voidRequestedAtInput.closest("#modal-void-rejection-request-at-group")?.classList.add("d-none");
            if (voidReasonInput) {
                voidReasonInput.disabled = false;
                voidReasonInput.required = true;
            }
            if (voidMessage) {
                voidMessage.textContent =
                    "A manager will review and approve this void request.";
            }
            if (voidSubmitButton) voidSubmitButton.textContent = "Send Request";
        }

        // Open the modal (the void button no longer uses data-bs-toggle so
        // the per-role content above is applied before it appears).
        window.bootstrap?.Modal?.getOrCreateInstance(voidModal).show();
    });

    if (voidForm) {
        // Track which submit button was pressed so we know which route to hit.
        let activeSubmitButton = null;
        voidForm.querySelectorAll("[type='submit']").forEach((btn) => {
            btn.addEventListener("click", () => {
                activeSubmitButton = btn;
            });
        });

        voidForm.addEventListener("submit", (event) => {
            // Job assignment voids POST to the rejection-jobs routes.
            if (voidTargetJobLine) {
                const jobId = voidTargetJobLine.querySelector("input[name='rejection_job_id']")?.value || "";
                const jobButton = voidTargetJobLine.querySelector("[data-job-void]");
                const jobMode = jobButton?.dataset.voidMode || "request";
                if (!jobId) {
                    event.preventDefault();
                    return;
                }
                if (activeSubmitButton?.name === "modal_void_rejection_reject") {
                    event.preventDefault();
                    return; // job assignments have no reject-request flow here
                }
                const reason = voidReasonInput?.value.trim();
                if (!reason && jobMode !== "approve") {
                    event.preventDefault();
                    return;
                }
                if (jobMode === "approve" || jobMode === "manager-direct") {
                    const baseAction = voidForm.dataset.jobVoidUrlBase;
                    if (baseAction) {
                        voidForm.action = baseAction.replace(/\/0\/void$/, `/${jobId}/void`);
                    }
                    voidReasonInput.disabled = false;
                    voidReasonInput.name = "void_reason";
                } else {
                    const baseAction = voidForm.dataset.jobRequestVoidUrlBase;
                    if (baseAction) {
                        voidForm.action = baseAction.replace(/\/0\/request-void$/, `/${jobId}/request-void`);
                    }
                    voidReasonInput.name = "void_request_reason";
                }
                // No preventDefault: submit to the job-assignment route.
                return;
            }

            const rejectionId = voidTargetRow?.querySelector("input[name='rejection_id']")?.value || "";
            const voidButton = voidTargetRow?.querySelector("[data-row-void]");
            const voidMode = voidButton?.dataset.voidMode || "request";

            if (!rejectionId) {
                event.preventDefault();
                return;
            }

            if (activeSubmitButton?.name === "modal_void_rejection_reject") {
                // Manager clicked "Reject Request" — no reason required.
                // POST to .../<id>/reject-void.
                const baseAction = voidForm.dataset.voidUrlBase;
                if (baseAction) {
                    voidForm.action = baseAction.replace(/\/0\/void$/, `/${rejectionId}/reject-void`);
                }
                // No reason validation needed for reject.
                voidReasonInput.required = false;
            } else if (voidMode === "approve") {
                // Manager clicked "Approve Void" — use request reason as void reason.
                const baseAction = voidForm.dataset.voidUrlBase;
                if (baseAction) {
                    voidForm.action = baseAction.replace(/\/0\/void$/, `/${rejectionId}/void`);
                }
                voidReasonInput.disabled = false; // disabled fields are not submitted
                voidReasonInput.name = "void_reason";
            } else if (voidMode === "manager-direct") {
                // Manager direct-void on own inspection — collect void reason.
                const reason = voidReasonInput?.value.trim();
                if (!reason) {
                    event.preventDefault();
                    return;
                }
                const baseAction = voidForm.dataset.voidUrlBase;
                if (baseAction) {
                    voidForm.action = baseAction.replace(/\/0\/void$/, `/${rejectionId}/void`);
                }
                voidReasonInput.disabled = false;
                voidReasonInput.name = "void_reason";
            } else {
                // User clicked "Send Request" — collect request reason.
                const reason = voidReasonInput?.value.trim();
                if (!reason) {
                    event.preventDefault();
                    return;
                }
                const baseAction = voidForm.dataset.requestVoidUrlBase;
                if (baseAction) {
                    voidForm.action = baseAction.replace(/\/0\/request-void$/, `/${rejectionId}/request-void`);
                }
                voidReasonInput.name = "void_request_reason";
            }
            // No preventDefault: the browser submits to the route, which
            // updates the row and redirects back to the form.
        });
    }

    // Send locally saved rejection rows on submit when the inspection is new.
    form?.addEventListener("submit", () => {
        if (inspectionSaved || !newRejectionsInput) return;

        const newRejections = getRows()
            .filter((row) => row.dataset.rowSaved === "true" && rowIsComplete(row))
            .map((row) => ({
                quantity: getRowField(row, "rejection_quantity")?.value || "",
                notes: getRowField(row, "rejection_notes")?.value.trim() || "",
                jobs: readStagedJobs(row),
            }));

        newRejectionsInput.value = JSON.stringify(newRejections);
    });

    //=== SAVE VIA FETCH (STAY ON THE FORM) ===
    // The save-confirmation modal's submit button posts the inspection form.
    // Submit it with fetch instead: a failed save keeps the page (and every
    // user input) untouched and shows the error inline; success navigates to
    // the saved inspection's own form page.
    (function () {
        if (inspectionSaved || !form) return;

        const saveModal = document.getElementById("modal-save-inspection");

        function showSaveError(message) {
            let alertEl = document.getElementById("inspection-save-error");
            if (!alertEl) {
                alertEl = document.createElement("div");
                alertEl.id = "inspection-save-error";
                alertEl.className = "alert alert-danger alert-dismissible fs-7";
                alertEl.setAttribute("role", "alert");
                alertEl.innerHTML =
                    '<button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button><span></span>';
                form.querySelector(".form-body")?.prepend(alertEl);
            }
            alertEl.querySelector("span").textContent = message;
            alertEl.classList.remove("d-none");
            alertEl.scrollIntoView({ behavior: "smooth", block: "center" });
        }

        form.addEventListener("submit", (event) => {
            event.preventDefault();

            fetch(form.action, {
                method: "POST",
                body: new FormData(form),
                headers: { "X-Requested-With": "fetch" },
            })
                .then(async (response) => {
                    const data = await response.json().catch(() => null);
                    if (response.ok && data?.ok && data.redirect_url) {
                        window.location.assign(data.redirect_url);
                        return;
                    }
                    // Failed save: hide the confirmation modal, keep the page
                    // and all user inputs, show the server's error message.
                    window.bootstrap?.Modal?.getOrCreateInstance(saveModal)?.hide();
                    showSaveError(data?.message || "Could not save the inspection.");
                })
                .catch(() => {
                    window.bootstrap?.Modal?.getOrCreateInstance(saveModal)?.hide();
                    showSaveError("Could not save the inspection.");
                });
        });
    })();

    //=== SAVE ADDED REJECTIONS VIA FETCH (STAY ON THE FORM) ===
    // In addRejectionsMode, the "Save Rejections" button opens a confirmation
    // modal whose submit button posts the form to /add-rejections. Intercept
    // it with fetch so a failed save keeps the page and staged rows intact.
    if (addRejectionsMode) {
        (function () {
            const saveRejectionsButton = document.getElementById("btn-save-rejections");
            const saveRejectionsModal = document.getElementById("modal-save-rejections");
            if (!saveRejectionsButton || !saveRejectionsModal) {
                return;
            }

            function showSaveError(message) {
                let alertEl = document.getElementById("inspection-save-error");
                if (!alertEl) {
                    alertEl = document.createElement("div");
                    alertEl.id = "inspection-save-error";
                    alertEl.className = "alert alert-danger alert-dismissible fs-7";
                    alertEl.setAttribute("role", "alert");
                    alertEl.innerHTML =
                        '<button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button><span></span>';
                    form.querySelector(".form-body")?.prepend(alertEl);
                }
                alertEl.querySelector("span").textContent = message;
                alertEl.classList.remove("d-none");
                alertEl.scrollIntoView({ behavior: "smooth", block: "center" });
            }

            // The modal's submit button (name="save_rejections") causes the form
            // to submit; change its formaction to the add-rejections endpoint.
            const confirmButton = document.getElementById("btn-confirm-save-rejections");
            if (confirmButton) {
                const addRejectionsUrl = form.dataset.addRejectionsUrl;
                if (addRejectionsUrl) {
                    confirmButton.formAction = addRejectionsUrl;
                }
            }

            saveRejectionsButton.addEventListener("click", () => {
                window.bootstrap?.Modal?.getOrCreateInstance(saveRejectionsModal).show();
            });

            form.addEventListener("submit", (event) => {
                const submitter = event.submitter;
                console.log("[add-rejections] form submit", {
                    submitter: submitter?.name,
                    submitterId: submitter?.id,
                    addRejectionsMode: addRejectionsMode,
                    target: event.target?.id,
                    defaultPrevented: event.defaultPrevented,
                    eventType: event.type
                });
                if (!submitter || submitter.name !== "save_rejections") {
                    console.log("[add-rejections] not save_rejections submitter, skipping");
                    return; // not the save-rejections flow
                }
                event.preventDefault();
                console.log("[add-rejections] preventDefault called, processing...");

                // Collect only the newly added (unsaved) rejection rows.
                const newRejections = getRows()
                    .filter((row) => row.dataset.rowSaved === "false" && rowIsComplete(row))
                    .map((row) => ({
                        quantity: getRowField(row, "rejection_quantity")?.value || "",
                        notes: getRowField(row, "rejection_notes")?.value.trim() || "",
                        jobs: readStagedJobs(row),
                    }));

                if (newRejections.length === 0) {
                    showSaveError("No new rejections to save.");
                    return;
                }

                newRejectionsInput.value = JSON.stringify(newRejections);

                const addRejectionsUrl = form.dataset.addRejectionsUrl;

                fetch(addRejectionsUrl, {
                    method: "POST",
                    body: new FormData(form),
                    headers: { "X-Requested-With": "fetch" },
                })
                    .then(async (response) => {
                        const data = await response.json().catch(() => null);
                        if (response.ok && data?.ok && data.redirect_url) {
                            window.location.assign(data.redirect_url);
                            return;
                        }
                        window.bootstrap?.Modal?.getOrCreateInstance(saveRejectionsModal)?.hide();
                        showSaveError(data?.message || "Could not save the added rejections.");
                    })
                    .catch(() => {
                        window.bootstrap?.Modal?.getOrCreateInstance(saveRejectionsModal)?.hide();
                        showSaveError("Could not save the added rejections.");
                    });
            });
        })();
    }

    //=== ADD REJECTION BUTTON GATING & REJECTION QTY MAX ===
    (function () {
        const poItemSelect = document.getElementById("purchase-order-item-id");
        const quantityInput = document.getElementById("inspection-quantity");
        const addRejectionButton = document.getElementById("btn-add-rejection");
        const rejectionsTable = document.getElementById("rejections-table");
        const rejectionsBody = document.getElementById("rejections-table-body");
        const inspectionIdInput = document.getElementById("inspection-id");

        if (!poItemSelect || !quantityInput || !addRejectionButton || !rejectionsBody) {
            return;
        }

        const inspectionSaved = Boolean((inspectionIdInput?.value || "").trim());
        // Reuse the addRejectionsMode detection from the main IIFE.
        const addRejectionsMode =
            inspectionSaved &&
            document.getElementById("btn-save-rejections") !== null;
        const getRows = () =>
            Array.from(rejectionsBody.querySelectorAll("tr[data-row-saved]:not(#rejection-template-row)"));

        // Single source of truth for the add button: enabled only when
        // (1) the inspection is not yet saved, OR addRejectionsMode is active,
        // (2) the inspection inputs (PO item, quantity) are filled,
        // (3) the last rejection row is saved, and
        // (4) the row count is below the inspection quantity.
        function updateAddButtonState() {
            const poSelected = poItemSelect.selectedOptions[0] && poItemSelect.selectedOptions[0].value !== "";
            const qtyEntered = quantityInput.value.trim() !== "";

            const rows = getRows();
            const lastRow = rows.at(-1);
            const lastRowSaved = Boolean(lastRow && lastRow.dataset.rowSaved === "true");

            const inspectionQty = quantityInput.value ? Number(quantityInput.value) : null;
            const belowQuantityLimit =
                inspectionQty === null || rows.length < inspectionQty;

            // In addRejectionsMode, we allow adding even though inspection is saved.
            const effectivelySaved = inspectionSaved && !addRejectionsMode;
            addRejectionButton.disabled = effectivelySaved || !(
                poSelected && qtyEntered &&
                lastRowSaved && belowQuantityLimit
            );

            // Respect template's hidden state for normal mode, but force visible in addRejectionsMode
            if (addRejectionsMode) {
                addRejectionButton.hidden = false;
            } else {
                addRejectionButton.hidden = effectivelySaved;
            }

            if (effectivelySaved) {
                // Saved inspection (no additions): rejections are not editable (void only) —
                // keep every rejection field locked and leave the button hidden.
                rejectionsBody.querySelectorAll("tr input, tr select, tr textarea").forEach((field) => {
                    if (field.name === "rejection_code" ||
                        field.name === "rejection_quantity" ||
                        field.name === "rejection_notes") {
                        field.disabled = true;
                    }
                });
                return;
            }

            if (poSelected && qtyEntered) {
                // Make rejections-table inputs editable — enable worker, job, quantity,
                // and notes fields on unsaved rows only (saved rows stay locked by
                // refreshRejections).
                rejectionsBody.querySelectorAll("tr[data-row-saved='false'] input, tr[data-row-saved='false'] select, tr[data-row-saved='false'] textarea").forEach((field) => {
                    if (field.name === "rejection_quantity" ||
                        field.name === "rejection_notes") {
                        field.disabled = false;
                    }
                });
            } else {
                // Make rejections-table inputs not editable — disable the same fields
                // on every row.
                rejectionsBody.querySelectorAll("tr input, tr select, tr textarea").forEach((field) => {
                    if (field.name === "rejection_code" ||
                        field.name === "rejection_quantity" ||
                        field.name === "rejection_notes") {
                        field.disabled = true;
                    }
                });
            }
        }

        function refreshRejectionQuantityMaxes() {
            const savedRows = rejectionsBody.querySelectorAll("tr[data-row-saved='true']");
            const savedCount = savedRows.length;
            const inspectionQty = quantityInput.value ? Number(quantityInput.value) : null;

            rejectionsBody.querySelectorAll("input[name='rejection_quantity']").forEach((input) => {
                if (inspectionQty !== null) {
                    // Max decrements by number of already-saved rejections
                    const availableMax = Math.max(0, inspectionQty - savedCount);
                    input.max = availableMax;
                } else {
                    input.removeAttribute("max");
                }
            });
        }

        // Event listeners for gating
        poItemSelect.addEventListener("change", () => {
            updateAddButtonState();
            refreshRejectionQuantityMaxes();
        });
        quantityInput.addEventListener("input", () => {
            updateAddButtonState();
            refreshRejectionQuantityMaxes();
        });

        // Integrate with existing save/remove handlers: refreshRejections runs
        // first (locks saved rows), then the add button and quantity maxes are
        // recomputed against the updated rows.
        const originalRefreshRejections = refreshRejections;
        refreshRejections = () => {
            originalRefreshRejections();
            refreshRejectionQuantityMaxes();
            updateAddButtonState();
        };

        // Initialize
        updateAddButtonState();
        refreshRejectionQuantityMaxes();
    })();

    //=========================== SAVE INSPECTION CONFIRMATION ===========================
    // The confirmation modal lives inside the inspection form, so its Save
    // button (type=submit) posts the form natively. The submit handler above
    // collects the saved rejection rows into the hidden input first.
    (function () {
        const saveButton = document.getElementById("btn-save-inspection");
        const saveModal = document.getElementById("modal-save-inspection");

        if (!saveButton || !saveModal) {
            return;
        }

        saveButton.addEventListener("click", () => {
            window.bootstrap?.Modal?.getOrCreateInstance(saveModal).show();
        });
    })();

    refreshRejections();
})();

document.querySelectorAll(".job-toggle").forEach((button) => {
  // Panel visibility and aria-expanded are handled by the delegated
  // [data-jobs-toggle] listener inside the rejections IIFE above — this
  // class is presentational only and needs no separate handler.
});