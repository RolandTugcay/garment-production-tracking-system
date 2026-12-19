const tabledata = JSON.parse(document.getElementById("table-inspection").dataset.inspections);

// void button — role-aware:
// - role "User":    visible on non-voided rows; clicking opens the request
//                   modal to enter a void request reason, then POSTs to
//                   /inspections/<id>/request-void. Disabled while a request
//                   is pending.
// - role "Manager": on own inspections with no pending request: direct void
//                   (opens modal to enter void reason, POSTs to /inspections/<id>/void).
//                   on other users' inspections with pending request: approve/reject.
//                   on own inspections with pending request: approve/reject (unlikely).
//                   on already-voided: shows "Voided" badge.
//                   otherwise: hidden.
var userRole = document.getElementById("table-inspection").dataset.userRole || "";

var voidButtonFormatter = function(cell, formatterParams, onRendered) {
  var rowData = cell.getRow().getData();

  var btn = document.createElement("button");
  btn.type = "button";
  btn.style.width = "75px";
  btn.className = "btn btn-sm btn-outline-danger";
  btn.innerHTML = 'Void';

  // An already-voided inspection shows no actionable void button.
  if (rowData.voided_at) {
    btn.disabled = true;
    btn.title = "Already voided";
    btn.className = "btn btn-sm btn-outline-secondary";
    btn.innerHTML = "Voided";
    return btn;
  }

  // A pending void request exists.
  if (rowData.void_requested) {
    // Role "User": only the "pending" badge, void button hidden.
    if (userRole !== "Manager") {
      var pendingBadge = document.createElement("button");
      pendingBadge.className = "btn btn-sm btn-outline-warning";
      pendingBadge.innerHTML = "Pending";
      pendingBadge.style.width = "75px";
      pendingBadge.disabled = "true";
      pendingBadge.title = "Void request pending approval";
      return pendingBadge;
    }

    // Manager approves or rejects the pending request (any pending request).
    btn.title = "Approve void";
    btn.setAttribute("aria-label", "Approve void of inspection " + (rowData.code || rowData.id));
    btn.addEventListener("click", function(e) {
      e.stopPropagation();

      // Fill the approve modal with this row's inspection and its
      // pending void request reason before showing it.
      document.getElementById("modal-void-inspection-code").textContent =
        rowData.code || ("#" + rowData.id);
      document.getElementById("modal-void-inspection-request-reason").value =
        rowData.void_request_reason || "(no reason given)";
      document.getElementById("void-requested-by").value =
        rowData.void_requested_by || "(unknown user)";
      document.getElementById("void-requested-at").value =
        rowData.void_requested_at || "";

      var form = document.getElementById("void-inspection-form");
      form.action = "/inspections/" + rowData.id + "/void";

      bootstrap.Modal.getOrCreateInstance(
        document.getElementById("modal-void-inspection")
      ).show();
    });
    return btn;
  }

  // No pending request.
  if (userRole === "Manager") {
    // Manager on their own inspection: direct void.
    if (rowData.own_inspection) {
      // Check reinspected state.
      if (rowData.reinspected) {
        btn.disabled = true;
        btn.title = "This inspection was already re-inspected";
        return btn;
      }

      btn.title = "Void inspection";
      btn.setAttribute("aria-label", "Void inspection " + (rowData.code || rowData.id));
      btn.addEventListener("click", function(e) {
        e.stopPropagation();

        // Open the direct-void modal (reuse void-request modal with different title/action).
        var form = document.getElementById("void-request-form");
        form.dataset.targetId = rowData.id;
        form.dataset.managerDirectVoid = "true"; // flag to change modal behavior

        var reasonInput = document.getElementById("modal-void-request-reason");
        if (reasonInput) reasonInput.value = "";
        document.getElementById("modal-void-request-code").textContent =
          rowData.code || ("#" + rowData.id);

        // Update modal title and alert for manager direct void.
        document.getElementById("modal-void-request-label").textContent =
          "Void inspection " + (rowData.code || "#" + rowData.id) + "?";
        var alertDiv = document.querySelector("#modal-void-request .alert");
        if (alertDiv) {
          alertDiv.className = "alert alert-warning";
          alertDiv.textContent = "This will immediately void the inspection and its rejections.";
        }
        var submitBtn = document.querySelector("#void-request-form button[type='submit']");
        if (submitBtn) submitBtn.textContent = "Void Inspection";

        bootstrap.Modal.getOrCreateInstance(
          document.getElementById("modal-void-request")
        ).show();
      });
      return btn;
    }

    // Manager on other users' inspections with no pending request: nothing to do.
    btn.hidden = false;
    btn.disabled = true;
    return btn;
  }

  // Role "User" can only request a void on their own inspections, and an
  // inspection that already has a re-inspection can no longer be voided.
  if (rowData.own_inspection === false) {
    btn.disabled = true;
    btn.title = "You can only request a void on your own inspections";
    return btn;
  }
  if (rowData.reinspected) {
    btn.disabled = true;
    btn.title = "This inspection was already re-inspected";
    return btn;
  }

  // Default (role "User" and any other role): request a void.
  btn.title = "Request void";
  btn.setAttribute("aria-label", "Request void of inspection " + (rowData.code || rowData.id));
  btn.addEventListener("click", function(e) {
    e.stopPropagation();

    // Open the request modal; the form's submit handler sets the action.
    var form = document.getElementById("void-request-form");
    form.dataset.targetId = rowData.id;
    form.dataset.managerDirectVoid = "false";

    var reasonInput = document.getElementById("modal-void-request-reason");
    if (reasonInput) reasonInput.value = "";
    document.getElementById("modal-void-request-code").textContent =
      rowData.code || ("#" + rowData.id);

    // Reset modal to user request state.
    document.getElementById("modal-void-request-label").textContent =
      "Void inspection " + (rowData.code || "#" + rowData.id) + "?";
    var alertDiv = document.querySelector("#modal-void-request .alert");
    if (alertDiv) {
      alertDiv.className = "alert alert-info";
      alertDiv.textContent = "A manager will review and approve this void request.";
    }
    var submitBtn = document.querySelector("#void-request-form button[type='submit']");
    if (submitBtn) submitBtn.textContent = "Send Request";

    bootstrap.Modal.getOrCreateInstance(
      document.getElementById("modal-void-request")
    ).show();
  });

  return btn;
};


