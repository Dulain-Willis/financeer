// financeer's browser code. Plain JavaScript, no build step.
// - the toast after a change (the server asks for it with an HX-Trigger header)
// - the "Saved" flash on the Categories page
// - the category dropdown on each transaction row, and "How should this apply?"
// - two-click Delete buttons and "+ New group" on the Categories page

// htmx: a rejected change (422) still swaps in, so the page can show why.
document.addEventListener("htmx:beforeSwap", function (event) {
  if (event.detail.xhr.status === 422) {
    event.detail.shouldSwap = true;
    event.detail.isError = false;
  }
});

// ---- toast -----------------------------------------------------------------

var toastTimers = [];
var toastUndoUrl = null;
var toastUndoTarget = null;

// `toast` is {message}, plus `undo` (a URL) after a change that can be undone,
// or `brief` after an Undo: then it fades out quickly. The Undo response
// replaces the element whose id is `undo_target` (default: the transaction list). (Not `target`: htmx would dispatch the event there.)
function showToast(toast) {
  var element = document.getElementById("toast");
  var undoButton = element.querySelector(".toast-undo");
  element.querySelector(".toast-message").textContent = toast.message;
  toastUndoUrl = toast.undo || null;
  toastUndoTarget = toast.undo_target || null;
  undoButton.classList.toggle("d-none", !toastUndoUrl);
  element.classList.remove("d-none", "fade-out");
  toastTimers.forEach(clearTimeout);
  if (toast.brief) {
    toastTimers = [setTimeout(function () { element.classList.add("fade-out"); }, 1400),
                   setTimeout(hideToast, 1900)];
  } else {
    toastTimers = [setTimeout(hideToast, toastUndoUrl ? 15000 : 3500)];
  }
}

function hideToast() {
  document.getElementById("toast").classList.add("d-none");
}

