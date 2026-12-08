// financeer's browser code. Plain JavaScript, no build step.
// - the toast after a change (the server asks for it with an HX-Trigger header)
// - the "Saved" flash on the Categories page
// - the category dropdown on each transaction row
// - two-click buttons and "+ New group" on the Categories page

// htmx: a rejected change (422) still swaps in, so the page can show why.
document.addEventListener("htmx:beforeSwap", function (event) {
  if (event.detail.xhr.status === 422) {
    event.detail.shouldSwap = true;
    event.detail.isError = false;
  }
});

// ---- toast -----------------------------------------------------------------

var toastTimer = null;

function showToast(message) {
  var toast = document.getElementById("toast");
  toast.querySelector(".toast-message").textContent = message;
  toast.classList.remove("d-none");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(function () { toast.classList.add("d-none"); }, 3500);
}

document.body.addEventListener("showToast", function (event) { showToast(event.detail.message); });
document.getElementById("toast").querySelector("button").addEventListener("click", function () {
  document.getElementById("toast").classList.add("d-none");
});

// Runs the events named in a response's HX-Trigger header (for fetch() calls, which htmx doesn't see).
function runTriggers(response) {
  var header = response.headers.get("HX-Trigger");
  if (!header) return;
  var events = JSON.parse(header);
  Object.keys(events).forEach(function (name) {
    document.body.dispatchEvent(new CustomEvent(name, { detail: events[name] }));
  });
}

// ---- "Saved" on the Categories page -------------------------------------------

var savedTimer = null;
document.body.addEventListener("flashSaved", function () {
  var saved = document.getElementById("saved");
  if (!saved) return;
  saved.textContent = "Saved";
  clearTimeout(savedTimer);
  savedTimer = setTimeout(function () { saved.textContent = ""; }, 1500);
});

// ---- Transactions list --------------------------------------------------------

// Swapping in a fresh list keeps the expanded rows expanded.
function openDetailRows() {
  return Array.from(document.querySelectorAll("tr.detail.show")).map(function (tr) { return tr.dataset.row; });
}

function reopenDetailRows(ids) {
  ids.forEach(function (id) {
    var detail = document.querySelector('tr.detail[data-row="' + CSS.escape(id) + '"]');
    var toggle = document.querySelector('tr.tx-row[data-row="' + CSS.escape(id) + '"] .toggle');
    if (!detail || !toggle) return;
    detail.classList.add("show");
    toggle.classList.remove("collapsed");
    toggle.setAttribute("aria-expanded", "true");
  });
}

var openBeforeSwap = [];
document.addEventListener("htmx:beforeSwap", function (event) {
  if (event.detail.target.id === "tx-list") openBeforeSwap = openDetailRows();
});
document.addEventListener("htmx:afterSwap", function (event) {
  if (event.detail.target.id === "tx-list") reopenDetailRows(openBeforeSwap);
});

function replaceTransactionList(html) {
  var open = openDetailRows();
  var list = document.getElementById("tx-list");
  list.innerHTML = html;
  htmx.process(list);
  reopenDetailRows(open);
}

// Posts a category choice for one transaction: `fields` is {category_id} for
// /category, or {name, type, group_id} for /new-category. Swaps in the updated
// list. Returns "" when it worked, else the reason it was rejected.
async function chooseCategory(url, fields) {
  var response = await fetch(url, {
    method: "POST",
    headers: { "HX-Request": "true" },
    body: new URLSearchParams(fields),
  });
  if (!response.ok) return (await response.text()) || "Something went wrong.";
  replaceTransactionList(await response.text());
  runTriggers(response);
  return "";
}

// ---- the category dropdown ------------------------------------------------------

var popover = null;

function closePopover() {
  if (popover) { popover.remove(); popover = null; }
}

