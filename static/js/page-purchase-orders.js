// ============================================================================
// TABULATOR TABLE FOR PURCHASE ORDERS
// Client-side pagination, sorting, filtering - matches production-batch-qc pattern
// ============================================================================

// Delete modal handler (existing)
const poModalDel = document.getElementById("modal-delete-purchase-order");

poModalDel.addEventListener("show.bs.modal", (event) => {
    const deleteButton = event.relatedTarget;
    if (!deleteButton) return;

    const deleteForm = document.getElementById("purchase-order-form-del");
    const deleteMessage = document.getElementById("modal-delete-purchase-order-message");

    const purchaseOrderId = deleteButton.dataset.purchaseOrderId;
    const poNumber = deleteButton.dataset.purchaseOrderNumber;

    deleteForm.action = deleteButton.dataset.deleteUrl;
    deleteMessage.textContent = `Are you sure you want to delete ${poNumber}?`;
});

// ============================================================================
// FORMATTERS - Return DOM elements (not HTML strings) like production-batch-qc
// ============================================================================

function progressBarFormatter(cell, formatterParams, onRendered) {
    const data = cell.getData();
    const pct = data[formatterParams.pctField] ?? 0;
    const qty = data[formatterParams.qtyField] ?? 0;
    const barClass = formatterParams.barClass || "bg-success";
    const ariaLabel = formatterParams.ariaLabel || "Progress";

    const wrapper = document.createElement("div");
    wrapper.className = "d-flex align-items-center gap-2";
    wrapper.style.width = "100%";

    const progressDiv = document.createElement("div");
    progressDiv.className = "progress progress-lg flex-grow-1";
    progressDiv.setAttribute("role", "progressbar");
    progressDiv.setAttribute("aria-label", `Purchase order ${ariaLabel.toLowerCase()} progress`);
    progressDiv.setAttribute("aria-valuenow", pct);
    progressDiv.setAttribute("aria-valuemin", "0");
    progressDiv.setAttribute("aria-valuemax", "100");
    progressDiv.style.cssText = "position: relative; height: 1.25rem; border-radius: 0.375rem; min-width: 80px;";

    const bar = document.createElement("div");
    bar.className = `progress-bar ${barClass} progress-bar-animated`;
    bar.dataset.progress = pct;
    bar.style.cssText = "border-radius: 0.375rem; width: 0%;"; // Tabulator rowFormatter will set width

    const textDiv = document.createElement("div");
    textDiv.className = "po-progress-bar-text";
    textDiv.style.cssText = "position: absolute; inset: 0; z-index: 1; display: flex; align-items: center; justify-content: center; pointer-events: none;";
    const span = document.createElement("span");
    span.style.fontSize = "12px";
    span.textContent = `${pct}%`;
    textDiv.appendChild(span);

    progressDiv.appendChild(bar);
    progressDiv.appendChild(textDiv);

    const qtySpan = document.createElement("span");
    qtySpan.className = "text-nowrap";
    qtySpan.textContent = qty.toLocaleString();

    wrapper.appendChild(progressDiv);
    wrapper.appendChild(qtySpan);

    // Set bar width after render
    onRendered(() => {
        const raw = Number(bar.dataset.progress);
        const pctVal = Number.isFinite(raw) ? Math.min(100, Math.max(0, raw)) : 0;
        bar.style.width = `${pctVal}%`;
    });

    return wrapper;
}

