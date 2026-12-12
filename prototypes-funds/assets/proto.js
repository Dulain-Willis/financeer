// Shared bits for the Funds prototypes. Fake numbers only; nothing is saved.
var P = (function () {
  var funds = [
    { id: 'car', name: 'Car', bal: 600, target: 1000, monthly: 100 },
    { id: 'emergency', name: 'Emergency', bal: 5000, target: 5000, monthly: 200 },
    { id: 'christmas', name: 'Christmas', bal: 450, target: 600, monthly: 50 },
    { id: 'vacation', name: 'Vacation', bal: 0, target: 1500, monthly: 0 },
  ];
  var archived = [{ id: 'wedding', name: 'Sam’s wedding', target: 400, monthly: 0 }];
  var checking = 10000;

  function money(n) {
    var s = Math.abs(n).toLocaleString('en-US', { style: 'currency', currency: 'USD' });
    return n < 0 ? '−' + s : s;
  }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function fundTotal() { return funds.reduce(function (a, f) { return a + f.bal; }, 0); }
  function available() { return checking - fundTotal(); }
  function q(name, dflt) { var v = new URLSearchParams(location.search).get(name); return v == null ? dflt : v; }

  // The navbar exactly as in the real app today (brand left, links right), plus the Funds link.
  // Approved: no Checking or Available in the navbar.
  function navbar(active) {
    var items = [['budget', 'Budget', 'budget.html'], ['transactions', 'Transactions', '#'], ['funds', 'Funds', 'funds.html'], ['categories', 'Categories', '#']];
    return '<nav class="navbar navbar-expand navbar-dark bg-dark"><div class="container-fluid px-4">' +
      '<a class="navbar-brand" href="budget.html">financeer</a><ul class="navbar-nav">' +
      items.map(function (i) { return '<li class="nav-item"><a class="nav-link' + (i[0] === active ? ' active' : '') + '" href="' + i[2] + '">' + i[1] + '</a></li>'; }).join('') +
      '<li class="nav-item"><a class="nav-link" href="#"><i class="bi bi-gear-fill"></i></a></li></ul></div></nav>';
  }

  // Yellow strip at the very top: this is a prototype, and which option you are looking at.
  function protoBar(title, variants) {
    var cur = q('v', variants ? variants[0][0] : '');
    var links = (variants || []).map(function (v) {
      var u = new URL(location.href); u.searchParams.set('v', v[0]);
      return v[0] === cur ? '<b>' + v[1] + '</b>' : '<a href="' + u.search + '">' + v[1] + '</a>';
    }).join(' &middot; ');
    return '<div class="proto-bar px-4 py-2 d-flex gap-3"><a href="index.html">&larr; All mockups</a><span><b>PROTOTYPE:</b> ' + title + '</span>' +
      (links ? '<span class="ms-auto">' + links + '</span>' : '') + '</div>';
  }

  function toast(msg, undo) {
    var t = document.getElementById('toast');
    if (!t) {
      t = document.createElement('div'); t.id = 'toast'; t.className = 'toast-lite d-none';
      t.innerHTML = '<span class="toast-message"></span><button class="btn btn-warning btn-sm toast-undo">Undo</button><button class="btn btn-sm btn-outline-light border-0 toast-close">&times;</button>';
      document.body.appendChild(t);
      t.querySelector('.toast-close').onclick = function () { t.classList.add('d-none'); };
    }
    t.querySelector('.toast-message').innerHTML = msg;
    t.querySelector('.toast-undo').classList.toggle('d-none', !undo);
    t.querySelector('.toast-undo').onclick = function () { t.querySelector('.toast-message').textContent = 'Undone.'; this.classList.add('d-none'); };
    t.classList.remove('d-none');
  }

  function fundBar(f) {
    var pct = f.target ? Math.min(100, Math.round(f.bal * 100 / f.target)) : 0;
    return '<div class="progress fund" role="progressbar"><div class="progress-bar ' + (pct >= 100 ? 'bar-full' : 'bar-fund') + '" style="width:' + pct + '%"></div></div>';
  }

  return { funds: funds, archived: archived, checking: checking, money: money, esc: esc, fundTotal: fundTotal, available: available, q: q, navbar: navbar, protoBar: protoBar, toast: toast, fundBar: fundBar };
})();
