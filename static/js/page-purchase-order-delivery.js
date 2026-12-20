// Purchase Order Delivery - Tabulator Table

document.addEventListener('DOMContentLoaded', function () {
    // Parse deliveries data from the container's data attribute
    const tableElement = document.getElementById('table-deliveries');
    if (!tableElement) return;

    const deliveries = JSON.parse(tableElement.dataset.deliveries);
    const userRole = tableElement.dataset.userRole || '';

    // Status formatter - returns appropriate badge class
    function statusFormatter(cell, formatterParams, onRendered) {
        const value = cell.getValue();
        let badgeClass = 'gray';
        let displayText = value || 'Drafted';

        if (value === 'Completed') {
            badgeClass = 'green';
        } else if (value === 'Needs rework') {
            badgeClass = 'yellow';
        } else if (value === 'Voided') {
            badgeClass = 'gray';
        }

        const span = document.createElement('span');
        span.className = `badge ${badgeClass}`;
        span.textContent = displayText;
        return span;
    }

    // Quantity formatter - shows formatted number with color for rejected
    function rejectedQuantityFormatter(cell, formatterParams, onRendered) {
        const value = cell.getValue();
        const rowData = cell.getRow().getData();
        const hasRedelivery = rowData.redelivery_id !== null && rowData.redelivery_id !== 0;

        const span = document.createElement('span');
        if (value > 0) {
            span.style.color = hasRedelivery ? '#16a829' : '#dc3545'; // green for redelivery, red for original
        } else {
            span.style.color = '';
        }
        span.textContent = value.toLocaleString();
        return span;
    }

    // Passed quantity formatter - shows formatted number
    function passedQuantityFormatter(cell, formatterParams, onRendered) {
        const value = cell.getValue();
        return value.toLocaleString();
    }

    // Total quantity formatter - shows formatted number
    function totalQuantityFormatter(cell, formatterParams, onRendered) {
        const value = cell.getValue();
        return value.toLocaleString();
    }

    // Code formatter - creates a link to the delivery form
    function codeFormatter(cell, formatterParams, onRendered) {
        const value = cell.getValue();
        const rowData = cell.getRow().getData();
        const deliveryId = rowData.id;

        const link = document.createElement('a');
        link.href = `/deliveries/${deliveryId}/view/form`;
        link.title = 'View delivery items';
        link.className = 'text-primary';
        link.style.fontWeight = '500';
        link.textContent = value;

        return link;
    }

    // Redelivery code formatter - shows link if redelivery exists
    function redeliveryCodeFormatter(cell, formatterParams, onRendered) {
        const value = cell.getValue();
        if (!value) return '';

        const rowData = cell.getRow().getData();
        const redeliveryId = rowData.redelivery_id;

        const link = document.createElement('a');
        link.href = `/deliveries/${redeliveryId}/view/form`;
        link.title = 'View delivery items';
        link.textContent = value;

        return link;
    }

    // Actions column formatter - includes Rejections, Redeliver, Void buttons
    //
    // Button visibility/enable matrix:
    // | button    | no rejection | with rejection | w/ rejection + redelivery_id null | w/ rejection + redelivery_id set |
    // | void      | show, enable | show, enable   | show, enable                      | show, disable                    |
    // | redeliver | hide         | show, enable   | show, enable                      | hide                             |
    // | rejection | show, enable | show, enable   | show, enable                      | show, enable                     |
    function actionsFormatter(cell, formatterParams, onRendered) {
        const rowData = cell.getRow().getData();
        const code = rowData.code || '';
        const deliveryId = rowData.id;
        const rejectedQty = rowData.rejected_quantity || 0;
        const hasRejection = rejectedQty > 0;
        const isRedelivery = rowData.redelivery_id !== null && rowData.redelivery_id !== undefined && rowData.redelivery_id !== 0;

        const container = document.createElement('div');
        // Flex containers ignore text-align (which is what Tabulator's hozAlign sets),
        // so right-alignment is done here with justify-content instead.
        container.className = 'd-flex gap-1 justify-content-end';

        // Redeliver button - show only when the delivery has rejections and is not itself a redelivery.
        if (hasRejection && !isRedelivery) {
            const redeliverBtn = document.createElement('button');
            redeliverBtn.type = 'button';
            redeliverBtn.className = 'btn btn-sm btn-outline-primary';
            redeliverBtn.title = 'Redeliver';
            redeliverBtn.setAttribute('aria-label', `Redeliver ${code}`);
            redeliverBtn.innerHTML = '<i class="bi bi-truck" aria-hidden="true"></i>';
            redeliverBtn.addEventListener('click', function() {
                window.location.href = `/deliveries/${deliveryId}/redeliver/form`;
            });
            container.appendChild(redeliverBtn);
        }

        // Rejections button - always shown and enabled.
        const rejectionsBtn = document.createElement('a');
        rejectionsBtn.href = `/deliveries/${deliveryId}/rejections`;
        rejectionsBtn.className = 'btn btn-sm btn-outline-warning';
        rejectionsBtn.title = 'Rejections';
        rejectionsBtn.setAttribute('aria-label', `Manage rejections for ${code}`);
        rejectionsBtn.innerHTML = '<i class="bi bi-hand-thumbs-down" aria-hidden="true"></i>';
        container.appendChild(rejectionsBtn);

        // Void button - always shown; disabled when already voided or when this
        // delivery is itself a redelivery.
        const voidBtn = document.createElement('button');
        voidBtn.type = 'button';
        voidBtn.className = 'btn btn-sm btn-outline-danger';
        voidBtn.title = 'Void delivery';
        voidBtn.setAttribute('aria-label', 'Void delivery');
        voidBtn.innerHTML = '<i class="bi bi-slash-circle" aria-hidden="true"></i>';

        if (rowData.voided_at) {
            voidBtn.disabled = true;
            voidBtn.className = 'btn btn-sm btn-outline-secondary';
            voidBtn.title = 'Already voided';
        } else if (isRedelivery) {
            voidBtn.disabled = true;
            voidBtn.className = 'btn btn-sm btn-outline-secondary';
            voidBtn.title = 'Void redelivery (will also reset original delivery to \'Needs rework\')';
        } else {
            voidBtn.dataset.deliveryId = deliveryId;
            voidBtn.dataset.deliveryCode = code;
            voidBtn.dataset.isRedelivery = 'false';
            voidBtn.dataset.hasRedelivery = hasRejection ? 'true' : 'false';
            voidBtn.setAttribute('data-bs-toggle', 'modal');
            voidBtn.setAttribute('data-bs-target', '#modal-void-delivery');
            setupVoidButton(voidBtn);
        }

        container.appendChild(voidBtn);

        return container;
    }

    // Setup void button click handler
    function setupVoidButton(button) {
        button.addEventListener('click', function() {
            const deliveryId = button.dataset.deliveryId;
            const deliveryCode = button.dataset.deliveryCode;
            const isRedelivery = button.dataset.isRedelivery === 'true';
            const hasRedelivery = button.dataset.hasRedelivery === 'true';

            const modal = document.getElementById('modal-void-delivery');
            const modalMessage = document.getElementById('modal-void-delivery-message');
            const form = document.getElementById('delivery-form-void');
            const reasonInput = document.getElementById('void_reason');

            // Set form action
            form.action = `/deliveries/${deliveryId}/void`;

            // Build message
            let message = `Are you sure you want to void <strong>${deliveryCode}</strong>?`;
            if (isRedelivery) {
                message += ' This is a redelivery. Voiding it will reset the original delivery to \'Needs rework\' so it can be redelivered again.';
            } else if (hasRedelivery) {
                message += ' This delivery has subsequent redeliveries. Voiding will also void all succeeding redeliveries and their rejections.';
            } else {
                message += ' This will also void all associated rejections.';
            }
            message += ' This action cannot be undone.';

            modalMessage.innerHTML = message;
        });
    }

    // Initialize Tabulator
    var table = new Tabulator('#table-deliveries', {
        data: deliveries,
        maxHeight: '70vh',
        layout: 'fitData',        // fit columns to data width; horizontal scroll when needed
        responsiveLayout: false,  // never collapse columns - show all with horizontal scroll
        pagination: 'local',
        paginationSize: 10,
        paginationCounter: 'rows',
        movableColumns: true,
        initialSort: [
            { column: 'updated_at', dir: 'desc' },
        ],
        columnDefaults: {
            tooltip: true,
        },
        columns: [
            { title: 'Code', field: 'code', headerSort: true, formatter: codeFormatter, editor: 'label' },
            { title: 'Type', field: 'type', headerSort: true, editor: 'label' },
            { title: 'Delivery Date', field: 'delivery_date', headerSort: true, editor: 'label' },
            { title: 'Status', field: 'status', headerSort: true, formatter: statusFormatter, editor: 'label' },
            { title: 'Quantity', field: 'total_quantity', formatter: totalQuantityFormatter, sorter: 'number', editor: 'label' },
            { title: 'Rejected', field: 'rejected_quantity', formatter: rejectedQuantityFormatter, sorter: 'number', editor: 'label' },
            { title: 'Passed', field: 'passed_quantity', formatter: passedQuantityFormatter, sorter: 'number', editor: 'label' },
            { title: 'Notes', field: 'notes', headerSort: true, editor: 'label' },
            { title: 'Created By', field: 'created_by_worker_name', headerSort: true, editor: 'label' },
            { title: 'Created At', field: 'created_at', headerSort: true, editor: 'label' },
            { title: 'Updated At', field: 'updated_at', headerSort: true, editor: 'label' },
            { title: 'Redelivery Code', field: 'redelivery_code', headerSort: true, formatter: redeliveryCodeFormatter, editor: 'label' },
            { title: 'Voided By', field: 'voided_by_worker_name', headerSort: true, editor: 'label' },
            { title: 'Voided At', field: 'voided_at', headerSort: true, editor: 'label' },
            { title: 'Void Reason', field: 'void_reason', headerSort: true, editor: 'label' },
            { title: 'Actions', field: 'actions', headerSort: false, formatter: actionsFormatter, headerFilter: false, width: 120, 
                hozAlign: "right"
            },
        ]
    });

    // Clear void modal form when closed
    var voidModal = document.getElementById('modal-void-delivery');
    var voidForm = document.getElementById('delivery-form-void');

    if (voidModal) {
        voidModal.addEventListener('hidden.bs.modal', function() {
            if (voidForm) {
                voidForm.action = '#';
            }
            const reasonInput = document.getElementById('void_reason');
            if (reasonInput) {
                reasonInput.value = '';
            }
        });
    }

    // Handle search from the existing search form
    const searchInput = document.getElementById('delivery-search');
    const searchField = document.getElementById('delivery-search-field');

    if (searchInput && table) {
        let searchTimeout = null;

        function applyFilter() {
            const query = (searchInput.value || '').trim();
            const field = searchField.value;

            if (query === '') {
                table.setFilter('');
            } else {
                if (field === 'all_fields') {
                    // Filter all searchable fields
                    table.setFilter(function(rowData) {
                        const searchableFields = [
                            rowData.code, rowData.type, rowData.delivery_date,
                            rowData.status, rowData.created_by_worker_name,
                            rowData.created_at, rowData.updated_at,
                            rowData.redelivery_code, rowData.voided_by_worker_name,
                            rowData.voided_at, rowData.void_reason, rowData.notes
                        ];
                        return searchableFields.some(val => {
                            if (val == null) return false;
                            return val.toString().toLowerCase().includes(query.toLowerCase());
                        });
                    });
                } else {
                    // Filter specific field
                    table.setFilter(field, 'like', query);
                }
            }
        }

        searchInput.addEventListener('input', function() {
            clearTimeout(searchTimeout);
            searchTimeout = setTimeout(applyFilter, 300);
        });
    }
});