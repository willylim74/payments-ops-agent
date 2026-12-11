# Fiat deposit reconciliation

Owner: Finance Operations · Version 2.2

## Daily process

Every business day by 11 am SGT, Finance Ops matches the previous day's bank statements (DBS and OCBC client-money accounts) against deposits credited in the ledger.

Matching keys, in order: bank reference containing the customer's HDX deposit code, then amount plus sender name plus value date.

## Breaks

| Break type | Action | Owner | Deadline |
| --- | --- | --- | --- |
| Money received, no ledger credit | Find the customer by deposit code or sender name; credit if the sender name matches the KYC name | Finance Ops L1 | 1 business day |
| Ledger credit, no money received | Reverse the credit (status `reversed`) and restrict the customer's withdrawals until settled | Finance Ops L1 with Payments Ops | Same day |
| Sender name does not match KYC name (third-party deposit) | Do not credit; return the funds to the sender within 5 business days | Finance Ops L1 | 5 business days |
| Amount differs | Credit the received amount, notify the customer | Finance Ops L1 | 1 business day |

Third-party deposits are never credited, even if the customer asks.

## Escalation

- Unreconciled total above S$10,000 at end of day: escalate to the Finance Controller.
- Any break older than 3 business days: report in the weekly risk meeting.
- Suspected fraud (for example stolen bank accounts funding deposits): raise an internal suspicion report to Compliance.

## Client money

Customer fiat is held in segregated trust accounts and reconciled daily as required for safeguarding. A safeguarding shortfall of any size is reported to the CFO the same day.
