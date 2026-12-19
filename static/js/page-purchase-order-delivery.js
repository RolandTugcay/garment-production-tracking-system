// Purchase Order Delivery - Void Delivery Feature

document.addEventListener('DOMContentLoaded', function () {
    // Void delivery button handler
    const voidButtons = document.querySelectorAll('.void-delivery-btn');
    const voidModal = document.getElementById('modal-void-delivery');
    const voidMessage = document.getElementById('modal-void-delivery-message');
    const voidForm = document.getElementById('delivery-form-void');

    if (!voidModal || !voidMessage || !voidForm) {
        return;
    }

    voidButtons.forEach(function (button) {
        button.addEventListener('click', function () {
            const deliveryId = button.dataset.deliveryId;
            const deliveryCode = button.dataset.deliveryCode;
            const hasRedelivery = button.dataset.hasRedelivery === 'true';
            const isRedelivery = button.dataset.isRedelivery === 'true';

            // Set form action to the void endpoint
            voidForm.action = `/deliveries/${deliveryId}/void`;

            // Build message based on delivery type
            let message = `Are you sure you want to void <strong>${deliveryCode}</strong>?`;
            if (isRedelivery) {
                message += ` This is a redelivery. Voiding it will reset the original delivery to 'Needs rework' so it can be redelivered again.`;
            } else if (hasRedelivery) {
                message += ` This delivery has subsequent redeliveries. Voiding will also void all succeeding redeliveries and their rejections.`;
            } else {
                message += ` This will also void all associated rejections.`;
            }
            message += ` This action cannot be undone.`;

            voidMessage.innerHTML = message;
        });
    });

    // Clear form action and void reason when modal is closed
    voidModal.addEventListener('hidden.bs.modal', function () {
        voidForm.action = '#';
        const voidReason = document.getElementById('void_reason');
        if (voidReason) {
            voidReason.value = '';
        }
    });
});