document.body.addEventListener("showToast", function (event) { showToast(event.detail); });
document.getElementById("toast").querySelector(".toast-close").addEventListener("click", hideToast);
document.getElementById("toast").querySelector(".toast-undo").addEventListener("click", async function () {
  var url = toastUndoUrl, target = toastUndoTarget;
  hideToast();
  var response = await fetch(url, { method: "POST", headers: { "HX-Request": "true" } });
  if (response.status === 409) return showToast({ message: await response.text() });  // refused: says why
  if (!response.ok) return;
  if (target) {
    var element = document.getElementById(target);
    element.innerHTML = await response.text();
    htmx.process(element);
  } else {
    replaceTransactionList(await response.text());
  }
  runTriggers(response);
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
// Again after settling: htmx then resets the class of elements that keep their id
// (the detail rows) to what the server sent, which closes them.
["htmx:afterSwap", "htmx:afterSettle"].forEach(function (name) {
  document.addEventListener(name, function (event) {
    if (event.detail.target.id === "tx-list") reopenDetailRows(openBeforeSwap);
  });
});

function replaceTransactionList(html) {
  var open = openDetailRows();
  var list = document.getElementById("tx-list");
  list.innerHTML = html;
  htmx.process(list);
  reopenDetailRows(open);
}

// Chooses a category for one transaction (the single place a pick is posted).
// `fields` is {category_id}, or {name, type, group_id, new_group_name} for a new category.
// First asks "How should this apply?" (Just this one / Also apply to the N
// others like it, or to future ones like it). The server checks a new category
// before the step opens, so a refusal shows in the "+ Add category" form.
// Swaps in the updated list. Returns "" when it worked or was cancelled, else
// why it was rejected (also shown in a toast if the form has closed by then).
async function chooseCategory(transactionUrl, listQuery, fields) {
  var choice = fields.category_id ? { category_id: fields.category_id } : fields;
  var step = await fetch(transactionUrl + "/scope?" + new URLSearchParams(choice));
  if (step.status === 422) return (await step.text()) || "Something went wrong.";
  if (!step.ok) return "Something went wrong.";
  var scope = "one";
  if (step.status === 200) {  // 204: "Also apply" would change nothing, so nothing to ask
    closePopover();
    scope = await askScope(await step.text());
    if (!scope) return "";  // cancelled
  }
  var action = fields.category_id ? "/category?" : "/new-category?";
  var answers = {};
  var response;
  for (;;) {
    response = await fetch(transactionUrl + action + listQuery, {
      method: "POST",
      headers: { "HX-Request": "true" },
      body: new URLSearchParams(Object.assign({ scope: scope }, fields, answers)),
    });
    // A Funds popup first (e.g. the overspend popup): nothing has changed yet.
    if (response.status !== 409 || !response.headers.get("Fund-Question")) break;
    closePopover();
    var answer = await askFundQuestion(await response.text());
    if (!answer) return "";  // cancelled: nothing changes
    Object.assign(answers, answer);
  }
  if (!response.ok) {
    var why = (await response.text()) || "Something went wrong.";
    if (!popover) showToast({ message: why });
    return why;
  }
  replaceTransactionList(await response.text());
  runTriggers(response);
  return "";
}

// Shows the "How should this apply?" step (HTML from the server) in #scope-modal.
// Resolves to "one", "all", or null when cancelled.
function askScope(html) {
  var modalElement = document.getElementById("scope-modal");
  var modal = bootstrap.Modal.getOrCreateInstance(modalElement);
  var body = modalElement.querySelector(".modal-body");
  body.innerHTML = html;
  var preview = body.querySelector(".preview");
  body.querySelectorAll("[name=scope]").forEach(function (radio) {
    radio.addEventListener("change", function () {
      if (preview) preview.classList.toggle("dim", body.querySelector("[name=scope]:checked").value !== "all");
    });
  });
  var showAll = body.querySelector(".show-all");
  if (showAll) showAll.addEventListener("click", function () {
    body.querySelectorAll("[data-more]").forEach(function (li) { li.classList.remove("d-none"); });
    showAll.remove();
  });
  return new Promise(function (resolve) {
    var answer = null;
    body.querySelector(".apply").addEventListener("click", function () {
      answer = body.querySelector("[name=scope]:checked").value;
      modal.hide();
    });
    modalElement.addEventListener("hidden.bs.modal", function () { resolve(answer); }, { once: true });
    modal.show();
  });
}

// Shows a Funds popup (HTML from the server: the whole .modal-content) in the
// shared dialog, centred. Each `[data-answer]` button answers it with its
// name=value. Resolves to {name: value}, or null when cancelled.
function askFundQuestion(html) {
  var modalElement = sharedDialog.element, modal = sharedDialog.modal;
  var content = modalElement.querySelector(".modal-content");
  modalElement.querySelector(".modal-dialog").classList.add("modal-dialog-centered");
  content.innerHTML = html;
  return new Promise(function (resolve) {
    var answer = null;
    content.querySelectorAll("[data-answer]").forEach(function (button) {
      button.addEventListener("click", function () {
        answer = {};
        answer[button.name] = button.value;
        modal.hide();
      });
    });
    modalElement.addEventListener("hidden.bs.modal", function () { resolve(answer); }, { once: true });
    modal.show();
  });
}

// A dialog with a choice to make first (the earlier-month question): its OK
// ([data-needs-choice]) stays disabled until a radio ([data-choice]) is picked.
// In a popup, OK answers with the chosen value (askFundQuestion reads it on click).
document.addEventListener("change", function (event) {
  if (!event.target.matches("input[data-choice]")) return;
  var ok = event.target.closest(".modal-content").querySelector("[data-needs-choice]");
  ok.disabled = false;
  if (ok.hasAttribute("data-answer")) ok.value = event.target.value;
});

// "and N more" under a dialog's short list: show the whole list (it scrolls on its own when long).
document.addEventListener("click", function (event) {
  var more = event.target.closest("[data-show-more]");
  if (!more) return;
  more.closest(".modal-content").querySelectorAll("[data-more]").forEach(function (li) { li.classList.remove("d-none"); });
  more.remove();
});

// htmx posts (the "Use <suggestion>" button) can get a Funds popup too: ask
// it, then post again with the answer.
document.addEventListener("htmx:beforeSwap", async function (event) {
  var xhr = event.detail.xhr;
  if (xhr.status !== 409 || !xhr.getResponseHeader("Fund-Question")) return;
  event.detail.shouldSwap = false;
  event.detail.isError = false;
  var config = event.detail.requestConfig;
  var answer = await askFundQuestion(xhr.responseText);
  if (answer) htmx.ajax(config.verb.toUpperCase(), config.path, { target: event.detail.target, values: answer });
});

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
    await chooseCategory(transactionUrl, listQuery, { category_id: categoryId });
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
      var error = await chooseCategory(transactionUrl, listQuery, {
        name: nameInput.value,
        type: typeOf(),
        group_id: typeOf() === "income" ? "" : groupSelect.value,
        new_group_name: groupNameInput.value,
      });
      if (error && popover) popover.querySelector(".error").textContent = error;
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

// ---- two-click Delete ---------------------------------------------------------
// A button with data-arm="Really delete?" asks first: the first click arms it
// for 3 seconds, the second sends htmx the "confirmed" event (its hx-trigger).
document.addEventListener("click", function (event) {
  var button = event.target.closest("[data-arm]");
  if (!button) return;
  if (button.dataset.armed) { htmx.trigger(button, "confirmed"); return; }
  var label = button.innerHTML;
  button.dataset.armed = "1";
  button.innerHTML = button.dataset.arm;
  button.classList.replace("btn-outline-danger", "btn-danger");
  setTimeout(function () {
    delete button.dataset.armed;
    button.innerHTML = label;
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

// ---- the shared dialog (base.html #dialog) ----------------------------------------
// Contribute, Withdraw, a Fund's Settings and History, a banner's dialog (like short
// on the 1st's Decide), Cover from a fund: a button loads the content (hx-get into
// "#dialog .modal-content"), then it opens. The Funds popups use it too (askFundQuestion).
var sharedDialog = (function () {
  var element = document.getElementById("dialog");
  var modal = bootstrap.Modal.getOrCreateInstance(element);
  if (element.hasAttribute("data-open")) modal.show();  // a refused plain post
  document.addEventListener("htmx:afterSwap", function (event) {
    if (event.detail.target.closest("#dialog") && event.detail.requestConfig.verb === "get") modal.show();
  });
  document.addEventListener("htmx:afterSettle", addUpSplit);  // a loaded or refused-and-shown-again split
  element.addEventListener("shown.bs.modal", function () {
    var first = element.querySelector("input:not([type=hidden])");
    if (first) first.select();
  });
  element.addEventListener("hidden.bs.modal", function () {
    element.querySelector(".modal-dialog").classList.remove("modal-dialog-centered");  // only the popups are centred
  });
  return { element: element, modal: modal };
})();

// ---- Funds page: the New fund dialog ----------------------------------------------

// A fund was created, or a Fund changed: close the dialogs and empty New fund for the next one.
document.body.addEventListener("fundSaved", function () {
  sharedDialog.modal.hide();
  var dialog = document.getElementById("new-fund");
  if (!dialog) return;
  bootstrap.Modal.getOrCreateInstance(dialog).hide();
  var form = document.getElementById("new-fund-form");
  form.querySelectorAll("input").forEach(function (input) { input.value = ""; });  // reset() would bring back a refused attempt
  form.querySelector("[data-field=error]").textContent = "";
});
(function () {
  var dialog = document.getElementById("new-fund");
  if (!dialog) return;
  if (dialog.hasAttribute("data-open")) bootstrap.Modal.getOrCreateInstance(dialog).show();  // a refused plain post
  dialog.addEventListener("shown.bs.modal", function () { document.getElementById("fund-name").focus(); });
})();

// A dialog's answer changed money, so every number on the page may be stale:
// reload, then show the toast (kept across the reload in sessionStorage).
document.body.addEventListener("reloadWithToast", function (event) {
  // Only the message: htmx adds the requesting element to the detail, which can't be stored.
  sessionStorage.setItem("toastAfterReload", JSON.stringify({ message: event.detail.message }));
  location.reload();
});
(function () {
  var stored = sessionStorage.getItem("toastAfterReload");
  if (!stored) return;
  sessionStorage.removeItem("toastAfterReload");
  showToast(JSON.parse(stored));
})();

// A split dialog (form[data-split], data-available in cents): the total of its
// amounts against Available as they are typed; saving waits until it fits.
function addUpSplit() {
  var form = document.querySelector("form[data-split]");
  if (!form) return;
  var cents = 0, bad = false;
  form.querySelectorAll("[data-split-amount]").forEach(function (input) {
    var text = input.value.replace(/[$,\s]/g, "");
    if (!text) return;
    if (!/^\d*(\.\d{0,2})?$/.test(text)) { bad = true; return; }
    cents += Math.round(parseFloat(text || "0") * 100);
  });
  var available = parseInt(form.dataset.available, 10);
  var fits = !bad && cents <= available;
  var hint = form.querySelector("[data-split-total]");
  hint.className = "small mt-2 " + (fits ? "text-muted" : "text-danger");
  hint.textContent = bad ? "Enter amounts like 50.00."
    : "Total " + dollars(cents) + " of " + dollars(available) + " Available" + (fits ? "" : ": lower some amounts");
  form.querySelector("button[value=split]").disabled = !fits;
}
function dollars(cents) {
  var sign = cents < 0 ? "-" : "";
  cents = Math.abs(cents);
  return sign + "$" + Math.floor(cents / 100).toLocaleString("en-US") + "." + String(cents % 100).padStart(2, "0");
}
document.addEventListener("input", function (event) {
  if (event.target.matches("form[data-split] [data-split-amount]")) addUpSplit();
});
