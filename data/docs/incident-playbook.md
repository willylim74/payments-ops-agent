# Payments incident playbook

Owner: Payments Operations with Engineering on-call · Version 4.1

## Severity levels

| Severity | Definition | Examples | Response |
| --- | --- | --- | --- |
| SEV-1 | Customers cannot deposit or withdraw at all, or funds may be at risk | Hot wallet compromise, bank rail down for all customers, double payouts | Page on-call and Head of Payments immediately; status page within 15 minutes |
| SEV-2 | A rail or asset is degraded for many customers | FAST withdrawals delayed over 1 hour, one chain's withdrawals stuck | Page on-call; status page within 30 minutes |
| SEV-3 | Limited impact, workaround exists | Single bank's deposits delayed, reconciliation break under S$10,000 | Ticket to the owning team within 1 business hour |

## First 15 minutes (SEV-1 and SEV-2)

1. Declare the incident in #payments-incident with severity, impact and start time.
2. Assign an incident commander (IC) and a communications lead.
3. Pause the affected rail or asset in the admin console if funds could be lost (for example stop on-chain withdrawals for that chain).
4. Post the first status-page update using template INC-STATUS-01.

## During the incident

- IC posts an update every 30 minutes for SEV-1 and every 60 minutes for SEV-2.
- Do not manually re-send payouts until reconciliation confirms the original did not settle. Double payouts are the most common cause of losses during incidents.
- Customer support uses the macro linked in the incident channel; no individual promises on timing.

## Regulatory notification

A SEV-1 that affects critical payment services for more than 1 hour, or any confirmed loss of customer assets, must be reported to MAS within 1 hour of discovery. Compliance owns the notification; the IC supplies facts.

## Closing

1. Confirm all queued payments have settled or been returned, and reconciliation is clean.
2. Refund withdrawal fees for affected customers (see fee schedule).
3. Write a blameless post-incident review within 5 business days, with timeline, root cause and actions with owners.
