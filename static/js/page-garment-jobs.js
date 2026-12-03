const garmentJobModalSave = document.getElementById("modal-save-garment-job");
const garmentJobModalDelete = document.getElementById("modal-delete-garment-job");
const garmentJobRateInput = document.getElementById("new-garment-job-rate-per-unit");

if (garmentJobRateInput) {
    const validateRatePrecision = () => {
        const decimalPart = garmentJobRateInput.value.split(".")[1] || "";
        garmentJobRateInput.setCustomValidity(
            decimalPart.length > 2
                ? "Rate per piece can have no more than 2 decimal places."
                : "",
        );
    };

    garmentJobRateInput.addEventListener("input", validateRatePrecision);
    garmentJobRateInput.addEventListener("change", validateRatePrecision);
}

const powerSwitch = document.getElementById("powerSwitch");
const powerLabel = document.getElementById("powerLabel");
const reorderForm = document.getElementById("reorder-sequence-form");
const reorderSubmit = document.getElementById("reorder-seq-submit");
const reorderIdsContainer = document.getElementById("reorder-job-ids");
const reorderConfirmation = document.getElementById("modal-confirm-reorder");
const confirmReorderButton = document.getElementById("confirm-reorder-submit");
const garmentJobsBody = document.querySelector(".garment-jobs-table tbody");

if (
    powerSwitch &&
    powerLabel &&
    reorderForm &&
    reorderSubmit &&
    reorderIdsContainer &&
    garmentJobsBody &&
    window.Sortable
) {
    const originalRows = Array.from(
        garmentJobsBody.querySelectorAll("tr[data-garment-job-id]"),
    );
    const sequenceOffset = Number.parseInt(
        garmentJobsBody.dataset.sequenceOffset || "0",
        10,
    );

    const updateSequencePreview = () => {
        garmentJobsBody
            .querySelectorAll("tr[data-garment-job-id]")
            .forEach((row, index) => {
                const sequence = row.querySelector(".sequence-number");
                if (sequence) {
                    sequence.textContent = String(sequenceOffset + index + 1);
                }
            });
    };

    const sortableJobs = new Sortable(garmentJobsBody, {
        animation: 180,
        disabled: true,
        draggable: "tr[data-garment-job-id]",
        handle: ".drag-handle",
        onEnd: updateSequencePreview,
    });

    powerSwitch.addEventListener("change", () => {
        const isOn = powerSwitch.checked;
        powerLabel.textContent = isOn
            ? "Reorder Sequence: On"
            : "Reorder Sequence: Off";
        reorderSubmit.style.display = isOn ? "inline-block" : "none";
        sortableJobs.option("disabled", !isOn);

        garmentJobsBody.querySelectorAll(".drag-handle").forEach((handle) => {
            handle.style.display = isOn ? "inline-block" : "none";
            handle.style.cursor = isOn ? "grab" : "default";
        });

        if (isOn) {
            updateSequencePreview();
            return;
        }

        // Turning reorder mode off discards the unsaved preview and restores the original order.
        originalRows.forEach((row) => garmentJobsBody.appendChild(row));
        updateSequencePreview();
    });

    reorderForm.addEventListener("submit", (event) => {
        event.preventDefault();
        if (!powerSwitch.checked || originalRows.length < 2) return;

        reorderIdsContainer.replaceChildren();
        garmentJobsBody
            .querySelectorAll("tr[data-garment-job-id]")
            .forEach((row) => {
                const input = document.createElement("input");
                input.type = "hidden";
                input.name = "ordered_job_ids";
                input.value = row.dataset.garmentJobId;
                reorderIdsContainer.appendChild(input);
            });

        if (reorderConfirmation && window.bootstrap?.Modal) {
            window.bootstrap.Modal.getOrCreateInstance(reorderConfirmation).show();
        }
    });

    if (confirmReorderButton) {
        confirmReorderButton.addEventListener("click", () => {
            window.bootstrap.Modal.getOrCreateInstance(reorderConfirmation).hide();
            reorderForm.submit();
        });
    }
}

if (garmentJobModalSave) {
    garmentJobModalSave.addEventListener("show.bs.modal", (event) => {
        const button = event.relatedTarget;
        const saveForm = document.getElementById("garment-job-form-save");
        const garmentTypeInput = document.getElementById("new-garment-job-type");
        const nameInput = document.getElementById("new-garment-job-name");
        const sequenceNumberInput = document.getElementById(
            "new-garment-job-sequence-number",
        );
        const ratePerUnitInput = document.getElementById(
            "new-garment-job-rate-per-unit",
        );
        const descriptionInput = document.getElementById(
            "new-garment-job-description",
        );
        const title = document.getElementById("modal-save-garment-job-label");

        if (
            !button ||
            !saveForm ||
            !garmentTypeInput ||
            !nameInput ||
            !sequenceNumberInput ||
            !ratePerUnitInput ||
            !descriptionInput ||
            !title
        ) {
            return;
        }

        const editUrl = button.dataset.editUrl;
        const garmentTypeId = button.dataset.garmentTypeId || "";
        const suppliedGarmentTypeName = button.dataset.garmentTypeName || "";

        saveForm.reset();
        garmentTypeInput.value = garmentTypeId;
        ratePerUnitInput.value = "0.00";

        if (editUrl) {
            saveForm.action = editUrl;
            nameInput.value = button.dataset.garmentJobName || "";
            sequenceNumberInput.value =
                button.dataset.garmentJobSequenceNumber || "";
            ratePerUnitInput.value =
                button.dataset.garmentJobRatePerUnit || "0.00";
            descriptionInput.value =
                button.dataset.garmentJobDescription || "";

            const selectedTypeName = suppliedGarmentTypeName;
            title.textContent = selectedTypeName
                ? `Edit garment job — ${selectedTypeName}`
                : "Edit garment job";
        } else {
            saveForm.action = saveForm.dataset.createUrl;
            sequenceNumberInput.value = "";
            descriptionInput.value = "";
            title.textContent = suppliedGarmentTypeName
                ? `Add garment job — ${suppliedGarmentTypeName}`
                : "Add garment job";
        }
    });
}

if (garmentJobModalDelete) {
    garmentJobModalDelete.addEventListener("show.bs.modal", (event) => {
        const deleteButton = event.relatedTarget;
        const deleteForm = document.getElementById("garment-job-form-del");
        const deleteMessage = document.getElementById(
            "modal-delete-garment-job-message",
        );

        if (!deleteButton || !deleteForm || !deleteMessage) return;

        deleteForm.reset();
        deleteForm.action = deleteButton.dataset.deleteUrl || "#";

        const garmentJobName =
            deleteButton.dataset.garmentJobName || "this garment job";
        deleteMessage.textContent =
            `Are you sure you want to delete ${garmentJobName}?`;
    });
}
