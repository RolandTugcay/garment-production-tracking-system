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

    // Show selected uploads alongside saved attachments and let users remove either kind.
    const attachmentInput = document.getElementById("po-attachment-select");
    const attachmentList = document.getElementById("po-attachment-list");

    if (attachmentInput && attachmentList) {

        const refreshAttachmentList = () => {
            attachmentList.querySelectorAll("[data-pending-file]").forEach((item) => item.remove());

            Array.from(attachmentInput.files || []).forEach((file, index) => {
                const item = document.createElement("li");
                item.className = "list-group-item d-flex justify-content-between align-items-center";
                item.dataset.pendingFile = "true";

                const fileName = document.createElement("span");
                fileName.className = "text-break";
                fileName.textContent = file.name;

                const removeButton = document.createElement("button");
                removeButton.type = "button";
                removeButton.className = "btn btn-sm btn-outline-danger ms-2";
                removeButton.dataset.removePendingFile = String(index);
                removeButton.setAttribute("aria-label", `Remove ${file.name}`);
                removeButton.title = "Remove selected file";
                removeButton.innerHTML = '<i class="bi bi-x" aria-hidden="true"></i>';

                item.append(fileName, removeButton);
                attachmentList.appendChild(item);
            });
        };

        const ALLOWED_ATTACHMENT_EXTENSIONS = [".pdf", ".doc", ".docx", ".png", ".jpg", ".jpeg"];

        // Reject any selected file whose extension is not allowed, with a
        // message listing which files were refused.
        const validateAttachmentFiles = () => {
            const rejected = Array.from(attachmentInput.files || [])
                .filter((file) => {
                    const lastDot = file.name.lastIndexOf(".");
                    const extension = lastDot === -1 ? "" : file.name.slice(lastDot).toLowerCase();
                    return !ALLOWED_ATTACHMENT_EXTENSIONS.includes(extension);
                });

            if (rejected.length) {
                attachmentInput.value = "";
                window.alert(
                    "These file types are not allowed: "
                    + rejected.map((file) => file.name).join(", ")
                    + "\nAllowed types: PDF, DOC, DOCX, PNG, JPG, JPEG."
                );
                return false;
            }
            return true;
        };

        attachmentInput.addEventListener("change", () => {
            if (validateAttachmentFiles()) {
                refreshAttachmentList();
            }
        });
        attachmentList.addEventListener("click", async (event) => {
            const removePendingButton = event.target.closest("[data-remove-pending-file]");
            if (removePendingButton) {
                const removedIndex = Number(removePendingButton.dataset.removePendingFile);
                const transfer = new DataTransfer();
                Array.from(attachmentInput.files || []).forEach((file, index) => {
                    if (index !== removedIndex) transfer.items.add(file);
                });
                attachmentInput.files = transfer.files;
                refreshAttachmentList();
                return;
            }

            const deleteButton = event.target.closest("[data-attachment-delete]");
            if (!deleteButton || deleteButton.disabled) return;

            const token = document.querySelector('input[name="csrf_token"]')?.value;
            deleteButton.disabled = true;
            try {
                const response = await fetch(deleteButton.dataset.deleteUrl, {
                    method: "POST",
                    credentials: "same-origin",
                    headers: { "X-CSRFToken": token || "" },
                });
                const result = await response.json();
                if (!response.ok) throw new Error(result.error || "Could not delete the attachment.");
                deleteButton.closest("li")?.remove();
            } catch (error) {
                deleteButton.disabled = false;
                window.alert(error.message || "Could not delete the attachment.");
            }
        });

        refreshAttachmentList();
    }

    const customerSelect = document.getElementById("customer-id");
    const customerCodeInput = document.getElementById("customer-code");
    const poNumberInput = document.getElementById("po-number");
    const purchaseOrderIdInput = document.getElementById("po-id");
    const notesInput = document.getElementById("notes");
    const lineItemsTable = document.getElementById("po-line-items");
    const lineItemsBody = document.getElementById("po-line-items-body");
    const addItemButton = document.getElementById("btn-add-po-item");
    const form = lineItemsTable?.closest("form");
    const newItemsInput = document.getElementById("new-purchase-order-items");
    const savePoButton = document.getElementById("btn-save-po");
    const cancelPoButton = document.getElementById("btn-cancel-po");

    // Status-driven permissions, mirroring the server-side rules:
    // full edit: Drafted/Received; partial (notes + attachments only): Planned/Sampling/In-production;
    // locked: Canceled/Partially Completed/Completed.
    const PO_STATUS_PERMISSIONS = {
        "drafted": { header: true, notes: true, attachments: true, items: true, cancel: true, save: true },
        "received": { header: true, notes: true, attachments: true, items: true, cancel: true, save: true },
        "planned": { header: false, notes: true, attachments: true, items: false, cancel: true, save: true },
        "sampling": { header: false, notes: true, attachments: true, items: false, cancel: true, save: true },
        "in-production": { header: false, notes: true, attachments: true, items: false, cancel: true, save: true },
        "canceled": { header: false, notes: false, attachments: false, items: false, cancel: false, save: false },
        "partially completed": { header: false, notes: false, attachments: false, items: false, cancel: false, save: false },
        "completed": { header: false, notes: false, attachments: false, items: false, cancel: false, save: false },
    };
    const poStatus = (form?.dataset.poStatus || "").trim().toLowerCase();
    const poPermissions = PO_STATUS_PERMISSIONS[poStatus] || {
        header: false, notes: false, attachments: false, items: false, cancel: false, save: false,
    };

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

    // Update field availability, row validation, and add-row availability.
    const refreshLineItems = () => {
        const headerReady = headerIsReady();
        const rows = getRows();

        rows.forEach((row) => {
            const codeInput = getRowField(row, "code");
            const garmentTypeSelect = getRowField(row, "garment_type_id");
            const brandInput = getRowField(row, "brand");
            const styleNameInput = getRowField(row, "style_name");
            const sizeInput = getRowField(row, "size");
            const colorInput = getRowField(row, "color");
            const quantityInput = getRowField(row, "quantity");
            const saveButton = row.querySelector("[data-row-save]");
            const removeButton = row.querySelector("[data-row-remove]");

            const rowHeaderReady = headerReady && Boolean(garmentTypeSelect?.value);
            const itemsEditable = poPermissions.items;
            if (garmentTypeSelect) garmentTypeSelect.disabled = !itemsEditable || !headerReady;
            if (codeInput) codeInput.disabled = !itemsEditable || !rowHeaderReady;

            row.querySelectorAll(
                'input[name="brand"], input[name="style_name"], input[name="size"], input[name="color"], input[name="quantity"], input[name="unit-price"]',
            ).forEach((input) => {
                input.disabled = !itemsEditable || !rowHeaderReady;
            });

            const rowCanSave = Boolean(
                rowHeaderReady &&
                    codeInput?.value.trim() &&
                    brandInput?.value.trim() &&
                    styleNameInput?.value.trim() &&
                    sizeInput?.value.trim() &&
                    colorInput?.value.trim() &&
                    quantityInput?.value.trim(),
            );
            if (saveButton) {
                saveButton.disabled = !itemsEditable || !rowCanSave || row.dataset.rowSaved === "true";
            }
            if (removeButton) removeButton.disabled = !itemsEditable || !headerReady;
        });

        addItemButton.disabled = !(
            poPermissions.items &&
            headerReady &&
            currentRow &&
            currentRow.dataset.rowSaved === "true"
        );
        lineItemsTable.setAttribute("aria-disabled", String(!headerReady));

        // Keep footer buttons aligned with the status permissions.
        if (savePoButton) savePoButton.disabled = !poPermissions.save;
        if (cancelPoButton) cancelPoButton.disabled = !poPermissions.cancel;

        // Notes follow the status rules independently of the four header fields.
        if (notesInput) notesInput.disabled = !poPermissions.notes;
    };

    // Create the next line item after the current row has been saved.
    addItemButton.addEventListener("click", () => {
        if (addItemButton.disabled) return;

        const rows = getRows();
        const templateRow = rows[0];
        if (!templateRow) return;

        const newRow = templateRow.cloneNode(true);
        newRow.dataset.rowSaved = "false";
        newRow.classList.remove("po-line-item-saved");

        newRow.querySelectorAll("[id]").forEach((element) => {
            element.id = `${element.id.replace(/-\d+$/, "")}-${rows.length + 1}`;
        });

        newRow.querySelectorAll("input").forEach((input) => {
            if (input.name === "purchase_order_item_id") {
                input.value = "";
            } else if (input.name === "unit-price") {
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

    // Save a new row locally; delete persisted rows through the server route.
    lineItemsTable.addEventListener("click", async (event) => {
        const saveButton = event.target.closest("[data-row-save]");
        const removeButton = event.target.closest("[data-row-remove]");

        if (saveButton && !saveButton.disabled) {
            const row = saveButton.closest("tr[data-row-saved]");
            if (!row) return;

            const itemId = getRowField(row, "purchase_order_item_id")?.value.trim();
            if (itemId) {
                saveButton.disabled = true;
                const itemData = {
                    code: getRowField(row, "code")?.value.trim() || "",
                    garment_type_id: getRowField(row, "garment_type_id")?.value || "",
                    brand: getRowField(row, "brand")?.value.trim() || "",
                    style_name: getRowField(row, "style_name")?.value.trim() || "",
                    size: getRowField(row, "size")?.value.trim() || "",
                    color: getRowField(row, "color")?.value.trim() || "",
                    quantity: getRowField(row, "quantity")?.value || "",
                    unit_price: getRowField(row, "unit-price")?.value || "",
                };

                try {
                    const token = document.querySelector('input[name="csrf_token"]')?.value;
                    const response = await fetch(saveButton.dataset.updateUrl, {
                        method: "POST",
                        credentials: "same-origin",
                        headers: {
                            "Content-Type": "application/json",
                            "X-CSRFToken": token || "",
                        },
                        body: JSON.stringify(itemData),
                    });
                    const result = await response.json();
                    if (!response.ok) {
                        throw new Error(result.error || "Could not update the purchase order item.");
                    }

                    row.dataset.rowSaved = "true";
                    row.classList.add("po-line-item-saved");
                    currentRow = row;
                    refreshLineItems();
                } catch (error) {
                    window.alert(error.message || "Could not update the purchase order item.");
                    refreshLineItems();
                }
                return;
            }

            // New rows are held locally until the main purchase order form is submitted.
            row.dataset.rowSaved = "true";
            row.classList.add("po-line-item-saved");
            currentRow = row;
            refreshLineItems();
            return;
        }

        if (removeButton && !removeButton.disabled) {
            const row = removeButton.closest("tr[data-row-saved]");
            if (!row) return;

            const itemId = getRowField(row, "purchase_order_item_id")?.value.trim();
            if (itemId) {
                removeButton.disabled = true;
                try {
                    const token = document.querySelector('input[name="csrf_token"]')?.value;
                    const response = await fetch(removeButton.dataset.deleteUrl, {
                        method: "POST",
                        credentials: "same-origin",
                        headers: { "X-CSRFToken": token || "" },
                    });
                    const result = await response.json();
                    if (!response.ok) {
                        throw new Error(result.error || "Could not delete the purchase order item.");
                    }

                    if (getRows().length === 1) {
                        row.querySelectorAll("input").forEach((input) => {
                            if (input.name === "purchase_order_item_id") {
                                input.value = "";
                            } else {
                                input.value = input.name === "unit-price" ? "0.00" : "";
                            }
                        });
                        const typeSelect = getRowField(row, "garment_type_id");
                        if (typeSelect) typeSelect.value = "";
                        row.dataset.rowSaved = "false";
                        row.classList.remove("po-line-item-saved");
                        currentRow = row;
                    } else {
                        row.remove();
                        currentRow = getRows().at(-1) || null;
                    }
                    refreshLineItems();
                } catch (error) {
                    removeButton.disabled = false;
                    window.alert(error.message || "Could not delete the purchase order item.");
                }
                return;
            }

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

    [poNumberInput, orderDateInput, dueDateInput].forEach((input) => {
        if (!input) return;
        input.addEventListener("input", refreshLineItems);
        input.addEventListener("change", refreshLineItems);
    });

    if (customerSelect) {
        customerSelect.addEventListener("change", () => {
            updateCustomerCode();
            refreshLineItems();
        });
        updateCustomerCode();
    }

    // Send only locally saved rows without database IDs; existing rows are already persisted.
    form?.addEventListener("submit", () => {
        if (!newItemsInput) return;

        const newItems = getRows()
            .filter((row) => {
                const itemId = getRowField(row, "purchase_order_item_id")?.value.trim();
                return !itemId && row.dataset.rowSaved === "true";
            })
            .map((row) => ({
                code: getRowField(row, "code")?.value.trim() || "",
                garment_type_id: getRowField(row, "garment_type_id")?.value || "",
                brand: getRowField(row, "brand")?.value.trim() || "",
                style_name: getRowField(row, "style_name")?.value.trim() || "",
                size: getRowField(row, "size")?.value.trim() || "",
                color: getRowField(row, "color")?.value.trim() || "",
                quantity: getRowField(row, "quantity")?.value || "",
                unit_price: getRowField(row, "unit-price")?.value || "",
            }));

        newItemsInput.value = JSON.stringify(newItems);
    });

    refreshLineItems();
});
