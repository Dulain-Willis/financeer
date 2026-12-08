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

**Income category** / **Spending category**:
Every category is one or the other. Only Spending categories can have a category budget.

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
