# Funds are part of the real checking balance, and fund balances are always derived

The v1 spec parked funds and said they "would not reconcile against the checking account". We reversed that: the app now reads the checking balance from Plaid (its `available` balance, the free cached one, matching what Truist shows), and Funds are set-aside parts of that one number, with Available = checking balance − every current fund balance. Funds that float free of the bank can drift into totals that no longer match reality with nothing to catch it; tying them to the balance makes the app's split always add up to what is really in the account.

To keep that true, no fund balance is ever stored. Each is worked out from its history (fund contributions, monthly fund contributions, fund withdrawals and the transactions in that Fund, pending ones included), so recategorizing, bank changes, removed pending charges and undo correct it on their own. A Fund never goes below $0 (overspending comes out of Available) and never goes above its Fund target without the owner choosing to.

## Consequences

- Pending transactions count toward fund balances but still stay out of monthly budget totals; otherwise a pending fund charge would lower the checking balance before it lowered the Fund, and Available would swing.
- A Fund's history is ordered by when things happened to the Fund. A transaction counts at the end of its date (or when the app first saw it, if earlier), but never before it was put in that Fund, nor before the Fund existed. So a charge the owner puts in a Fund after a contribution comes out of that contribution, however old its date, and the Fund's history shows it on the day it was put in.
- A charge from an earlier month never draws from a Fund on its own: the owner chooses, when putting it in, between paying it from the Fund's money now and just labelling it (a sync that puts one in leaves it labelled and asks with a Notice). A just-labelled charge is not part of the Fund's history at all; it counts in Available as ordinary spending of its month. Charges from the current month draw as before. Charges already in a Fund before this choice existed keep drawing.
- Available can be negative (real spending is never blocked by the bank), and the app shows it rather than shrinking funds on its own.
