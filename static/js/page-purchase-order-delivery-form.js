const tabledata = JSON.parse(document.getElementById("delivery-item-table").dataset.deliveryItems);
var userRole = document.getElementById("delivery-item-table").dataset.userRole || "";
const isDelivered = tabledata.some(row => "delivery_item_id" in row);
// Redelivery mode: items are pre-filled from the source delivery's rejected
// quantities and are not editable — no checkboxes, no editing.
const isRedelivery = document.getElementById("delivery-item-table").dataset.redelivery === "true";

//Build Tabulator
var table = new Tabulator("#delivery-item-table", {
    data:tabledata,           //load row data from array
    maxHeight: "70vh",      // optional: caps height relative to viewport on resize
    layout:"fitColumns",      //fit columns to data width; horizontal scrollbar appears when total width exceeds the table
    responsiveLayout:false,  //never collapse columns - show all with horizontal scroll
    addRowPos:"top",          //when adding a new row, add it to the top of the table
    history:false,             //allow undo and redo actions on the table
    pagination:"local",       //paginate the data
    paginationSize:10,         //allow 7 rows per page of data
    paginationCounter:"rows", //display count of paginated rows in footer
    movableColumns:false,      //allow column order to be changed
    initialSort:[             //set the initial sort order of the data
        {column:"item_code", dir:"asc"},
    ],
    columnDefaults:{
        tooltip:true,         //show tool tips on cells
    },
    columns: [
        {
            title: "",
            field: "selected_for_delivery",
            width: 45,
            hozAlign: "center",
            headerSort: false,
            titleFormatter: function (cell) {
                if (isDelivered || isRedelivery) {
                    return "";
                }

                const table = cell.getTable();
                const headerCb = document.createElement("input");
                headerCb.type = "checkbox";
                headerCb.title = "Select all available items";
                headerCb.style.cursor = "pointer";

                function syncHeaderState() {
                    const eligibleRows = table.getRows().filter((row) => {
                    const avail = Number(row.getData().quantity_available) || 0;
                    return avail > 0;
                    });

                    if (eligibleRows.length === 0) {
                    headerCb.checked = false;
                    headerCb.indeterminate = false;
                    headerCb.disabled = true;
                    return;
                    }

                    headerCb.disabled = false;
                    const checkedCount = eligibleRows.filter((row) =>
                    Boolean(row.getData().selected_for_delivery)
                    ).length;

                    headerCb.checked = checkedCount === eligibleRows.length;
                    headerCb.indeterminate = checkedCount > 0 && checkedCount < eligibleRows.length;
                }

                headerCb.addEventListener("change", () => {
                    const shouldCheck = headerCb.checked;
                    headerCb.indeterminate = false;

                    table.getRows().forEach((row) => {
                    const data = row.getData();
                    const avail = Number(data.quantity_available) || 0;
                    if (avail > 0) {
                        row.update({
                        selected_for_delivery: shouldCheck,
                        ...(shouldCheck ? {} : { deliver_quantity: 0 })
                        });
                        row.reformat();
                    }
                    });
                });

                // Keep header checkbox in sync when rows load, filter, or update
                table.on("dataLoaded", syncHeaderState);
                table.on("dataFiltered", syncHeaderState);
                table.on("cellEdited", (editedCell) => {
                    if (editedCell.getField() === "selected_for_delivery" || editedCell.getField() === "quantity_available") {
                    syncHeaderState();
                    }
                });

                // Run initial sync once rendered
                setTimeout(syncHeaderState, 0);

                return headerCb;
            },

            formatter: function (cell) {
                if (isDelivered || isRedelivery) {
                    const checkbox = document.createElement("input");
                    checkbox.type = "checkbox";
                    checkbox.checked = true;
                    checkbox.disabled = true;
                    return checkbox;
                }

                const rowData = cell.getRow().getData();
                const available = Number(rowData.quantity_available) || 0;
                const isDisabled = available <= 0;
                const isChecked = !isDisabled && Boolean(cell.getValue());

                const checkbox = document.createElement("input");
                checkbox.type = "checkbox";
                checkbox.checked = isChecked;
                checkbox.disabled = isDisabled;
                checkbox.style.cursor = isDisabled ? "not-allowed" : "pointer";
                checkbox.style.opacity = isDisabled ? "0.4" : "1";

                checkbox.addEventListener("change", () => {
                    if (isDisabled) return;
                    const checked = checkbox.checked;
                    cell.getRow().update({
                    selected_for_delivery: checked,
                    ...(checked ? {} : { deliver_quantity: 0 })
                    });
                    cell.getRow().reformat();
                });

                return checkbox;
            }
        },
        { title: "Brand", field: "brand", editor: "label" },
        { title: "Item Code", field: "item_code", editor: "label" },
        { title: "Style Name", field: "style_name", editor: "label" },
        { title: "Color", field: "color", editor: "label" },
        { title: "Size", field: "size", editor: "label" },
        { title: "Quantity", field: "ordered_quantity", editor: "label" },
        { title: "Available", field: "quantity_available", editor: "label" },
        {
            title: isDelivered ? "Delivered" : (isRedelivery ? "Rejected" : "Deliver"),
            field: "deliver_quantity",
            sorter: "number",

            editable: function (cell) {
                if (isDelivered || isRedelivery) return false;

                const rowData = cell.getRow().getData();
                const available = Number(rowData.quantity_available) || 0;
                const isChecked = Boolean(rowData.selected_for_delivery);

                return available > 0 && isChecked;
            },

            editor: "number",

            editorParams: function (cell) {
                return {
                    min: 1,
                    step: 1,
                    max: Math.max(
                        1,
                        Number(cell.getRow().getData().quantity_available) || 1
                    )
                };
            },

            validator: [
                "required",
                "integer",
                "min:1",
                function (cell, value) {
                    const available = Number(
                        cell.getRow().getData().quantity_available
                    ) || 0;

                    const num = Number(value);
                    return Number.isInteger(num) && num >= 1 && num <= available;
                }
            ],

            formatter: function (cell) {
                const rowData = cell.getRow().getData();
                const el = cell.getElement();

                if (isDelivered || isRedelivery) {
                    el.style.opacity = "";
                    el.style.backgroundColor = "";
                    return cell.getValue() ?? "";
                }

                const available = Number(rowData.quantity_available) || 0;
                const isChecked = Boolean(rowData.selected_for_delivery);
                const isEnabled = available > 0 && isChecked;

                el.style.opacity = isEnabled ? "" : "0.55";
                el.style.backgroundColor = isEnabled
                    ? ""
                    : "rgba(255, 255, 255, 0.04)";

                return cell.getValue() ?? "";
            }
        }
    ]
});

