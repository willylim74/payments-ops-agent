# AML transaction monitoring rules

Owner: Compliance · Applies to: all customer activity · Version 5.0

## Purpose

HDX runs automated transaction monitoring (TM) rules over every deposit, trade and withdrawal. A rule that fires creates a risk flag on the customer, and some rules also hold the transaction. This document lists the rules, their thresholds and the expected handling.

## Rules

| Rule | Name | Fires when | Severity | Holds payment |
| --- | --- | --- | --- | --- |
| TM-01 | Large withdrawal | A withdrawal is S$10,000 or more | Medium | Yes |
| TM-02 | Velocity | More than 5 withdrawals, or more than S$20,000 withdrawn, within 24 hours | Low | Yes |
| TM-03 | New destination | Withdrawal to a destination added less than 48 hours earlier | High | Yes |
| TM-04 | Structuring | Three or more deposits between S$9,000 and S$9,999 within 7 days | High | No, escalated to Compliance |
| TM-05 | Rapid in and out | A deposit followed by withdrawal of 80% or more of it within 24 hours, with little or no trading purpose | High | Yes, if the withdrawal is still pending |
| TM-06 | High-risk jurisdiction | Destination bank or counterparty VASP in a FATF high-risk jurisdiction | High | Yes |
| TM-07 | Screening hit | Customer or beneficiary name matches a sanctions, PEP or adverse media list | High | Yes |
| TM-08 | Dormant reactivation | First activity after 180 days or more and a withdrawal above S$5,000 | Medium | Yes |

## Flag statuses

- `open`: waiting for review.
- `escalated`: passed to Compliance L2; Payments Ops must not release linked payments.
- `cleared`: reviewed and closed with a documented reason. Cleared flags still count towards the customer's risk history for 12 months.

## Handling by severity

- Low: L1 reviews within 1 business day; may clear with a short note.
- Medium: L1 reviews within 4 business hours when a payment is held; clear only after the checks in the withdrawal holds procedure.
- High: L1 reviews within 1 business day and documents source of funds or a call-back. Two or more open high flags on one customer must be escalated to Compliance L2.

## Combined patterns to watch

- TM-03 plus TM-05 on the same withdrawal (new wallet, same-day deposit and exit) is the classic money-mule and account-takeover pattern. Treat it as high priority even if each flag alone could be explained.
- TM-04 structuring is never cleared by Payments Ops: it always goes to Compliance, which considers an STR.

## Tuning

Compliance reviews rule thresholds every quarter using the alert-to-STR conversion rate. Changes are approved by the MLRO and recorded in the model change log.