// Re-inspection button — logic:
// - rejected = 0                          → hidden (nothing to reinspect; an
//                                           inspection whose rejections are
//                                           all voided also lands here).
// - rejected > 0 and reinspection_qc_id
//   is not null                           → "Reinspected" badge (green).
// - rejected > 0, reinspection_qc_id null,
//   not voided, and not all rejections
//   voided (i.e. rejected > 0 already
//   implies this)                         → "Reinspect" button that opens the
//                                           reinspection form.
// - rejected > 0 but voided               → hidden.
var reinspectButtonFormatter = function(cell, formatterParams, onRendered) {
  var rowData = cell.getRow().getData();

  var btn = document.createElement("button");
  btn.type = "button";
  btn.style.width = "75px";

  // The list route exposes the rejected quantity as "rejected" (non-voided
  // rejections only) and the linked re-inspection id as "reinspection_qc_id".
  if (rowData.rejected > 0) {
    // A re-inspected inspection shows the "Reinspected" badge.
    if (rowData.reinspection_qc_id) {
      btn.className = "btn btn-sm btn-outline-success";
      btn.innerHTML = "Done";
      btn.disabled = "true";
      btn.title = "Already re-inspected";
      return btn;
    }

    // A voided inspection cannot be re-inspected.
    if (rowData.voided_at) {
      btn.hidden = true;
      return btn;
    }

    btn.className = "btn btn-sm btn-outline-danger";
    btn.innerHTML = "Reinspect";
    btn.title = "Reinspect rejections";
    btn.setAttribute("aria-label", "Create reinspection of " + (rowData.code || rowData.id));
    btn.addEventListener("click", function(e) {
      e.stopPropagation();
      // Re-inspection form for this inspection (passes the parent id).
      window.location.href =
        "/inspections/" + rowData.id + "/reinspect";
    });
  } else {
    btn.hidden = true;
  }

  return btn;
};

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