// Enforcing Bounds If a Value Is Typed or Pasted Outside Range
table.on("cellEdited", function (cell) {
  if (cell.getField() !== "deliver_quantity") return;

  const row = cell.getRow();
  const available = Number(row.getData().quantity_available) || 0;
  const raw = cell.getValue();

  // If unchecked or no stock available, keep at 0 (or blank)
  if (!row.getData().selected_for_delivery || available <= 0) {
    if (raw !== 0 && raw !== null) {
      cell.setValue(0);
    }
    return;
  }

  let val = Number(raw);
  if (Number.isNaN(val) || val < 1) {
    // Revert to previous valid value, or clamp to 1
    cell.restoreOldValue();
    if (Number(cell.getValue()) < 1) {
      cell.setValue(1);
    }
  } else if (val > available) {
    // Cap at Available
    cell.setValue(available);
  }
});


// Initialize the due date picker.
const dueDateInput = document.getElementById("delivery-date");
if (dueDateInput && window.flatpickr) {
    flatpickr(dueDateInput, { dateFormat: "Y-m-d" });
}

// Handle form submission - collect selected delivery items
const form = document.querySelector("form[method='POST']");
const saveButton = document.getElementById("btn-confirm-save-delivery");
const hiddenField = document.getElementById("new-delivery-items");

if (form && saveButton && hiddenField) {
    saveButton.addEventListener("click", function (event) {
        // Collect items from the table
        const rows = table.getRows();
        const deliveryItems = [];

        rows.forEach((row) => {
            const data = row.getData();
            const deliverQty = Number(data.deliver_quantity) || 0;
            const available = Number(data.quantity_available) || 0;

            if (isRedelivery) {
                // Redelivery: the table is read-only; submit each row's fixed
                // rejected quantity (the server re-validates it anyway).
                if (deliverQty > 0) {
                    deliveryItems.push({
                        purchase_order_item_id: data.purchase_order_item_id,
                        deliver_quantity: deliverQty,
                    });
                }
                return;
            }

            const selected = Boolean(data.selected_for_delivery);
            if (selected && deliverQty > 0 && deliverQty <= available) {
                deliveryItems.push({
                    purchase_order_item_id: data.purchase_order_item_id,
                    deliver_quantity: deliverQty,
                });
            }
        });

        // Populate the hidden field with the collected items
        hiddenField.value = JSON.stringify(deliveryItems);
    });
}