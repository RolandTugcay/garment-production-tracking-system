// Read the text content of a table cell, trimmed.
function getCellValue(cell) {
    return cell ? cell.textContent.trim() : "";
}

async function bulkInsert() {
    const form = document.getElementById("production-batch-save");
    const rows = document.querySelectorAll('#create-batch-items tbody tr');

    const data = [];

    rows.forEach(row => {
        // Only include rows the user has checked.
        const checkbox = row.querySelector('input[type="checkbox"]');
        if (!checkbox || !checkbox.checked) return;

        const cells = row.querySelectorAll('td');
        const inputs = cells[0].querySelectorAll('input');

        data.push({
            purchase_order_id: cells[0].querySelector('[name="purchase_order_id"]').value,
            garment_type_id: cells[0].querySelector ('[name="garment_type_id"]').value,
            po_number: getCellValue(cells[1]),
            customer_code: getCellValue(cells[2]),
            garment_type_code: getCellValue(cells[3]),
            brand: getCellValue(cells[4]),
            item_code: getCellValue(cells[5]),
            style_name: getCellValue(cells[6]),
            batch_quantity: parseInt(getCellValue(cells[7]))
        });
    });

    if (!data.length) {
        window.alert("Select at least one batch to create.");
        return;
    }

    const token = form?.querySelector('input[name="csrf_token"]')?.value || "";

    try {
        const response = await fetch(form.action, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': token
            },
            body: JSON.stringify(data)
        });

        const result = await response.json().catch(() => ({}));

        if (!response.ok) {
            throw new Error(result.error || "Could not create the production batches.");
        }

        // Success: reload so the flash message and new batch cards appear.
        window.location.reload();
    } catch (error) {
        window.alert(error.message || "Could not create the production batches.");
    }
}

// Batch card images: stretch small images to fill the square frame, but
// scale larger images down to fit inside without distortion. The frame
// itself never resizes; only the painting inside it changes.
const applyBatchImageFit = (image) => {
    if (!image || !image.naturalWidth || !image.naturalHeight) return;

    const frame = image.closest(".batch-image-frame");
    if (!frame) return;

    const frameWidth = frame.clientWidth;
    const frameHeight = frame.clientHeight;
    if (!frameWidth || !frameHeight) return;

    const scale = Math.max(
        frameWidth / image.naturalWidth,
        frameHeight / image.naturalHeight,
    );

    // scale > 1 means the image is smaller than the frame in both
    // dimensions and must stretch (fill); scale <= 1 means it is bigger
    // in at least one dimension and must fit (contain).
    image.classList.toggle("batch-image-fit", scale <= 1);
};

const initBatchImageFits = () => {
    document.querySelectorAll(".batch-image-frame img").forEach((image) => {
        if (image.complete) {
            applyBatchImageFit(image);
        } else {
            image.addEventListener("load", () => applyBatchImageFit(image), { once: true });
        }
    });
};

// Re-evaluate when the viewport or card sizes change (e.g. rotating a
// phone or resizing the window).
window.addEventListener("resize", initBatchImageFits);

