# KYC periodic review (refresh)

Owner: KYC Operations · Version 1.8

## Review frequency

Every customer's KYC file is reviewed on a schedule set by their risk rating:

| Risk rating | Review every |
| --- | --- |
| High | 12 months |
| Medium | 24 months |
| Low | 36 months |

PEPs are always rated high and reviewed every 12 months, with senior management sign-off.

## What a review covers

- ID document still valid; re-collect if it expires within 3 months.
- Address proof dated within the last 3 months.
- Occupation, employer and expected annual activity.
- Source of wealth for customers with more than S$200,000 of deposits in the last 12 months.
- Screening re-run against sanctions, PEP and adverse media lists.

## Overdue reviews

When a review date passes, the customer's KYC status changes to `refresh_due` and a KYC-REFRESH flag opens. While the status is `refresh_due`:

- withdrawals above S$1,000 are held with reason KYC_REFRESH_DUE;
- any other hold on the customer cannot be released by Payments Ops L1; it goes to the KYC team;
- the customer receives template KYC-REQ-01 and has 30 days to complete the refresh in the app.

If the refresh is not done in 30 days, the account is restricted to withdrawals to existing verified destinations only after a completed refresh; Compliance may decide to offboard.

## After the review

The analyst updates the risk rating if the facts changed (see customer risk rating), sets the next review date and closes the KYC-REFRESH flag.
