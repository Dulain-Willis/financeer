# Funds mockups (approved)

Static mockups for the Funds spec (issue #19). Open `index.html` through any static server.
They show the **approved** look only; the options that were rejected have been removed.

**The spec wins.** These pages are hand-made and not pixel-exact. Where a mockup and the spec
(or the real app as it is today) disagree, follow the spec and keep the real app's existing
look. Use the mockups for layout, wording and flow of the new Funds parts, not as a reason to
restyle anything that already exists.

Decisions the mockups encode:

- **Navbar:** unchanged from the real app, plus a Funds link between Transactions and
  Categories. No Checking or Available in it. (The mockup navbar is a copy; the real one wins.)
- **Budget page:** Checking (with "as of"), In funds and Available cards at the top, current
  month only. Available is red with a "Cover from a fund" link when negative. The Funds section
  sits below the budget table.
- **Funds page and Budget Funds section:** table by default; cards when the Settings option
  "Funds layout" is set to Cards. In the table, Contribute and Withdraw have a small gap
  between them.
- **Overspending a fund:** a popup before the change. With nobody there, a banner instead.
- **Notices:** banners under the navbar on every page, like the Reconnect banner, each staying
  until answered.

Fake numbers only; none of this is real data.
