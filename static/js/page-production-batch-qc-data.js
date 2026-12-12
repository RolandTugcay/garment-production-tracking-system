const tabledata = JSON.parse(document.getElementById("table-inspection").dataset.inspections);

//initialize table
var table = new Tabulator("#table-inspection", {
    data:tabledata,           //load row data from array
    layout:"fitDataFill",      //fit columns to width of table
    responsiveLayout:"hide",  //hide columns that don't fit on the table
    addRowPos:"top",          //when adding a new row, add it to the top of the table
    history:false,             //allow undo and redo actions on the table
    pagination:"local",       //paginate the data
    paginationSize:7,         //allow 7 rows per page of data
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
            },},
        {title:"Stage", field:"stage", editor:"label"},
        {title:"Type", field:"type", editor:"label"},
        {title:"Color", field:"color", editor:"label"},
        {title:"Size", field:"size", editor:"label"},
        {title:"Quantity", field:"quantity", editor:"label"},
        {title:"Passed", field:"passed", editor:"label"},
        {title:"Rejected", field:"rejected", editor:"label",
            formatter: function(cell, formatterParams, onRendered) {
                var value = cell.getValue();
                
                if (value > 0) {
                    cell.getElement().style.color = "#dc3545"; // Red
                } else {
                    cell.getElement().style.color = "#28a745"; // Green
                }
                
                return value; // Return the text to display
            }
        },
        {title:"Inspected By", field:"inspected_by", editor:"label"},
        {title:"Inspected At", field:"inspected_at", editor:"label"},
        {title:"Voided By", field:"voided_by", editor:"label"},
        {title:"Voided At", field:"voided_at", editor:"label"},
        {title:"Void Reason", field:"void_reason", editor:"label"},
        {title:"Actions", field:"actions", editor:"label"},
    ],
});