//initialize table
var table = new Tabulator("#table-inspection", {
    data:tabledata,           //load row data from array
    maxHeight: "70vh",      // optional: caps height relative to viewport on resize
    layout:"fitData",      //fit columns to data width; horizontal scrollbar appears when total width exceeds the table
    responsiveLayout:false,  //never collapse columns - show all with horizontal scroll
    addRowPos:"top",          //when adding a new row, add it to the top of the table
    history:false,             //allow undo and redo actions on the table
    pagination:"local",       //paginate the data
    paginationSize:10,         //allow 7 rows per page of data
    paginationCounter:"rows", //display count of paginated rows in footer
    movableColumns:true,      //allow column order to be changed
    initialSort:[             //set the initial sort order of the data
        {column:"id", dir:"desc"},
    ],
    columnDefaults:{
        tooltip:true,         //show tool tips on cells
    },
    columns:[                 //define the table columns
        {title:"id", field:"id", editor:"label", visible: false},
        {title:"Code", field:"code", editor:"label",
            formatter: "link",
            formatterParams: {
                labelField: "code",
                url: (cell) => "/inspections/" + cell.getData().id + "/form",
                target: "_self",
            },
            headerFilter: "input",
            clearable: true,
        },
        // {title:"Stage", field:"stage", editor:"label",
        //   headerFilter: "list",
        //   headerFilterParams: {
        //     values: ["Internal", "External"],
        //     clearable: true,
        //   },
        // },
        {title:"Type", field:"type", editor:"label",
          formatter: function(cell, formatterParams, onRendered) {
            var value = cell.getValue();

            if (value == 'Initial') {
                
            } else if (value == 'Reinspection') {
                
            } 

            return value;
          },
          headerFilter: "list",
          headerFilterParams: {
            values: ["Initial", "Reinspection"],
            clearable: true,
          },
        },
        {title:"Color", field:"color", editor:"label", 
          headerFilter: "list",
          headerFilterParams: {
            valuesLookup: true, // populates options from unique values in "category"
            clearable: true,    // adds an "x" button to clear the filter
            sort: "asc"         // optional: sort dropdown options alphabetically
          }
        },
        {title:"Size", field:"size", editor:"label",
          headerFilter: "list",
          headerFilterParams: {
            valuesLookup: true, // populates options from unique values in "category"
            clearable: true,    // adds an "x" button to clear the filter
            sort: "asc"         // optional: sort dropdown options alphabetically
          }
        },
        {title:"Quantity", field:"quantity", editor:"label",
          sorter: "number",
          headerFilter: createComparisonHeaderFilter,
          headerFilterFunc: comparisonFilterFunc,
          headerFilterParams: { placeholder: "" },
          headerFilterLiveFilter: false, // prevents Tabulator from re-rendering custom DOM on keystrokes
        },
        {title:"Passed", field:"passed", editor:"label",
          sorter: "number",
          headerFilter: createComparisonHeaderFilter,
          headerFilterFunc: comparisonFilterFunc,
          headerFilterParams: { placeholder: "" },
          headerFilterLiveFilter: false,
        },
        {title:"Rejected", field:"rejected", editor:"label",
            formatter: function(cell, formatterParams, onRendered) {
              var value = cell.getValue();
              var rowData = cell.getData();
              var hasReinspection = rowData.reinspection_qc_id != null && rowData.reinspection_qc_id !== '';
              
              if (value > 0) {
                  if (hasReinspection) {
                      cell.getElement().style.color = "#16a829"; // Green - reinspected
                  } else {
                      cell.getElement().style.color = "#dc3545"; // Red - rejected, not reinspected
                  }
              } else {

              }
              
              return value;
            }, 
            sorter: "number",
            headerFilter: createComparisonHeaderFilter,
            headerFilterFunc: comparisonFilterFunc,
            headerFilterParams: { placeholder: "" },
            headerFilterLiveFilter: false,
        },
        {title:"Inspected By", field:"inspected_by", editor:"label", headerFilter: "input", clearable: true,},
        {title:"Inspected At", field:"inspected_at", editor:"label", headerFilter: "input", clearable: true,},
        {title:"Reinspect", field:"reinspect", editor:"label", headerSort: false, formatter: reinspectButtonFormatter},
        {title:"Reinspect Code", field:"reinspected_code", editor:"label", headerFilter: "input", clearable: true,
          formatter: "link",
          formatterParams: {
              labelField: "reinspected_code",
              url: (cell) => "/inspections/" + cell.getData().reinspected_id + "/form",
              target: "_self",
          },
          headerFilter: "input",
          clearable: true,
        },
        {title:"Reinspected By", field:"reinspected_by", editor:"label", headerFilter: "input", clearable: true,},
        {title:"Reinspected At", field:"reinspected_at", editor:"label", headerFilter: "input", clearable: true,},
        {title:"Void", field:"void", editor:"label", headerSort: false, formatter: voidButtonFormatter},
        {title:"Void Request By", field:"void_requested_by", editor:"label", headerFilter: "input", clearable: true,},
        {title:"Voided By", field:"voided_by", editor:"label", headerFilter: "input", clearable: true,},
        {title:"Voided At", field:"voided_at", editor:"label", headerFilter: "input", clearable: true,},
        {title:"Void Reason", field:"void_reason", editor:"label", headerFilter: "input", clearable: true,},
    ],
});

