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
            batch_code: getCellValue(cells[1]),
            po_number: getCellValue(cells[2]),
            customer_code: getCellValue(cells[3]),
            garment_type_code: getCellValue(cells[4]),
            brand: getCellValue(cells[5]),
            item_code: getCellValue(cells[6]),
            style_name: getCellValue(cells[7]),
            batch_quantity: parseInt(getCellValue(cells[8]))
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
});
