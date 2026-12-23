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
// COMPLETE PO MODAL
// Populates id="complete-po-summary-table" and id="complete-purchase-order-message"
// from the clicked row plus a server fetch for pending rejections.
// ============================================================================

// PO id captured when the complete button is clicked, so the form action and
// the submit handler never depend on Bootstrap's relatedTarget plumbing.
let pendingCompletePoId = null;

function setCompleteFormAction(purchaseOrderId, completeUrl) {
    const completeForm = document.getElementById("form-complete-purchase-order");
    if (!completeForm) return;
    completeForm.dataset.purchaseOrderId = purchaseOrderId;
    const url = completeUrl
        || (window.PO_URLS?.complete || "/purchase_order/0/complete").replace("/0", "/" + purchaseOrderId);
    completeForm.setAttribute("action", url);
}

// Direct click capture on the button: runs before the modal opens and does
// not rely on Bootstrap data attributes to hand us the source button.
document.addEventListener("click", (event) => {
    const completeButton = event.target.closest(".btn-complete-po");
    if (!completeButton) return;

    pendingCompletePoId = completeButton.dataset.purchaseOrderId || null;
    if (pendingCompletePoId) {
        setCompleteFormAction(pendingCompletePoId, completeButton.dataset.completeUrl);
    }
});

const poModalComplete = document.getElementById("modal-complete-purchase-order");

