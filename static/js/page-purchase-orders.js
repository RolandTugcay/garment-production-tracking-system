const poModalDel = document.getElementById("modal-delete-purchase-order")

poModalDel.addEventListener("show.bs.modal", (event) => {
    const deleteButton = event.relatedTarget;
    if (!deleteButton) return;
        const deleteForm = document.getElementById("purchase-order-form-del");
        const deleteMessage = document.getElementById("modal-delete-purchase-order-message"
    );

    const purchaseOrderId = deleteButton.dataset.purchaseOrderId;
    const poNumber = deleteButton.dataset.purchaseOrderNumber;

    deleteForm.action = deleteButton.dataset.deleteUrl;
    deleteMessage.textContent = `Are you sure you want to delete ${poNumber}?`;
});

// progress bar
document.querySelectorAll('.progress-bar[data-progress]').forEach((el) => {
    const raw = Number(el.dataset.progress);
    const pct = Number.isFinite(raw) ? Math.min(100, Math.max(0, raw)) : 0;
    el.style.width = `${pct}%`;
  });