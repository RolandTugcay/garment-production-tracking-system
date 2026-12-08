const garmentTypeModalSave = document.getElementById("modal-save-garment-type");
const garmentTypeModalDel = document.getElementById("modal-delete-garment-type")
const garmentTypeImageInput = document.getElementById("new-garment-type-image");
const garmentTypeImagePreview = document.getElementById("garment-type-image-preview");
const garmentTypeImageSourceSelect = document.getElementById("new-garment-type-image-source");
const garmentTypeImageSourceInput = document.getElementById("garment-type-image-source-input");
const garmentTypeDefaultImageInput = document.getElementById("garment-type-default-image-input");
const garmentTypeGalleryPanel = document.getElementById("garment-type-image-gallery-panel");
const garmentTypeGallery = document.getElementById("garment-type-image-gallery");
const garmentTypeUploadPanel = document.getElementById("garment-type-image-upload-panel");
let garmentTypeImageObjectUrl = null;

const IMAGE_SOURCE_VALUES = { default: "default", upload: "upload" };
let garmentTypeImageSource = "default";

const showGarmentTypeImagePreview = (imageUrl) => {
    if (garmentTypeImageObjectUrl) {
        URL.revokeObjectURL(garmentTypeImageObjectUrl);
        garmentTypeImageObjectUrl = null;
    }

    if (!imageUrl) {
        garmentTypeImagePreview?.removeAttribute("src");
        if (garmentTypeImagePreview) garmentTypeImagePreview.hidden = true;
        return;
    }

    if (imageUrl.startsWith("blob:")) {
        garmentTypeImageObjectUrl = imageUrl;
    }
    if (garmentTypeImagePreview) {
        garmentTypeImagePreview.src = imageUrl;
        garmentTypeImagePreview.hidden = false;
    }
};

const setGarmentTypeGallerySelection = (imageName) => {
    garmentTypeGallery?.querySelectorAll(".garment-type-gallery-item").forEach((item) => {
        const isSelected = item.dataset.imageName === imageName;
        item.classList.toggle("selected", isSelected);
        item.setAttribute("aria-pressed", isSelected ? "true" : "false");
    });
};

const clearGarmentTypeGallerySelection = () => {
    garmentTypeGallery?.querySelectorAll(".garment-type-gallery-item").forEach((item) => {
        item.classList.remove("selected");
        item.setAttribute("aria-pressed", "false");
    });
};

const setGarmentTypeImageSource = (source) => {
    garmentTypeImageSource = source;

    const isDefault = source === IMAGE_SOURCE_VALUES.default;
    const isUpload = source === IMAGE_SOURCE_VALUES.upload;

    if (garmentTypeGalleryPanel) garmentTypeGalleryPanel.hidden = !isDefault;
    if (garmentTypeUploadPanel) garmentTypeUploadPanel.hidden = !isUpload;

    // Hidden inputs drive what the form submits; "none" is the neutral state.
    if (garmentTypeImageSourceInput) {
        garmentTypeImageSourceInput.value = source || "none";
    }

    if (!isUpload && garmentTypeImageInput) {
        garmentTypeImageInput.value = "";
    }

    if (!isDefault) {
        clearGarmentTypeGallerySelection();
        if (garmentTypeDefaultImageInput) garmentTypeDefaultImageInput.value = "";
    }

    if (isDefault && !garmentTypeDefaultImageInput?.value) {
        showGarmentTypeImagePreview("");
    }
};

garmentTypeImageSourceSelect?.addEventListener("change", () => {
    setGarmentTypeImageSource(garmentTypeImageSourceSelect.value);
});

garmentTypeGallery?.addEventListener("click", (event) => {
    const item = event.target.closest(".garment-type-gallery-item");
    if (!item) return;

    setGarmentTypeGallerySelection(item.dataset.imageName);
    if (garmentTypeDefaultImageInput) {
        garmentTypeDefaultImageInput.value = item.dataset.imageName;
    }
    showGarmentTypeImagePreview(item.dataset.imageUrl);
});

