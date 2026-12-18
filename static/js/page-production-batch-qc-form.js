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

    const getRows = () =>
        Array.from(rejectionsBody.querySelectorAll("tr[data-row-saved]"));
    const getRowField = (row, name) => row.querySelector(`[name="${name}"]`);
    let currentRow = getRows().at(-1) || null;

    // A row is complete when worker, job, and quantity are filled in.
    const rowIsComplete = (row) =>
        Boolean(
            getRowField(row, "rejection_worker_id")?.value &&
            getRowField(row, "rejection_garment_job_id")?.value &&
            getRowField(row, "rejection_quantity")?.value,
        );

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

            if (inspectionSaved) {
                // Persisted rejections: only void is available, fields locked.
                row.querySelectorAll("select, input:not([name='rejection_id'])").forEach((field) => {
                    field.disabled = true;
                });
                // Disable void button if this rejection is already voided.
                // The template pre-disables the button for Users who are not
                // the inspector or when the inspection has a re-inspection;
                // respect that state instead of re-enabling it.
                const alreadyVoided = row.querySelector("input[name='rejection_voided_at']")?.value?.trim() !== "";
                if (voidButton && !voidButton.disabled) {
                    voidButton.disabled = !saved || alreadyVoided;
                }
            } else {
                // Unsaved inspection: edit/delete locally; saved rows lock their fields.
                // Voided By / Voided At / Void Reason stay disabled at all times —
                // they are never manually entered.
                row.querySelectorAll(
                    "select, input:not([name='rejection_id']):not([name='rejection_voided_by']):not([name='rejection_voided_at']):not([name='rejection_void_reason'])",
                ).forEach((field) => {
                    field.disabled = saved;
                });
                if (saveButton) saveButton.disabled = saved || !rowIsComplete(row);
                if (removeButton) removeButton.disabled = false;
            }
        });

        // Row gating: a new row may only be added when the last row is saved
        // (or when the inspection is saved and every persisted row is intact).
        const lastRow = rows.at(-1);
        addRejectionButton.disabled = !(
            lastRow && lastRow.dataset.rowSaved === "true"
        );
    };

    // Add a rejection row cloned from the template row.
    addRejectionButton.addEventListener("click", () => {
        if (addRejectionButton.disabled) return;

        const rows = getRows();
        const templateRow = rows[0];
        if (!templateRow) return;

        const newRow = templateRow.cloneNode(true);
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

        rejectionsBody.appendChild(newRow);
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

            // Held locally until the main inspection form is submitted.
            row.dataset.rowSaved = "true";
            currentRow = row;
            refreshRejections();
            return;
        }

        if (removeButton && !removeButton.disabled) {
            const row = removeButton.closest("tr[data-row-saved]");
            if (!row) return;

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
            refreshRejections();
        }
    });

    // Editing any field refreshes the table: a saved row becomes unsaved again,
    // and an unsaved row's Save button re-evaluates as fields are completed
    // (local mode only).
    rejectionsBody.addEventListener("input", (event) => {
        if (inspectionSaved) return;
        const row = event.target.closest("tr[data-row-saved]");
        if (!row) return;
        if (row.dataset.rowSaved === "true") {
            row.dataset.rowSaved = "false";
            currentRow = row;
        }
        refreshRejections();
    });

    rejectionsBody.addEventListener("change", (event) => {
        if (inspectionSaved) return;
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

    rejectionsBody.addEventListener("click", (event) => {
        const voidButton = event.target.closest("[data-row-void]");
        if (!voidButton || voidButton.disabled) return;

        voidTargetRow = voidButton.closest("tr[data-row-saved]");
        if (voidCodeLabel) {
            voidCodeLabel.textContent = voidButton.dataset.rejectionCode || "";
        }
        if (voidReasonInput) voidReasonInput.value = "";

        const voidMode = voidButton.dataset.voidMode || "request";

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
                    "Approving will mark the rejection as voided and can no longer be edited.";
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
                    "This will immediately void the rejection.";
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
                worker_id: getRowField(row, "rejection_worker_id")?.value || "",
                garment_job_id: getRowField(row, "rejection_garment_job_id")?.value || "",
                quantity: getRowField(row, "rejection_quantity")?.value || "",
                notes: getRowField(row, "rejection_notes")?.value.trim() || "",
            }));

        newRejectionsInput.value = JSON.stringify(newRejections);
    });

    //=== ADD REJECTION BUTTON GATING & REJECTION QTY MAX ===
    (function () {
        const poItemSelect = document.getElementById("purchase-order-item-id");
        const stageSelect = document.getElementById("inspection-stage");
        const quantityInput = document.getElementById("inspection-quantity");
        const addRejectionButton = document.getElementById("btn-add-rejection");
        const rejectionsTable = document.getElementById("rejections-table");
        const rejectionsBody = document.getElementById("rejections-table-body");
        const inspectionIdInput = document.getElementById("inspection-id");

        if (!poItemSelect || !stageSelect || !quantityInput || !addRejectionButton || !rejectionsBody) {
            return;
        }

        const inspectionSaved = Boolean((inspectionIdInput?.value || "").trim());
        const getRows = () =>
            Array.from(rejectionsBody.querySelectorAll("tr[data-row-saved]"));

        // Single source of truth for the add button: enabled only when
        // (1) the inspection is not yet saved (saved inspections are read-only),
        // (2) the inspection inputs (PO item, stage, quantity) are filled,
        // (3) the last rejection row is saved, and
        // (4) the row count is below the inspection quantity.
        function updateAddButtonState() {
            const poSelected = poItemSelect.selectedOptions[0] && poItemSelect.selectedOptions[0].value !== "";
            const stageSelected = stageSelect.selectedOptions[0] && stageSelect.selectedOptions[0].value !== "";
            const qtyEntered = quantityInput.value.trim() !== "";

            const rows = getRows();
            const lastRow = rows.at(-1);
            const lastRowSaved = Boolean(lastRow && lastRow.dataset.rowSaved === "true");

            const inspectionQty = quantityInput.value ? Number(quantityInput.value) : null;
            const belowQuantityLimit =
                inspectionQty === null || rows.length < inspectionQty;

            addRejectionButton.disabled = inspectionSaved || !(
                poSelected && stageSelected && qtyEntered &&
                lastRowSaved && belowQuantityLimit
            );

            addRejectionButton.hidden = inspectionSaved;

            if (inspectionSaved) {
                // Saved inspection: rejections are not editable (void only) —
                // keep every rejection field locked and leave the button hidden.
                addRejectionButton.hidden = true;
                rejectionsBody.querySelectorAll("tr input, tr select").forEach((field) => {
                    if (field.name === "rejection_code" ||
                        field.name === "rejection_worker_id" ||
                        field.name === "rejection_garment_job_id" ||
                        field.name === "rejection_quantity" ||
                        field.name === "rejection_notes") {
                        field.disabled = true;
                    }
                });
                return;
            }

            if (poSelected && stageSelected && qtyEntered) {
                // Make rejections-table inputs editable — enable worker, job, quantity,
                // and notes fields on unsaved rows only (saved rows stay locked by
                // refreshRejections).
                rejectionsBody.querySelectorAll("tr[data-row-saved='false'] input, tr[data-row-saved='false'] select").forEach((field) => {
                    if (field.name === "rejection_worker_id" ||
                        field.name === "rejection_garment_job_id" ||
                        field.name === "rejection_quantity" ||
                        field.name === "rejection_notes") {
                        field.disabled = false;
                    }
                });
            } else {
                // Make rejections-table inputs not editable — disable the same fields
                // on every row.
                rejectionsBody.querySelectorAll("tr input, tr select").forEach((field) => {
                    if (field.name === "rejection_code" ||
                        field.name === "rejection_worker_id" ||
                        field.name === "rejection_garment_job_id" ||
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
        stageSelect.addEventListener("change", () => {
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