function actionsFormatter(cell, formatterParams, onRendered) {
    const data = cell.getData();
    const container = document.createElement("div");
    container.className = "d-flex justify-content-end gap-1";

    // Mark as Complete: only when inspected_pct === 100 AND delivered_pct === 100
    if (data.inspected_pct === 100 && data.delivered_pct === 100) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-sm btn-outline-success btn-complete-po";
        btn.setAttribute("aria-label", `Complete purchase order ${data.po_number || data.id}`);
        btn.title = "Mark as complete";
        btn.dataset.bsToggle = "modal";
        btn.dataset.bsTarget = "#modal-complete-purchase-order";
        btn.dataset.purchaseOrderId = data.id;
        btn.dataset.purchaseOrderNumber = data.po_number || "";
        btn.dataset.completeUrl = "";
        btn.innerHTML = '<i class="bi bi-check-lg" aria-hidden="true"></i>';
        container.appendChild(btn);
    }

    // Manage Deliveries (truck icon): show when inspected_pct > 0
    if (data.inspected_pct > 0) {
        const deliveryUrl = (window.PO_URLS?.delivery || "/purchase_order/0/deliveries").replace("/0", "/" + data.id);
        const link = document.createElement("a");
        link.href = deliveryUrl;
        link.className = "btn btn-sm btn-outline-primary";
        link.setAttribute("aria-label", `Manage deliveries for ${data.po_number || data.id}`);
        link.title = "Manage Deliveries";
        link.innerHTML = '<i class="bi bi-truck" aria-hidden="true"></i>';
        container.appendChild(link);
    }

    // Delete: enabled for Drafted status, disabled otherwise
    const deleteUrl = (window.PO_URLS?.delete || "/purchase_orders/0/delete").replace("/0", "/" + data.id);
    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "btn btn-sm btn-outline-danger btn-delete-po";
    delBtn.setAttribute("aria-label", `Delete purchase order ${data.po_number || data.id}`);
    delBtn.title = "Delete purchase order";
    delBtn.dataset.bsToggle = "modal";
    delBtn.dataset.bsTarget = "#modal-delete-purchase-order";
    delBtn.dataset.deleteUrl = deleteUrl;
    delBtn.dataset.purchaseOrderId = data.id;
    delBtn.dataset.purchaseOrderNumber = data.po_number || "";
    delBtn.innerHTML = '<i class="bi bi-trash" aria-hidden="true"></i>';

    if (data.status !== "Drafted") {
        delBtn.disabled = true;
    }

    container.appendChild(delBtn);

    return container;
}

function statusFormatter(cell, formatterParams, onRendered) {
    const status = cell.getValue();
    const badgeClass = getStatusBadgeClass(status);
    const badge = document.createElement("span");
    badge.className = `badge ${badgeClass}`;
    badge.textContent = status;
    return badge;
}

function getStatusBadgeClass(status) {
    const normalized = (status || "").toLowerCase();
    switch (normalized) {
        case "drafted": return "gray";
        case "received": return "yellow";
        case "planned": return "info";
        case "in-production": return "green";
        case "partially completed": return "sky";
        case "completed": return "green";
        case "canceled": return "red";
        default: return "gray";
    }
}

function dueInDaysFormatter(cell, formatterParams, onRendered) {
    const val = cell.getValue();
    const badge = document.createElement("span");

    if (val === null || val === undefined || val === "") {
        badge.textContent = "—";
        return badge;
    }

    // Highlight when due within 7 days or overdue
    if (val >= -7) {
        badge.className = "badge red";
        badge.title = "Due within a week or overdue";
    }

    if (val > 0) {
        badge.textContent = `+${val}`; // overdue
        badge.title = `${val} day(s) overdue`;
    } else if (val === 0) {
        badge.textContent = "0";
        badge.title = "Due today";
    } else {
        badge.textContent = String(val); // days remaining
        badge.title = `${Math.abs(val)} day(s) until due`;
    }

    return badge;
}

function linkFormatter(urlTemplate) {
    return function(cell, formatterParams, onRendered) {
        const data = cell.getData();
        const url = urlTemplate.replace("/0", "/" + data.id);
        const link = document.createElement("a");
        link.href = url;
        link.className = "text-primary fw-medium";
        link.setAttribute("aria-label", `Edit details for ${data.po_number || data.id}`);
        link.title = "Edit/View details";
        link.textContent = data.po_number || data.id;
        return link;
    };
}

function dateFormatter(cell) {
    const val = cell.getValue();
    if (!val) return document.createTextNode("");
    // Backend now sends "YYYY-MM-DD HH:MM AM/PM" format (same as production-batch-qc)
    // Just return it directly since it's already formatted
    return document.createTextNode(val);
}

function numberFormatter(cell) {
    const val = cell.getValue();
    if (val === null || val === undefined || val === "") return document.createTextNode("");
    return document.createTextNode(Number(val).toLocaleString());
}

//--start::comparison operator filter-- //
const operators = {
  "=": (a, b) => a == b,
  ">": (a, b) => a > b,
  "<": (a, b) => a < b
};

