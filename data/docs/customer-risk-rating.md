# Customer risk rating methodology

Owner: Compliance · Version 3.1

## Score and rating

Each customer has a risk score from 0 to 100, recalculated nightly. The score maps to a rating:

| Score | Rating |
| --- | --- |
| 0 to 39 | Low |
| 40 to 69 | Medium |
| 70 to 100 | High |

## Score inputs

| Factor | Weight | Examples |
| --- | --- | --- |
| Customer type and PEP status | 25% | PEP or family member of a PEP adds 30 points before weighting |
| Geography | 15% | Residence or frequent counterparties in higher-risk jurisdictions |
| Product and channel | 15% | Heavy use of on-chain withdrawals to unhosted wallets |
| Activity versus profile | 25% | Volumes far above declared income or occupation |
| Risk-flag history (12 months) | 20% | Open and cleared TM flags; high-severity flags weigh three times medium |

Manual overrides up or down need Compliance L2 approval and a written reason. Overrides expire after 6 months.

## What the rating changes

- KYC review frequency (high every 12 months, medium every 24, low every 36).
- Withdrawal limits: high-risk customers have a daily on-chain withdrawal limit of S$25,000 unless Compliance approves more.
- Monitoring: high-risk customers get a monthly activity review by Compliance L1.

## Using the rating in operations

The rating is a summary, not a decision. When reviewing a hold, read the open flags and recent activity behind the score. A low-risk customer with a new high-severity flag still gets the full high-severity review.