// Intercept the modal form submit and run the bulk insert through fetch.
document.addEventListener("DOMContentLoaded", () => {
    initBatchImageFits();

    const form = document.getElementById("production-batch-save");
    if (form) {
        form.addEventListener("submit", (event) => {
            event.preventDefault();
            bulkInsert();
        });

        // Batches from the same purchase order are created together: checking
        // one checkbox checks (or unchecks) every row with the same PO id.
        form.querySelectorAll(".create-batch-checkbox").forEach((checkbox) => {
            checkbox.addEventListener("change", () => {
                const poId = checkbox.dataset.poId;
                if (!poId) return;
                form.querySelectorAll(`.create-batch-checkbox[data-po-id="${poId}"]`).forEach((sibling) => {
                    sibling.checked = checkbox.checked;
                });
            });
        });
    }

    // Pencil button on each batch card opens a local file picker and
    // uploads the chosen image to update the batch's picture.
    const csrfToken = document.querySelector('input[name="csrf_token"]')?.value || "";

    document.querySelectorAll(".batch-image-select").forEach((selectButton) => {
        const batchId = selectButton.dataset.batchId;
        const fileInput = document.getElementById(`batch-image-input-${batchId}`);
        if (!fileInput) return;

        selectButton.addEventListener("click", () => fileInput.click());

        fileInput.addEventListener("change", async () => {
            const selectedFile = fileInput.files?.[0];
            if (!selectedFile) return;

            const uploadUrl = selectButton.dataset.uploadUrl;
            const image = document.getElementById(`batch-image-${batchId}`);

            const formData = new FormData();
            formData.append("image", selectedFile);

            selectButton.disabled = true;
            try {
                const response = await fetch(uploadUrl, {
                    method: "POST",
                    credentials: "same-origin",
                    headers: { "X-CSRFToken": csrfToken },
                    body: formData,
                });
                const result = await response.json().catch(() => ({}));

                if (!response.ok) {
                    throw new Error(result.error || "Could not update the batch image.");
                }

                // Swap in the stored image immediately.
                if (image && result.image_url) {
                    image.src = result.image_url;
                    image.addEventListener("load", () => applyBatchImageFit(image), { once: true });
                }
            } catch (error) {
                window.alert(error.message || "Could not update the batch image.");
            } finally {
                selectButton.disabled = false;
                fileInput.value = "";
            }
        });
    });

    // Details button on each batch card opens the details modal, fetches the
    // batch's size/color/quantity breakdown, and fills the modal's table.
    const detailsModal = document.getElementById("modal-production-batch-details");
    const detailsModalInstance = detailsModal && window.bootstrap ? bootstrap.Modal.getOrCreateInstance(detailsModal) : null;
    const detailsCodeLabel = document.getElementById("modal-production-batch-details-code");
    const detailsTableBody = document.getElementById("production-batch-details-body");

    const escapeHtml = (value) => {
        const div = document.createElement("div");
        div.textContent = value;
        return div.innerHTML;
    };

    document.querySelectorAll(".batch-actions button[data-batch-details-url]").forEach((detailsButton) => {
        detailsButton.addEventListener("click", async () => {
            if (!detailsModalInstance || !detailsTableBody) {
                return;
            }

            detailsCodeLabel.textContent = detailsButton.dataset.batchCode
                ? ` — ${detailsButton.dataset.batchCode}`
                : "";
            detailsTableBody.innerHTML = '<tr><td colspan="4" class="text-center fs-7">Loading…</td></tr>';
            detailsModalInstance.show();

            try {
                const response = await fetch(detailsButton.dataset.batchDetailsUrl, {
                    credentials: "same-origin",
                });
                const result = await response.json().catch(() => ({}));

                if (!response.ok) {
                    throw new Error(result.error || "Could not load the batch details.");
                }

                if (!result.items.length) {
                    detailsTableBody.innerHTML =
                        '<tr><td colspan="4" class="text-center fs-7">No items found.</td></tr>';
                    return;
                }

                detailsTableBody.innerHTML = result.items.map((item) => `
                    <tr class="align-middle">
                        <td>${escapeHtml(item.color)}</td>
                        <td>${escapeHtml(item.size)}</td>
                        <td class="text-center">${escapeHtml(String(item.quantity))}</td>
                        <td class="text-center">${escapeHtml(String(item.inspected))}</td>
                        <td class="text-center">${escapeHtml(String(item.passed))}</td>
                        <td class="text-center">${escapeHtml(String(item.rejected))}</td>
                        <td>
                            <div class="progress progress-xs progress-striped active">
                              <div class="progress-bar text-bg-success" style="width: ${escapeHtml(String(item.progress_pct))}%"></div>
                            </div>
                        </td>
                        <td class="text-center"><span class="badge green">${escapeHtml(String(item.progress_pct))}%</span></td>
                        <td class="text-center">${escapeHtml(String(item.delivered_quantity))}</td>
                        <td class="text-center">${escapeHtml(String(item.delivered_passed))}</td>
                        <td class="text-center">${escapeHtml(String(item.delivered_rejected))}</td>
                        <td>
                            <div class="progress progress-xs progress-striped active">
                              <div class="progress-bar text-bg-success" style="width: ${escapeHtml(String(item.delivered_pct))}%"></div>
                            </div>
                        </td>
                        <td class="text-center"><span class="badge green">${escapeHtml(String(item.delivered_pct))}%</span></td>
                        <td>₱${escapeHtml(item.unit_price)}</td>
                    </tr>
                `).join("");

                const totals = result.totals || {};

                 detailsTableBody.innerHTML += `
                    <tr class="align-middle">
                        <td class="text-center" colspan="2"></td>
                        <td class="text-center">${escapeHtml(String(totals.quantity ?? 0))}</td>
                        <td class="text-center">${escapeHtml(String(totals.inspected ?? 0))}</td>
                        <td class="text-center">${escapeHtml(String(totals.passed ?? 0))}</td>
                        <td class="text-center">${escapeHtml(String(totals.rejected ?? 0))}</td>
                        <td>
                            <div class="progress progress-xs progress-striped active">
                              <div class="progress-bar text-bg-success" style="width: ${escapeHtml(String(totals.total_inspected_progress_pct ?? 0))}%"></div>
                            </div>
                        </td>
                        <td class="text-center"><span class="badge green">${escapeHtml(String(totals.total_inspected_progress_pct ?? 0))}%</span></td>
                        <td class="text-center">${escapeHtml(String(totals.delivered_quantity ?? 0))}</td>
                        <td class="text-center">${escapeHtml(String(totals.delivered_passed ?? 0))}</td>
                        <td class="text-center">${escapeHtml(String(totals.delivered_rejected ?? 0))}</td>
                        <td>
                            <div class="progress progress-xs progress-striped active">
                              <div class="progress-bar text-bg-success" style="width: ${escapeHtml(String(totals.total_delivered_progress_pct ?? 0))}%"></div>
                            </div>
                        </td>
                        <td class="text-center"><span class="badge green">${escapeHtml(String(totals.total_delivered_progress_pct ?? 0))}%</span></td>
                        <td></td>
                    </tr>`
            } catch (error) {
                detailsTableBody.innerHTML =
                    '<tr><td colspan="4" class="text-center fs-7 text-danger">Could not load the batch details.</td></tr>';
                window.alert(error.message || "Could not load the batch details.");
            }
        });
    });

    // Change-status modal: show the batch code in the header and restyle the
    // select to match the chosen status (In-production = border-success bg-success-subtle, Canceled = border-danger bg-danger-subtle,
    // no selection = border-secondary bg-secondary-subtle).
    const changeStatusModal = document.getElementById("modal-production-batch-change-status");
    const changeStatusForm = document.getElementById("production-batch-change-status");
    const changeStatusLabel = document.getElementById("modal-production-batch-change-status-code");
    const changeStatusSelect = document.getElementById("batch-new-status");
    const changeStatusModalInstance = changeStatusModal && window.bootstrap
        ? bootstrap.Modal.getOrCreateInstance(changeStatusModal)
        : null;

    const STATUS_BADGE_CLASSES = {
        "In-production": ["border-success", "bg-success-subtle"],
        "Canceled": ["border-danger", "bg-danger-subtle"],
        "": ["border-secondary", "bg-secondary-subtle"],
    };
    const ALL_STATUS_BADGE_CLASSES = [...new Set(Object.values(STATUS_BADGE_CLASSES).flat())];

    const applyStatusBadge = () => {
        if (!changeStatusSelect) return;
        const value = changeStatusSelect.value;
        changeStatusSelect.classList.remove(...ALL_STATUS_BADGE_CLASSES);
        (STATUS_BADGE_CLASSES[value] || STATUS_BADGE_CLASSES[""]).forEach((className) => {
            changeStatusSelect.classList.add(className);
        });
    };

    document.querySelectorAll("a[data-bs-target='#modal-production-batch-change-status']").forEach((anchor) => {
        anchor.addEventListener("click", () => {
            if (!changeStatusForm) return;
            changeStatusForm.dataset.batchId = anchor.dataset.batchId || "";
            if (changeStatusLabel) {
                changeStatusLabel.textContent = anchor.dataset.batchCode
                    ? ` — ${anchor.dataset.batchCode}`
                    : "";
            }
            if (changeStatusSelect) {
                // Only the transition away from the current status is offered:
                // In-production batches can only move to Canceled, and Canceled
                // batches can only move back to In-production.
                const inProductionOption = changeStatusSelect.querySelector('option[value="In-production"]');
                const canceledOption = changeStatusSelect.querySelector('option[value="Canceled"]');
                const currentStatus = anchor.dataset.batchStatus || "";
                if (inProductionOption) {
                    inProductionOption.hidden = currentStatus === "In-production";
                }
                if (canceledOption) {
                    canceledOption.hidden = currentStatus === "Canceled";
                }
                changeStatusSelect.value = "";
            }
            applyStatusBadge();
        });
    });

    changeStatusSelect?.addEventListener("change", applyStatusBadge);

    changeStatusForm?.addEventListener("submit", async (event) => {
        event.preventDefault();

        const batchId = changeStatusForm.dataset.batchId;
        const status = changeStatusSelect?.value || "";
        if (!batchId || !status) {
            window.alert("Select a status to change to.");
            return;
        }

        // Ask before committing the change.
        const batchCode = changeStatusLabel?.textContent.replace(/^ — /, "") || `#${batchId}`;
        const confirmed = window.confirm(
            `Change the status of production batch ${batchCode} to "${status}"?`
            + (status === "Canceled"
                ? "\nIf this is the batch's purchase order's last active batch, the purchase order will also be canceled."
                : "")
        );
        if (!confirmed) return;

        const token = changeStatusForm.querySelector('input[name="csrf_token"]')?.value || "";
        const submitButton = changeStatusForm.querySelector('button[type="submit"]');
        submitButton && (submitButton.disabled = true);

        try {
            const response = await fetch(`/production_batch/${batchId}/status`, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/x-www-form-urlencoded",
                    "X-CSRFToken": token,
                },
                body: new URLSearchParams({ batch_new_status: status }),
            });
            const result = await response.json().catch(() => ({}));

            if (!response.ok) {
                throw new Error(result.error || "Could not change the batch status.");
            }

            changeStatusModalInstance?.hide();
            // Reload so the flash message and updated badges appear.
            window.location.reload();
        } catch (error) {
            window.alert(error.message || "Could not change the batch status.");
        } finally {
            submitButton && (submitButton.disabled = false);
        }
    });
});

// progress bar
document.querySelectorAll('.progress-bar[data-progress]').forEach((el) => {
    const raw = Number(el.dataset.progress);
    const pct = Number.isFinite(raw) ? Math.min(100, Math.max(0, raw)) : 0;
    el.style.width = `${pct}%`;
  });