function createComparisonHeaderFilter(cell, onRendered, success, cancel, editorParams) {
  const container = document.createElement("div");
  container.style.display = "flex";
  // container.style.gridTemplate = "1fr 1fr";
  // container.style.gap = "4px";
  // container.style.alignItems = "center";

  const opSelect = document.createElement("select");
  opSelect.className = "form-select fs-7";
  opSelect.style.width = "100%";

  ["=", ">", "<"].forEach((op) => {
    const opt = document.createElement("option");
    opt.value = op;
    opt.textContent = op;
    opSelect.appendChild(opt);
  });

  const valInput = document.createElement("input");
  valInput.type = "number";
  valInput.placeholder = editorParams.placeholder || "";
  valInput.className = "form-control fs-7";
  valInput.style.width = "100%";
  valInput.style.minWidth = "60px";
  valInput.style.height = "100%";

  function notify() {
    const rawVal = valInput.value;
    if (rawVal === "" || rawVal === null) {
      success(null); // clears filter when input is empty
    } else {
      success({ op: opSelect.value, val: Number(rawVal) });
    }
  }

  opSelect.addEventListener("change", notify);
  valInput.addEventListener("input", notify);

  onRendered(() => {
    valInput.focus();
  });

  container.appendChild(opSelect);
  container.appendChild(valInput);
  return container;
}

function comparisonFilterFunc(headerValue, rowValue) {
  if (!headerValue || headerValue.val === undefined || Number.isNaN(headerValue.val)) {
    return true;
  }
  const numRow = Number(rowValue);
  if (Number.isNaN(numRow)) return false;

  const fn = operators[headerValue.op];
  return fn ? fn(numRow, headerValue.val) : true;
}
//--end::Comparison operator filter-- //

// ============================================================================
// INITIALIZATION
// ============================================================================

