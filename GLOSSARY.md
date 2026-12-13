# Financeer

A self-hosted personal finance app. It pulls bank transactions in automatically, so the owner only reviews categories and tracks spending against a monthly budget.

## Language

**Transaction**:
One line in the bank account, money in or money out.
_Avoid_: Purchase, entry, log line

**Pending transaction**:
A transaction the bank has announced but not yet finalized. It stays out of all totals until it posts.
_Avoid_: Unposted, in-flight

**Category**:
The owner's own label for a transaction, such as "Rent" or "Groceries". The bank's suggested label is only a first guess.
_Avoid_: Tag, bucket

**Income category** / **Spending category** / **Fund**:
Every category is exactly one of the three. Only Spending categories can have a category budget.

**Category budget**:
The amount the owner plans to spend in one Spending category in one calendar month.
_Avoid_: Limit, allowance

**Category group**:
An optional, editable grouping of Spending categories, such as "Needs" and "Wants". Budget totals roll up per group.
_Avoid_: Super-category, bucket

**Saved categorization**:
A remembered choice: transactions matching a given merchant or description text automatically get a given category.
_Avoid_: Rule, saved match, mapping

**Matching key**:
What a transaction is matched on: the bank's clean merchant name when there is one, otherwise the bank description with digit-containing words removed. Matching is exact.
_Avoid_: Pattern, snippet

**Display name**:
An optional nickname for a matching key, shown on every transaction with that key. The original bank description is always available on the transaction.
_Avoid_: Alias, label

**Archived category**:
A category hidden from pickers and future budgets while past transactions and months keep it.
_Avoid_: Deleted category

## Funds

**Checking balance**:
What the bank says is in the checking account. The app reads it and never changes it.
_Avoid_: Bank balance

**Available**:
The checking balance minus every current fund balance: the part of checking not set aside.
_Avoid_: Free to spend, "checking" for the app's number

**Fund**:
A category that holds a set-aside part of the checking balance, such as "Car", "Christmas" or "Emergency". Transactions in it lower its balance instead of counting against a monthly budget. Nothing moves at the bank.
_Avoid_: Sinking fund, envelope, savings

**Pay from a fund** / **Just label it**:
The owner's choice for a charge from an earlier month put in a Fund (a charge from the current month always pays from the Fund, unasked). Paid, it comes out of the Fund's money now. Just labelled, it has the Fund as its category but leaves the Fund and Available alone: it stays ordinary spending of its own month. A charge a sync puts in a Fund from an earlier month waits, labelled, for the owner's choice (a Notice). Changing its category clears the choice.
_Avoid_: Back-fill, assign

**Current fund balance**:
How much is set aside in one Fund right now.
_Avoid_: Fund amount

**Fund target**:
The balance a Fund is built up to.
_Avoid_: Goal, cap, limit

**Fund contribution**:
Money the owner sets aside by hand from Available into a Fund.
_Avoid_: Move, transfer, allocation

**Monthly fund contribution**:
An optional amount set aside automatically from Available into a Fund on the 1st of each month, up to its Fund target.
_Avoid_: Auto-save, recurring transfer

**Fund withdrawal**:
Money the owner takes by hand out of a Fund, back into Available. Never more than the current fund balance.
_Avoid_: Move, transfer; "cover" only as part of **Cover from a fund**

**Cover from a fund**:
One or more Fund withdrawals, made together, to bring Available back up to $0 after it went below $0. The name of the action, not a separate kind of money movement.
_Avoid_: Bail out, top up

**Archived fund**:
A Fund the owner is done with: its balance went back to Available and it stays at $0, hidden from the picker and the Funds list, while its history is kept. It can be restored at $0.
_Avoid_: Deleted fund, closed fund

**Notice**:
Something that needs the owner's decision about Funds while they weren't there, such as Available below $0 or being short on the 1st. Shown as a banner under the navbar on every page until answered.
_Avoid_: Alert, warning, notification
