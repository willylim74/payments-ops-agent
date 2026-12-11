# Withdrawal holds and release procedure

Owner: Payments Operations · Applies to: all fiat and digital-token withdrawals · Version 3.2

## Purpose

Harbourfront Digital Exchange (HDX) places a withdrawal on hold when an automated rule or a screening check needs a human decision before funds leave the platform. This procedure explains why holds happen, who reviews them, how fast, and how a hold is released or rejected.

## Automatic hold reasons

Each held withdrawal carries one or more hold reason codes in the `hold_reason` field.

| Code | Trigger | Linked rule | First reviewer |
| --- | --- | --- | --- |
| LARGE_WITHDRAWAL | Withdrawal of S$10,000 or more (any asset, valued in SGD at request time) | TM-01 | Payments Ops L1 |
| NEW_DESTINATION | Destination bank account or wallet added less than 48 hours before the withdrawal | TM-03 | Payments Ops L1 |
| VELOCITY | More than 5 withdrawals, or more than S$20,000 in total, within 24 hours | TM-02 | Payments Ops L1 |
| DORMANT_REACTIVATION | First activity after 180 days or more, and withdrawal above S$5,000 | TM-08 | Payments Ops L1 |
| SANCTIONS_HIT | Customer or beneficiary name matched a sanctions or watch list | TM-07 | Compliance L2 (screening) |
| TRAVEL_RULE_MISSING | Digital-token transfer of S$1,500 or more with incomplete originator or beneficiary data | Travel rule | Payments Ops L1 |
| KYC_REFRESH_DUE | Customer's periodic KYC review is overdue | KYC policy | KYC team |

A withdrawal can carry several codes, for example `LARGE_WITHDRAWAL,NEW_DESTINATION`. The most severe code decides the reviewer: any SANCTIONS_HIT goes to Compliance first.

## Service levels

- L1 review starts within 2 business hours of the hold.
- Holds with only LARGE_WITHDRAWAL are normally released within 4 business hours.
- Holds with a high-severity flag (for example TM-03 or TM-05) must be decided within 1 business day.
- Customers are told within 2 business hours that their withdrawal is under review. Use template CS-HOLD-01. Never tell the customer which rule fired.

## L1 review checklist

1. Open the customer's risk summary and read every open flag on the customer, not only the flag on this withdrawal.
2. Confirm KYC status. If the status is `refresh_due` or `pending`, the hold cannot be released by L1: route to the KYC team (see the KYC escalation procedure).
3. For NEW_DESTINATION: confirm the destination was added by the customer. Call the customer on the phone number on file (not a number given in chat) and confirm the address or account. Record the call reference.
4. For deposits followed by a same-day withdrawal (rule TM-05, rapid in and out): ask for the source of funds and the purpose of the transfer.
5. Check that the withdrawal is consistent with the customer's occupation and declared income band.
6. Decide: release, reject, or escalate. Record the decision and the reason in the case note.

## Release

L1 may release a hold when all of these are true:

- every flag on the withdrawal is low or medium severity, or a high-severity flag has been explained and documented;
- KYC status is `verified`;
- no SANCTIONS_HIT is present.

Withdrawals of S$50,000 or more need a second approver (four-eyes) from Payments Ops L2 before release.

## Escalate to Compliance

Escalate to Compliance L2 instead of releasing when:

- two or more high-severity flags are open on the same customer;
- the customer cannot explain the source of funds;
- the customer refuses a call-back or the phone number on file does not answer after two attempts in one business day;
- any sign of account takeover (new device plus new destination plus password reset within 72 hours).

Compliance decides whether to file a suspicious transaction report (see STR filing procedure). Do not tell the customer that a report is being considered: tipping off is an offence.

## Reject

Reject the withdrawal, and return funds to the customer's HDX balance, when Compliance instructs it or the customer asks to cancel. A rejected withdrawal is never sent to a different destination than the one requested.

## Record keeping

Every hold decision is logged with reviewer, time, reason and call reference. Records are kept for 5 years.