function escapeHtml(text) {
  var div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

function pickerData() {
  return JSON.parse(document.getElementById("picker-data").textContent);
}

function openPopover(button) {
  closePopover();
  var transactionUrl = button.dataset.transactionUrl;  // e.g. /transactions/<id>
  var listQuery = button.dataset.query;  // the month and filter to show afterwards
  popover = document.createElement("div");
  popover.className = "cat-pop";
  popover.setAttribute("role", "dialog");
  popover.setAttribute("aria-label", "Choose a category");
  // Clicks inside stay inside (the page closes the dropdown on any other click).
  popover.addEventListener("click", function (event) { event.stopPropagation(); });
  var box = button.getBoundingClientRect();
  popover.style.left = Math.max(8, Math.min(box.left + window.scrollX, window.innerWidth - 290)) + "px";
  popover.style.top = (box.bottom + window.scrollY + 4) + "px";
  document.body.appendChild(popover);
  showList();

  function showList() {
    popover.innerHTML =
      '<input class="form-control form-control-sm mb-1" placeholder="Search... (Enter picks the first)" aria-label="Search categories">' +
      '<div class="list" role="listbox"></div>';
    var search = popover.querySelector("input");
    var list = popover.querySelector(".list");

    function draw() {
      var searchText = search.value.toLowerCase().trim();
      var html = '<button type="button" class="item add fw-semibold text-primary">+ Add category</button>';
      var shown = 0;
      pickerData().sections.forEach(function (section) {
        var matches = section.categories.filter(function (c) { return c.name.toLowerCase().indexOf(searchText) >= 0; });
        if (!matches.length) return;
        html += '<div class="lbl">' + escapeHtml(section.label) + "</div>";
        matches.forEach(function (c) {
          html += '<button type="button" role="option" class="item' + (shown++ === 0 ? " first" : "") +
                  '" data-id="' + c.id + '">' + escapeHtml(c.name) + "</button>";
        });
      });
      if (!shown) html += '<div class="text-muted small p-2">No match</div>';
      list.innerHTML = html;
    }

    search.addEventListener("input", draw);
    search.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        var first = list.querySelector(".item.first");
        if (first) pick(first.dataset.id);
      }
    });
    list.addEventListener("click", function (event) {
      var item = event.target.closest(".item");
      if (!item) return;
      if (item.classList.contains("add")) showAddForm(search.value.trim());
      else pick(item.dataset.id);
    });
    draw();
    search.focus();
  }

  async function pick(categoryId) {
    closePopover();
    await chooseCategory(transactionUrl + "/category?" + listQuery, { category_id: categoryId });
  }

  // "+ Add category": name, Income or Spending, and a group (Spending only).
  function showAddForm(name) {
    var groups = pickerData().groups.map(function (g) {
      return '<option value="' + g.id + '">' + escapeHtml(g.name) + "</option>";
    }).join("");
    popover.innerHTML =
      '<div class="small fw-semibold mb-1">Add category</div>' +
      '<input class="form-control form-control-sm mb-2" name="new_name" placeholder="Category name" aria-label="Category name">' +
      '<div class="mb-2">' +
      '<div class="form-check form-check-inline"><input class="form-check-input" type="radio" name="new_type" id="new-type-spending" value="spending" checked>' +
      '<label class="form-check-label small" for="new-type-spending">Spending</label></div>' +
      '<div class="form-check form-check-inline"><input class="form-check-input" type="radio" name="new_type" id="new-type-income" value="income">' +
      '<label class="form-check-label small" for="new-type-income">Income</label></div></div>' +
      '<div class="mb-2 group-choice"><select class="form-select form-select-sm" name="new_group_id" aria-label="Category group">' +
      '<option value="__new">+ New group</option><option value="" selected>No group</option>' + groups + "</select>" +
      '<input class="form-control form-control-sm mt-1 d-none" name="new_group_name" placeholder="New group name" aria-label="New group name"></div>' +
      '<div class="text-danger small mb-1 error" role="alert"></div>' +
      '<div class="d-flex gap-2 justify-content-end">' +
      '<button type="button" class="btn btn-sm btn-outline-secondary back">Back</button>' +
      '<button type="button" class="btn btn-sm btn-primary ok">Add and use</button></div>';
    var nameInput = popover.querySelector("[name=new_name]");
    nameInput.value = name;
    popover.querySelectorAll("[name=new_type]").forEach(function (radio) {
      radio.addEventListener("change", function () {
        popover.querySelector(".group-choice").classList.toggle("d-none", typeOf() === "income");
      });
    });
    var groupSelect = popover.querySelector("[name=new_group_id]");
    var groupNameInput = popover.querySelector("[name=new_group_name]");
    groupSelect.addEventListener("change", function () {
      groupNameInput.classList.toggle("d-none", groupSelect.value !== "__new");
      if (groupSelect.value === "__new") groupNameInput.focus();
    });
    groupNameInput.addEventListener("keydown", function (event) { if (event.key === "Enter") add(); });
    popover.querySelector(".back").addEventListener("click", showList);
    popover.querySelector(".ok").addEventListener("click", add);
    nameInput.addEventListener("keydown", function (event) { if (event.key === "Enter") add(); });
    nameInput.focus();

    function typeOf() { return popover.querySelector("[name=new_type]:checked").value; }

    async function add() {
      var error = await chooseCategory(transactionUrl + "/new-category?" + listQuery, {
        name: nameInput.value,
        type: typeOf(),
        group_id: typeOf() === "income" ? "" : groupSelect.value,
        new_group_name: groupNameInput.value,
      });
      if (error) popover.querySelector(".error").textContent = error;
      else closePopover();
    }
  }
}

document.addEventListener("click", function (event) {
  var button = event.target.closest(".cat-btn");
  if (button) { openPopover(button); return; }
  if (popover && !popover.contains(event.target)) closePopover();
});
document.addEventListener("keydown", function (event) {
  if (event.key === "Escape") closePopover();
});

// ---- Categories page ------------------------------------------------------------

// A button with data-arm="Really delete?" asks once more: the first click shows
// that label, a second click within 3 seconds sends htmx the "confirmed" event.
document.addEventListener("click", function (event) {
  var button = event.target.closest("[data-arm]");
  if (!button) return;
  if (button.dataset.armed) { htmx.trigger(button, "confirmed"); return; }
  var label = button.textContent;
  button.dataset.armed = "1";
  button.textContent = button.dataset.arm;
  button.classList.replace("btn-outline-danger", "btn-danger");
  setTimeout(function () {
    delete button.dataset.armed;
    button.textContent = label;
    button.classList.replace("btn-danger", "btn-outline-danger");
  }, 3000);
});

// "+ New group" in a Categories table group dropdown: a name input takes the
// dropdown's place. Enter or Add saves (see the row's hx-trigger); x goes back.
document.addEventListener("change", function (event) {
  var select = event.target;
  if (select.name !== "group_id" || select.value !== "__new") return;
  var newGroup = select.parentElement.querySelector(".new-group");
  if (!newGroup) return;
  select.classList.add("d-none");
  newGroup.classList.remove("d-none");
  newGroup.querySelector("input").focus();
});
document.addEventListener("click", function (event) {
  var cancel = event.target.closest(".new-group-cancel");
  if (!cancel) return;
  var newGroup = cancel.closest(".new-group");
  var select = newGroup.parentElement.querySelector("select[name=group_id]");
  var original = Array.from(select.options).find(function (o) { return o.defaultSelected; });
  select.value = original ? original.value : "";
  newGroup.querySelector("input").value = "";
  newGroup.classList.add("d-none");
  select.classList.remove("d-none");
});
