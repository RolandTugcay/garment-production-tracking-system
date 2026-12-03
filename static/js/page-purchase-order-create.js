document.addEventListener("DOMContentLoaded", () => {
    // Initialize the order date picker.
    const orderDateInput = document.getElementById("order-date");
    if (orderDateInput && window.flatpickr) {
        flatpickr(orderDateInput, { dateFormat: "Y-m-d" });
    }

    // Initialize the due date picker.
    const dueDateInput = document.getElementById("due-date");
    if (dueDateInput && window.flatpickr) {
        flatpickr(dueDateInput, { dateFormat: "Y-m-d" });
    }

    const customerSelect = document.getElementById("customer-id");
    const customerCodeInput = document.getElementById("customer-code");
    const poNumberInput = document.getElementById("po-number");
    const purchaseOrderIdInput = document.getElementById("po-id");
    const lineItemsTable = document.getElementById("po-line-items");
    const lineItemsBody = document.getElementById("po-line-items-body");
    const addItemButton = document.getElementById("btn-add-po-item");

    if (
        !customerCodeInput ||
        !poNumberInput ||
        !purchaseOrderIdInput ||
        !lineItemsTable ||
        !lineItemsBody ||
        !addItemButton
    ) {
        return;
    }

    const getRows = () =>
        Array.from(lineItemsBody.querySelectorAll("tr[data-row-saved]"));
    const getRowField = (row, name) => row.querySelector(`[name="${name}"]`);
    let currentRow = getRows().at(-1) || null;

    // Copy the selected customer's code into the header field.
    const updateCustomerCode = () => {
        const selectedOption = customerSelect?.selectedOptions[0];
        customerCodeInput.value = selectedOption?.dataset.customerCode || "";
    };

    // Check required header values before enabling line item controls.
    const headerIsReady = () =>
        [
            customerCodeInput,
            poNumberInput,
            purchaseOrderIdInput,
            orderDateInput,
            dueDateInput,
        ].every((input) => input && input.value.trim() !== "");

    // Update codes, field availability, and row save buttons.
    const refreshLineItems = () => {
        const headerReady = headerIsReady();
        const customerCode = customerCodeInput.value.trim();
        const poNumber = poNumberInput.value.trim().toUpperCase();
        const purchaseOrderId = purchaseOrderIdInput.value.trim();
        const rows = getRows();

        rows.forEach((row, index) => {
            const rowNumber = index + 1;
            row.dataset.rowNumber = String(rowNumber);

            const codeInput = getRowField(row, "code");
            const garmentTypeSelect = getRowField(row, "garment_type_id");
            const styleNameInput = getRowField(row, "style_name");
            const quantityInput = getRowField(row, "quantity");
            const saveButton = row.querySelector("[data-row-save]");
            const removeButton = row.querySelector("[data-row-remove]");

            const generatedCode = headerReady
                ? `${customerCode}-${poNumber}-${purchaseOrderId}${rowNumber}`
                : "";
            if (codeInput && codeInput.value !== generatedCode) {
                codeInput.value = generatedCode;
                row.dataset.rowSaved = "false";
            }

            const rowHeaderReady = headerReady && Boolean(garmentTypeSelect?.value);
            if (garmentTypeSelect) garmentTypeSelect.disabled = !headerReady;

            row.querySelectorAll(
                'input[name="style_name"], input[name="size"], input[name="color"], input[name="quantity"], input[name="unit-price"]',
            ).forEach((input) => {
                input.disabled = !rowHeaderReady;
            });

            const rowCanSave = Boolean(
                rowHeaderReady &&
                    codeInput?.value.trim() &&
                    styleNameInput?.value.trim() &&
                    quantityInput?.value.trim(),
            );
            if (saveButton) {
                saveButton.disabled = !rowCanSave || row.dataset.rowSaved === "true";
            }
            if (removeButton) removeButton.disabled = !headerReady;
        });

        addItemButton.disabled = !(
            headerReady &&
            currentRow &&
            currentRow.dataset.rowSaved === "true"
        );
        lineItemsTable.setAttribute("aria-disabled", String(!headerReady));
    };

    // Create the next line item after the current row has been saved.
    addItemButton.addEventListener("click", () => {
        if (addItemButton.disabled) return;

        const rows = getRows();
        const templateRow = rows[0];
        if (!templateRow) return;

        const newRow = templateRow.cloneNode(true);
        const newRowNumber = rows.length + 1;
        newRow.dataset.rowSaved = "false";
        newRow.dataset.rowNumber = String(newRowNumber);
        newRow.classList.remove("po-line-item-saved");

        newRow.querySelectorAll("[id]").forEach((element) => {
            element.id = `${element.id.replace(/-\d+$/, "")}-${newRowNumber}`;
        });

        newRow.querySelectorAll("input").forEach((input) => {
            if (input.name === "unit-price") {
                input.value = "0.00";
            } else {
                input.value = "";
            }
        });
        const newTypeSelect = getRowField(newRow, "garment_type_id");
        if (newTypeSelect) newTypeSelect.value = "";

        lineItemsBody.appendChild(newRow);
        currentRow = newRow;
        refreshLineItems();
    });

    // Save the current row locally, or remove a row and refresh sequence-based codes.
    lineItemsTable.addEventListener("click", (event) => {
        const saveButton = event.target.closest("[data-row-save]");
        const removeButton = event.target.closest("[data-row-remove]");

        if (saveButton && !saveButton.disabled) {
            const row = saveButton.closest("tr[data-row-saved]");
            if (!row) return;
            row.dataset.rowSaved = "true";
            row.classList.add("po-line-item-saved");
            currentRow = row;
            refreshLineItems();
            return;
        }

        if (removeButton && !removeButton.disabled) {
            const row = removeButton.closest("tr[data-row-saved]");
            if (!row) return;

            if (getRows().length === 1) {
                row.querySelectorAll("input").forEach((input) => {
                    input.value = input.name === "unit-price" ? "0.00" : "";
                });
                const typeSelect = getRowField(row, "garment_type_id");
                if (typeSelect) typeSelect.value = "";
                row.dataset.rowSaved = "false";
                row.classList.remove("po-line-item-saved");
                currentRow = row;
            } else {
                row.remove();
                getRows().forEach((remainingRow) => {
                    remainingRow.dataset.rowSaved = "false";
                    remainingRow.classList.remove("po-line-item-saved");
                });
                currentRow = getRows().at(-1) || null;
            }
            refreshLineItems();
        }
    });

    // Editing a row makes it the current unsaved row.
    lineItemsBody.addEventListener("input", (event) => {
        const row = event.target.closest("tr[data-row-saved]");
        if (!row) return;
        row.dataset.rowSaved = "false";
        row.classList.remove("po-line-item-saved");
        currentRow = row;
        refreshLineItems();
    });

    lineItemsBody.addEventListener("change", (event) => {
        const row = event.target.closest("tr[data-row-saved]");
        if (!row) return;
        row.dataset.rowSaved = "false";
        row.classList.remove("po-line-item-saved");
        currentRow = row;
        refreshLineItems();
    });

    // Header changes alter every generated item code, so all rows need resaving.
    const handleHeaderChange = () => {
        getRows().forEach((row) => {
            row.dataset.rowSaved = "false";
            row.classList.remove("po-line-item-saved");
        });
        currentRow = getRows().at(-1) || null;
        refreshLineItems();
    };

    [poNumberInput].forEach((input) => {
        input.addEventListener("input", handleHeaderChange);
        input.addEventListener("change", handleHeaderChange);
    });

    [orderDateInput, dueDateInput].forEach((input) => {
        if (!input) return;
        input.addEventListener("input", refreshLineItems);
        input.addEventListener("change", refreshLineItems);
    });

    if (customerSelect) {
        customerSelect.addEventListener("change", () => {
            updateCustomerCode();
            handleHeaderChange();
        });
        updateCustomerCode();
    }

    refreshLineItems();
});
