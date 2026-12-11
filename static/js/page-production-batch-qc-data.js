var tabledata = [
    {id:1, name:"Oli Bob", progress:12, gender:"male", rating:1, col:"red", dob:"19/02/1984", car:1},
];

//initialize table
var table = new Tabulator("#example-table", {
    data:tabledata, //assign data to table
    autoColumns:true, //create columns from data field names
});

var table = new Tabulator("#example-table", {
    data:tabledata,           //load row data from array
    layout:"fitColumns",      //fit columns to width of table
    responsiveLayout:"hide",  //hide columns that don't fit on the table
    addRowPos:"top",          //when adding a new row, add it to the top of the table
    history:false,             //allow undo and redo actions on the table
    pagination:"local",       //paginate the data
    paginationSize:7,         //allow 7 rows per page of data
    paginationCounter:"rows", //display count of paginated rows in footer
    movableColumns:true,      //allow column order to be changed
    initialSort:[             //set the initial sort order of the data
        {column:"name", dir:"asc"},
    ],
    columnDefaults:{
        tooltip:true,         //show tool tips on cells
    },
    columns:[                 //define the table columns
        {title:"Code", field:"code", editor:"label"},
        {title:"Stage", field:"stage", editor:"label"},
        {title:"Type", field:"type", editor:"label"},
        {title:"Color", field:"color", editor:"label"},
        {title:"Size", field:"size", editor:"label"},
        {title:"Quantity", field:"quantity", editor:"label"},
        {title:"Passed", field:"rejected", editor:"label"},
        {title:"Rejected", field:"rejected", editor:"label"},
        {title:"Inspected By", field:"inspected_by", editor:"label"},
        {title:"Inspected At", field:"created_at", editor:"label"},
        {title:"Voided By", field:"voided_by", editor:"label"},
        {title:"Voided At", field:"voided_at", editor:"label"},
        {title:"Actions", field:"actions", editor:"label"},
        // {title:"Task Progress", field:"progress", hozAlign:"left", formatter:"progress", editor:true},
        // {title:"Gender", field:"gender", width:95, editor:"list", editorParams:{values:["male", "female"]}},
        // {title:"Rating", field:"rating", formatter:"star", hozAlign:"center", width:100, editor:true},
        // {title:"Color", field:"col", width:130, editor:"input"},
        // {title:"Date Of Birth", field:"dob", width:130, sorter:"date", hozAlign:"center"},
        // {title:"Driver", field:"car", width:90,  hozAlign:"center", formatter:"tickCross", sorter:"boolean", editor:true},
    ],
});