// Void REQUEST modal (role "User"): POST the request reason to
// /inspections/<id>/request-void. The action is set on submit because the
// target inspection id is chosen per row by the void button formatter.
// Manager direct-void (own inspection, no pending request): POST to /inspections/<id>/void.
var voidRequestForm = document.getElementById("void-request-form");
if (voidRequestForm) {
    voidRequestForm.addEventListener("submit", function(e) {
        var targetId = voidRequestForm.dataset.targetId;
        var reason = document.getElementById("modal-void-request-reason").value.trim();
        var managerDirectVoid = voidRequestForm.dataset.managerDirectVoid === "true";

        if (!targetId || !reason) {
            e.preventDefault();
            return;
        }

        if (managerDirectVoid) {
            voidRequestForm.action = "/inspections/" + targetId + "/void";
            document.getElementById("modal-void-request-reason").name = "void_reason";
        } else {
            voidRequestForm.action = "/inspections/" + targetId + "/request-void";
            document.getElementById("modal-void-request-reason").name = "void_request_reason";
        }
    });
}

// Void INSPECTION modal (role "Manager"): handles both Approve and Reject.
var voidInspectionForm = document.getElementById("void-inspection-form");
if (voidInspectionForm) {
    // Track which submit button was pressed.
    let activeSubmitButton = null;
    voidInspectionForm.querySelectorAll("[type='submit']").forEach((btn) => {
        btn.addEventListener("click", () => {
            activeSubmitButton = btn;
        });
    });

    voidInspectionForm.addEventListener("submit", function(e) {
        var reason = document.getElementById("modal-void-inspection-request-reason").value.trim();
        var inspectionId = voidInspectionForm.action.split("/").pop(); // extract id from action

        if (activeSubmitButton?.name === "modal_void_inspection_reject") {
            // Manager clicked "Reject Request" — no reason required.
            // POST to .../<id>/reject-void.
            var baseAction = voidInspectionForm.action;
            if (baseAction) {
                voidInspectionForm.action = baseAction.replace(/\/void$/, `/${inspectionId}/reject-void`);
            }
            // No reason validation needed for reject.
            document.getElementById("modal-void-inspection-request-reason").required = false;
        } else {
            // Manager clicked "Approve Void" — use request reason as void reason.
            if (!reason) {
                e.preventDefault();
                return;
            }
            // Action already set to /inspections/<id>/void by the void button handler.
            document.getElementById("modal-void-inspection-request-reason").disabled = false;
            document.getElementById("modal-void-inspection-request-reason").name = "void_reason";
        }
    });
}