poModalComplete.addEventListener("show.bs.modal", async (event) => {
    // Prefer the directly clicked button; fall back to relatedTarget.
    const completeButton = (event.relatedTarget && event.relatedTarget.closest)
        ? event.relatedTarget.closest(".btn-complete-po")
        : null;
    const purchaseOrderId = (completeButton && completeButton.dataset.purchaseOrderId) || pendingCompletePoId;
    if (!purchaseOrderId) return;

    const poNumber = completeButton
        ? completeButton.dataset.purchaseOrderNumber
        : "";

    const completeForm = document.getElementById("form-complete-purchase-order");
    const message = document.getElementById("complete-purchase-order-message");

    // Row-supplied display values (Tabulator field names).
    const rowData = (completeButton && completeButton._poRowData) || {};

    const poNumberCell = document.getElementById("complete-po-number");
    const customerNameCell = document.getElementById("complete-po-customer-name");
    const orderedQuantityCell = document.getElementById("complete-po-ordered-quantity");
    const deliveredQuantityCell = document.getElementById("complete-po-delivered-quantity");
    const pendingRejectionsCell = document.getElementById("complete-po-pending-rejections-quantity");

    // Always (re)point the form at the completion endpoint for this PO.
    setCompleteFormAction(purchaseOrderId);

    // Immediate fill from row data.
    poNumberCell.textContent = poNumber;
    customerNameCell.textContent = rowData.customer_name || "";
    orderedQuantityCell.textContent = Number(rowData.total_quantity ?? 0).toLocaleString();
    deliveredQuantityCell.textContent = Number(rowData.delivered ?? 0).toLocaleString();
    pendingRejectionsCell.textContent = "…";

    // Pending rejections are not part of the row data: fetch the summary
    // from the server. The display values above are re-confirmed from the
    // same response so the modal shows figures the server endorses.
    try {
        const summaryUrl = (window.PO_URLS?.completeSummary || "/purchase_order/0/complete/summary")
            .replace("/0", "/" + purchaseOrderId);
        const response = await fetch(summaryUrl, {
            headers: { "Accept": "application/json" },
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const summary = await response.json();

        poNumberCell.textContent = summary.po_number || poNumber;
        customerNameCell.textContent = summary.customer_name || rowData.customer_name || "";
        orderedQuantityCell.textContent = Number(summary.ordered_quantity ?? 0).toLocaleString();
        deliveredQuantityCell.textContent = Number(summary.delivered_quantity ?? 0).toLocaleString();
        pendingRejectionsCell.textContent = Number(summary.pending_rejections_quantity ?? 0).toLocaleString();

        // Warning when deliveries with pending rejections exist.
        const hasPendingRejections = Number(summary.pending_rejections_quantity ?? 0) > 0;
        if (hasPendingRejections) {
            message.className = "alert alert-warning";
            message.innerHTML = "WARNING:<br><br>Deliveries with pending rejections exist.<br><br>Proceed anyway?";
        } else {
            message.className = "alert alert-info";
            message.innerHTML = "No pending rejections. Proceed?";
        }
    } catch (error) {
        console.error("Failed to load completion summary:", error);
        pendingRejectionsCell.textContent = "—";
        message.className = "alert alert-danger";
        message.textContent = "Could not load the completion summary. Please close this dialog and try again.";
    }
});

// Submit handler: POST the completion form and reload on success.
document.getElementById("form-complete-purchase-order").addEventListener("submit", async (event) => {
    event.preventDefault();

    const completeForm = event.currentTarget;
    const purchaseOrderId = completeForm.dataset.purchaseOrderId || pendingCompletePoId;
    if (!purchaseOrderId) return;

    // Safety net: if the action was never set (modal opened without the
    // click/show handlers firing), build it from the URL template now.
    if (!completeForm.getAttribute("action") || completeForm.getAttribute("action") === "#") {
        setCompleteFormAction(purchaseOrderId);
    }

    const submitButton = completeForm.querySelector('button[type="submit"]');
    if (submitButton) submitButton.disabled = true;

    try {
        const formData = new FormData(completeForm);
        const response = await fetch(completeForm.getAttribute("action"), {
            method: "POST",
            body: formData,
            headers: { "Accept": "application/json" },
        });

        // The server answers JSON when asked (Accept: application/json);
        // a redirect here means it treated the call as a plain form post.
        if (response.redirected) {
            window.location.href = response.url;
            return;
        }

        const result = await response.json().catch(() => null);

        if (response.ok && result && result.success) {
            window.location.reload();
            return;
        }

        // Failure: show the server's error in the modal message area and
        // log any detail so the console/network tab explains what broke.
        console.error("Completion failed:", response.status, result);
        if (submitButton) submitButton.disabled = false;
        const message = document.getElementById("complete-purchase-order-message");
        if (message) {
            message.className = "alert alert-danger";
            message.textContent = (result && result.error)
                ? result.error
                : `Completion failed (HTTP ${response.status}). See server log for details.`;
        }
    } catch (error) {
        console.error("Failed to complete purchase order:", error);
        if (submitButton) submitButton.disabled = false;
    }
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
        btn.dataset.completeUrl = (window.PO_URLS?.complete || "/purchase_order/0/complete").replace("/0", "/" + data.id);
        // Stash the row data so the complete modal can populate its summary
        // table (po_number, customer_name, ordered_quantity, delivered).
        btn._poRowData = data;
        btn.innerHTML = '<i class="bi bi-check-lg" aria-hidden="true"></i>';

        if (data.status !== "Completed") {
            container.appendChild(btn);
        }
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
        case "completed": return "blue";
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

// Custom datetime sorter: Tabulator's built-in "date" sorter needs moment.js or
// luxon to parse, which are not loaded, so it only works by accident on the
// first sort. This parses the backend formats directly with no dependency:
// "YYYY-MM-DD" (dates) and "YYYY-MM-DD HH:MM AM/PM" (datetimes).
function datetimeSorter(a, b, aRow, bRow, column, dir, sorterParams) {
    const alignEmpty = (sorterParams && sorterParams.alignEmptyValues) || "bottom";
    const field = column.getField();

    const parse = (value) => {
        if (value === null || value === undefined || value === "") return null;
        const str = String(value).trim();

        // Date only: YYYY-MM-DD
        let m = str.match(/^(\d{4})-(\d{2})-(\d{2})$/);
        if (m) {
            return Date.UTC(+m[1], +m[2] - 1, +m[3]);
        }

        // Datetime: YYYY-MM-DD HH:MM AM/PM (12-hour) or HH:MM (24-hour)
        m = str.match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{1,2}):(\d{2})(?::(\d{2}))?\s*(AM|PM)?$/i);
        if (m) {
            let hours = +m[4];
            const meridiem = (m[7] || "").toUpperCase();
            if (meridiem === "PM" && hours < 12) hours += 12;
            if (meridiem === "AM" && hours === 12) hours = 0;
            return Date.UTC(+m[1], +m[2] - 1, +m[3], hours, +m[5], +(m[6] || 0));
        }

        return null; // unparseable -> treated as empty
    };

    const aTime = parse(a);
    const bTime = parse(b);

    if (aTime === null && bTime === null) return 0;
    if (aTime === null) return alignEmpty === "top" ? 1 : -1;
    if (bTime === null) return alignEmpty === "top" ? -1 : 1;

    return aTime - bTime;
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
        complete: container.dataset.completeUrl || "/purchase_order/0/complete",
        completeSummary: container.dataset.completeSummaryUrl || "/purchase_order/0/complete/summary",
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
                sorter: datetimeSorter,
                sorterParams: { alignEmptyValues: "bottom" },
                width: 120,
            },
            {
                title: "Due Date",
                field: "due_date",
                formatter: dateFormatter,
                headerFilter: "input",
                sorter: datetimeSorter,
                sorterParams: { alignEmptyValues: "bottom" },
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
                title: "Completed By",
                field: "completed_by_worker_name",
                headerFilter: "input",
                width: 150,
            },
            {
                title: "Completed At",
                field: "completed_at",
                formatter: dateFormatter,
                sorter: datetimeSorter,
                sorterParams: { alignEmptyValues: "bottom" },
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
                sorter: datetimeSorter,
                sorterParams: { alignEmptyValues: "bottom" },
                width: 160,
            },
            {
                title: "Updated At",
                field: "updated_at",
                formatter: dateFormatter,
                sorter: datetimeSorter,
                sorterParams: { alignEmptyValues: "bottom" },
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
    // Complete PO button: opens via data-bs-toggle="modal" (Bootstrap);
    // the show.bs.modal listener above populates the summary and message.
    const completeBtn = e.target.closest(".btn-complete-po");
    if (completeBtn) {
        return;
    }

    // Delete PO button (handled by existing modal listener via data-bs-target)
    const deleteBtn = e.target.closest(".btn-delete-po");
    if (deleteBtn) {
        // The existing modal listener handles this via data attributes
        return;
    }
});