garmentTypeImageInput?.addEventListener("change", () => {
    const selectedImage = garmentTypeImageInput.files?.[0];
    showGarmentTypeImagePreview(selectedImage ? URL.createObjectURL(selectedImage) : "");
});

const resetGarmentTypeImageControls = (existingImageUrl, existingImageName) => {
    if (!garmentTypeImageSourceSelect) return;

    if (existingImageUrl) {
        const knownDefault = existingImageName
            ? garmentTypeGallery?.querySelector(`.garment-type-gallery-item[data-image-name="${existingImageName}"]`)
            : null;

        if (knownDefault) {
            garmentTypeImageSourceSelect.value = IMAGE_SOURCE_VALUES.default;
            setGarmentTypeImageSource(IMAGE_SOURCE_VALUES.default);
            setGarmentTypeGallerySelection(existingImageName);
            if (garmentTypeDefaultImageInput) {
                garmentTypeDefaultImageInput.value = existingImageName;
            }
        } else {
            // Image is a previous upload, not part of the built-in gallery.
            garmentTypeImageSourceSelect.value = IMAGE_SOURCE_VALUES.upload;
            setGarmentTypeImageSource(IMAGE_SOURCE_VALUES.upload);
        }
        showGarmentTypeImagePreview(existingImageUrl);
        return;
    }

    garmentTypeImageSourceSelect.value = IMAGE_SOURCE_VALUES.default;
    setGarmentTypeImageSource(IMAGE_SOURCE_VALUES.default);
    showGarmentTypeImagePreview("");
};

garmentTypeModalSave.addEventListener("show.bs.modal", (event) => {
    const button = event.relatedTarget;
    const saveForm = document.getElementById("garment-type-form-save");
    const codeInput = document.getElementById("new-garment-type-code");
    const nameInput = document.getElementById("new-garment-type-name");
    const descriptionInput = document.getElementById("new-garment-type-description");
    const statusInput = document.getElementById("new-garment-type-status");
    const title = document.getElementById("modal-save-garment-type-label");
    const imageInput = document.getElementById("new-garment-type-image");

    const editUrl = button?.dataset.editUrl;

    if (editUrl) {
        saveForm.action = editUrl;
        imageInput.value = "";
        codeInput.value = button.dataset.garmentTypeCode || "";
        codeInput.readOnly = true;
        codeInput.disabled = true;

        nameInput.value = button.dataset.garmentTypeName || "";
        descriptionInput.value =button.dataset.garmentTypeDescription || "";
        statusInput.value = button.dataset.garmentTypeStatus || "";

        // Existing record images are stored as "images/garment_types/<file>" or
        // "uploads/garment_types/<file>"; only gallery images can be preselected.
        const existingImageUrl = button.dataset.garmentTypeImage || "";
        const existingImageName = existingImageUrl.split("/").pop() || "";
        resetGarmentTypeImageControls(existingImageUrl, existingImageName);

        title.textContent = "Edit garment type";
    } else {
        saveForm.action = saveForm.dataset.createUrl;
        saveForm.reset();
        garmentTypeImageSourceSelect.value = IMAGE_SOURCE_VALUES.default;
        setGarmentTypeImageSource(IMAGE_SOURCE_VALUES.default);
        clearGarmentTypeGallerySelection();
        if (garmentTypeDefaultImageInput) garmentTypeDefaultImageInput.value = "";
        showGarmentTypeImagePreview("");

        codeInput.readOnly = false;
        codeInput.required = true;
        codeInput.disabled = false;
        descriptionInput.value = "";
        title.textContent = "Add new garment type";
    }

});

garmentTypeModalDel.addEventListener("show.bs.modal", (event) => {
    const deleteButton = event.relatedTarget;
    if (!deleteButton) return;
        const deleteForm = document.getElementById("garment-type-form-del");
        const deleteMessage = document.getElementById("modal-delete-garment-type-message"
    );

    const garmentTypeId = deleteButton.dataset.garmentTypeId;
    const garmentTypeName = deleteButton.dataset.garmentTypeName || "this garment type";

    deleteForm.action = deleteButton.dataset.deleteUrl;
    deleteMessage.textContent = `Are you sure you want to delete ${garmentTypeName}?`;
});
