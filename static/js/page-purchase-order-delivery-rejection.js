//=========================== DELIVERY REJECTIONS TABLE ===========================
// Saved rejections are server-rendered locked rows (void only). One unsaved
// "add" row at the end holds the entry inputs:
// - Add rejection: enables the add-row inputs [delivery_item_id, quantity,
//   reason] and its Save/Remove buttons (row gating).
// - Save: opens the confirm modal; confirming copies the add-row values into
//   the modal form and POSTs to .../rejections/save (page reloads with the
//   new saved row).
// - Remove: allowed only while the row is not saved — clears and re-disables
//   the add-row.
// - Void: opens the void modal; a reason is required; confirming POSTs to
//   .../rejections/<id>/void and the reloaded page shows the row as voided.

(function () {
    const rejectionsTable = document.getElementById("rejections-table");
    const rejectionsBody = document.getElementById("rejections-table-body");
    const addRejectionButton = document.getElementById("btn-add-rejection");

    if (!rejectionsTable || !rejectionsBody || !addRejectionButton) {
        return;
    }

    const getRows = () =>
        Array.from(rejectionsBody.querySelectorAll("tr[data-row-saved]"));
    const getRowField = (row, name) => row.querySelector(`[name="${name}"]`);

    // The single unsaved entry row (rendered last).
    const getAddRow = () =>
        rejectionsBody.querySelector("tr[data-row-saved='false']") || null;

    // Fill the disabled display columns (brand, item_code, color, size,
    // quantity as remaining/delivered) from the selected option's data
    // attributes. Values may not be typed: the select is the only entry point.
    function fillDisplayColumns(row) {
        const selectedOption = getRowField(row, "delivery_item_id")?.selectedOptions[0];
        const displayFields = {
            brand: selectedOption?.dataset.itemBrand || "",
            item_code: selectedOption?.dataset.itemCode || "",
            style_name: selectedOption?.dataset.itemStyleName || "",
            color: selectedOption?.dataset.itemColor || "",
            size: selectedOption?.dataset.itemSize || "",
            quantity_display: selectedOption?.dataset.itemQtyDisplay || "",
        };
        Object.entries(displayFields).forEach(([name, value]) => {
            const field = getRowField(row, name);
            if (field) field.value = value;
        });
    }

    //=========================== ADD REJECTION (logic-a) ===========================
    // rejectionCount = 0 (no add-row / delivery voided): nothing to enable.
    // Otherwise: enable the add-row's inputs and Save/Remove buttons.
    addRejectionButton.addEventListener("click", () => {
        const addRow = getAddRow();
        if (!addRow) return;

        ["delivery_item_id", "quantity", "reason"].forEach((name) => {
            const field = getRowField(addRow, name);
            if (field) field.disabled = false;
        });

        const saveButton = addRow.querySelector("[data-row-save]");
        const removeButton = addRow.querySelector("[data-row-remove]");
        if (saveButton) saveButton.disabled = false;
        if (removeButton) removeButton.disabled = false;

        addRejectionButton.disabled = true;
        getRowField(addRow, "delivery_item_id")?.focus();
    });

    // Picking an item fills the display columns; clearing it empties them.
    rejectionsBody.addEventListener("change", (event) => {
        if (event.target.name !== "delivery_item_id") return;
        const row = event.target.closest("tr[data-row-saved]");
        if (!row || row.dataset.rowSaved === "true") return;
        fillDisplayColumns(row);
    });

    //=========================== REMOVE UNSAVED ROW (logic-c) ===========================
    rejectionsBody.addEventListener("click", (event) => {
        const removeButton = event.target.closest("[data-row-remove]");
        if (!removeButton || removeButton.disabled) return;

        const row = removeButton.closest("tr[data-row-saved]");
        if (!row || row.dataset.rowSaved === "true") return; // saved rows cannot be removed

        // Clear and re-disable the entry row; re-arm the Add button.
        ["delivery_item_id", "quantity", "reason",
         "brand", "item_code", "style_name", "color", "size", "quantity_display"].forEach((name) => {
            const field = getRowField(row, name);
            if (!field) return;
            field.value = "";
            field.disabled = true;
        });

        const saveButton = row.querySelector("[data-row-save]");
        if (saveButton) saveButton.disabled = true;
        removeButton.disabled = true;

        addRejectionButton.disabled = false;
    });

    //=========================== QUANTITY LIMIT (entry row) ===========================
    // The rejection quantity may not exceed the delivered quantity of the
    // selected delivery item (data-item-quantity on the selected <option>).
    rejectionsBody.addEventListener("input", (event) => {
        if (event.target.name !== "quantity") return;
        const row = event.target.closest("tr[data-row-saved]");
        if (!row || row.dataset.rowSaved === "true") return;

        const itemSelect = getRowField(row, "delivery_item_id");
        const selectedOption = itemSelect?.selectedOptions[0];
        const maxQuantity = selectedOption
            ? Number(selectedOption.dataset.itemQuantity)
            : NaN;

        if (event.target.value === "") return;

        const value = Number(event.target.value);
        if (!Number.isInteger(value) || value < 1) {
            event.target.value = "";
            return;
        }
        if (!Number.isNaN(maxQuantity) && value > maxQuantity) {
            event.target.value = maxQuantity;
        }
    });

    //=========================== SAVE REJECTION (logic-b) ===========================
    const saveForm = document.getElementById("save-rejection-form");
    const saveModal = document.getElementById("modal-save-rejection");

    if (saveForm) {
        saveForm.addEventListener("submit", (event) => {
            const addRow = getAddRow();
            if (!addRow) {
                event.preventDefault();
                return;
            }

            const deliveryItemSelect = getRowField(addRow, "delivery_item_id");
            const quantityInput = getRowField(addRow, "quantity");
            const reasonInput = getRowField(addRow, "reason");

            const deliveryItemId = deliveryItemSelect?.value || "";
            const quantity = quantityInput?.value || "";
            const reason = (reasonInput?.value || "").trim();

            const selectedOption = deliveryItemSelect?.selectedOptions[0];
            const maxQuantity = selectedOption
                ? Number(selectedOption.dataset.itemQuantity)
                : NaN;

            if (
                !deliveryItemId ||
                !quantity ||
                Number(quantity) < 1 ||
                (Number.isInteger(maxQuantity) && Number(quantity) > maxQuantity) ||
                !reason
            ) {
                event.preventDefault();
                window.bootstrap?.Modal?.getOrCreateInstance(saveModal)?.hide();
                alert(
                    "A delivery item, a quantity of at least 1 (within the delivered quantity), and a reason are required.",
                );
                return;
            }

            // The entry inputs live outside the modal form: copy their values
            // into hidden inputs so they are submitted to the save route.
            const setOrCreateHidden = (name, value) => {
                let input = saveForm.querySelector(`input[name="${name}"]`);
                if (!input) {
                    input = document.createElement("input");
                    input.type = "hidden";
                    input.name = name;
                    saveForm.appendChild(input);
                }
                input.value = value;
            };
            setOrCreateHidden("delivery_item_id", deliveryItemId);
            setOrCreateHidden("quantity", quantity);
            setOrCreateHidden("reason", reason);
            // No preventDefault: the browser POSTs to the save route, which
            // inserts the row and redirects back to this page.
        });
    }

    //=========================== VOID REJECTION (logic-d) ===========================
    const voidModal = document.getElementById("modal-void-rejection");
    const voidForm = document.getElementById("void-rejection-form");
    const voidCodeLabel = document.getElementById("modal-void-rejection-code");
    const voidReasonInput = document.getElementById("void-reason");

    let voidTargetButton = null;

    rejectionsBody.addEventListener("click", (event) => {
        const voidButton = event.target.closest("[data-row-void]");
        if (!voidButton || voidButton.disabled) return;

        voidTargetButton = voidButton;
        if (voidCodeLabel) {
            voidCodeLabel.textContent = voidButton.dataset.rejectionCode || "";
        }
        if (voidReasonInput) voidReasonInput.value = "";

        window.bootstrap?.Modal?.getOrCreateInstance(voidModal).show();
    });

    if (voidForm) {
        voidForm.addEventListener("submit", (event) => {
            const rejectionId = voidTargetButton?.dataset.rejectionId || "";
            if (!rejectionId) {
                event.preventDefault();
                return;
            }

            // textVoidReason must not be empty (the textarea is required, but
            // guard against a programmatic submit too).
            const reason = (voidReasonInput?.value || "").trim();
            if (!reason) {
                event.preventDefault();
                voidReasonInput?.focus();
                return;
            }

            const baseAction = voidForm.dataset.voidUrlBase;
            if (baseAction) {
                voidForm.action = baseAction.replace(
                    /\/0\/void$/,
                    `/${rejectionId}/void`,
                );
            }

            // Disable the void button immediately: the reloaded page renders
            // the row as voided, but cover slow responses too.
            if (voidTargetButton) voidTargetButton.disabled = true;
            // No preventDefault: the browser POSTs to the void route, which
            // voids the row and redirects back to this page.
        });
    }
})();