document.addEventListener("DOMContentLoaded", function () {
    const container = document.getElementById("purchase-orders-table");
    if (!container) {
        console.error("Tabulator container #purchase-orders-table not found!");
        return;
    }

    // Read embedded data from data attribute
    let tabledata = [];
    try {
        tabledata = JSON.parse(container.dataset.purchaseOrders || "[]");
    } catch (e) {
        console.error("Failed to parse purchase orders data:", e);
    }

    // URL templates from data attributes
    window.PO_URLS = {
        form: container.dataset.formUrl || "/purchase_orders/0/form",
        delivery: container.dataset.deliveryUrl || "/purchase_order/0/deliveries",
        delete: container.dataset.deleteUrl || "/purchase_orders/0/delete",
    };

    console.log("Tabulator init, rows:", tabledata.length);

    // Initialize Tabulator - client-side pagination like production-batch-qc
    window.purchaseOrdersTable = new Tabulator("#purchase-orders-table", {
        data: tabledata,
        layout: "fitDataFill",
        responsiveLayout: "collapse",
        responsiveLayout:false,
        placeholder: "",
        pagination: "local",
        paginationSize: 10,
        paginationSizeSelector: [10, 25, 50],
        movableColumns: true,
        initialSort: [{ column: "updated_at", dir: "desc" }],
        columnDefaults: {
            tooltip: true,
        },
        columns: [
            {
                title: "PO Number",
                field: "po_number",
                formatter: linkFormatter(window.PO_URLS.form),
                headerFilter: "input",
                width: 180,
            },
            {
                title: "Customer Name",
                field: "customer_name",
                headerFilter: "input",
                width: 180,
            },
            {
                title: "Order Date",
                field: "order_date",
                formatter: dateFormatter,
                headerFilter: "input",
                sorter: "date",
                sorterParams: { format: "YYYY-MM-DD", alignEmptyValues: "bottom" },
                width: 120,
            },
            {
                title: "Due Date",
                field: "due_date",
                formatter: dateFormatter,
                headerFilter: "input",
                sorter: "date",
                sorterParams: { format: "YYYY-MM-DD", alignEmptyValues: "bottom" },
                width: 120,
            },
            {
                title: "Due in Days",
                field: "due_in_days",
                formatter: dueInDaysFormatter,
                sorter: "number",
                headerFilter: true,
                width: 120,
                hozAlign: "center",
            },
            {
                title: "Status",
                field: "status",
                formatter: statusFormatter,
                headerFilter: "list",
                headerFilterParams: {
                    values: {
                        "": "All",
                        "Drafted": "Drafted",
                        "Received": "Received",
                        "Planned": "Planned",
                        "In-production": "In-production",
                        "Completed": "Completed",
                        "Canceled": "Canceled",
                    },
                    clearable: true,
                },
                width: 140,
            },
            {
                title: "Quantity",
                field: "total_quantity",
                // formatter: numberFormatter,
                sorter: "number",
                headerFilter: createComparisonHeaderFilter,
                headerFilterFunc: comparisonFilterFunc,
                headerFilterParams: { placeholder: "" },
                headerFilterLiveFilter: false, // prevents Tabulator from re-rendering custom DOM on keystrokes
                hozAlign: "left",
                width: 110,
            },
            {
                title: "Effective Qty",
                field: "effective_quantity",
                sorter: "number",
                headerFilter: createComparisonHeaderFilter,
                headerFilterFunc: comparisonFilterFunc,
                headerFilterParams: { placeholder: "" },
                headerFilterLiveFilter: false, // prevents Tabulator from re-rendering custom DOM on keystrokes
                hozAlign: "left",
                width: 130,
            },
            {
                title: "Inspected",
                field: "inspected_pct",
                formatter: progressBarFormatter,
                formatterParams: { barClass: "bg-success", ariaLabel: "Inspected", pctField: "inspected_pct", qtyField: "inspected" },
                headerSort: true,
                sorter: "number",
                width: 160,
            },
            {
                title: "Delivered",
                field: "delivered_pct",
                formatter: progressBarFormatter,
                formatterParams: { barClass: "bg-primary", ariaLabel: "Delivered", pctField: "delivered_pct", qtyField: "delivered" },
                headerSort: true,
                sorter: "number",
                width: 160,
            },
            {
                title: "Created By",
                field: "created_by_worker_name",
                headerFilter: "input",
                width: 150,
            },
            {
                title: "Created At",
                field: "created_at",
                formatter: dateFormatter,
                sorter: "date",
                sorterParams: { format: "YYYY-MM-DDTHH:mm:ss", alignEmptyValues: "bottom" },
                width: 160,
            },
            {
                title: "Updated At",
                field: "updated_at",
                formatter: dateFormatter,
                sorter: "date",
                sorterParams: { format: "YYYY-MM-DDTHH:mm:ss", alignEmptyValues: "bottom" },
                width: 160,
            },
            {
                title: "Actions",
                field: "actions",
                formatter: actionsFormatter,
                headerSort: false,
                headerFilter: false,
                width: 120,
                hozAlign: "right",
            },
        ],
    });

    // Bind search form
    const searchForm = document.querySelector("#purchase-order-search-field, #purchase-order-search")?.closest("form");
    if (searchForm) {
        searchForm.addEventListener("submit", function (e) {
            e.preventDefault();
            applyFilters();
        });
    }

    const searchInput = document.getElementById("purchase-order-search");
    if (searchInput) {
        searchInput.addEventListener("keydown", function (e) {
            if (e.key === "Enter") {
                e.preventDefault();
                applyFilters();
            }
        });
    }

    const searchField = document.getElementById("purchase-order-search-field");
    if (searchField) {
        searchField.addEventListener("change", applyFilters);
    }

    function applyFilters() {
        const searchQuery = document.getElementById("purchase-order-search")?.value?.trim() || "";
        const searchField = document.getElementById("purchase-order-search-field")?.value || "all_fields";

        if (window.purchaseOrdersTable) {
            window.purchaseOrdersTable.clearFilter();

            if (searchQuery) {
                if (searchField === "all_fields") {
                    // Filter across all visible columns
                    const filterableFields = ["po_number", "customer_name", "status", "created_by_worker_name", "notes"];
                    const filters = filterableFields.map(field => ({
                        field: field,
                        type: "like",
                        value: searchQuery
                    }));
                    window.purchaseOrdersTable.setFilter(filters);
                } else {
                    window.purchaseOrdersTable.setFilter(searchField, "like", searchQuery);
                }
            }
        }
    }
});

// ============================================================================
// EVENT DELEGATION FOR ACTION BUTTONS
// ============================================================================

document.addEventListener("click", function (e) {
    // Complete PO button
    const completeBtn = e.target.closest(".btn-complete-po");
    if (completeBtn) {
        const poId = completeBtn.dataset.purchaseOrderId;
        const poNumber = completeBtn.dataset.purchaseOrderNumber;
        // TODO: Implement complete PO modal if it exists
        console.log("Complete PO:", poId, poNumber);
        return;
    }

    // Delete PO button (handled by existing modal listener via data-bs-target)
    const deleteBtn = e.target.closest(".btn-delete-po");
    if (deleteBtn) {
        // The existing modal listener handles this via data attributes
        return;
    }
});