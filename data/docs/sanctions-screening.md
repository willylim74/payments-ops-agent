# Sanctions and name screening

Owner: Compliance · Version 4.0

## What is screened

- Every customer at onboarding and nightly against updated lists.
- Every fiat withdrawal beneficiary name and every travel-rule beneficiary name at the time of the transfer.

Lists: MAS targeted financial sanctions (including UN Security Council lists), OFAC SDN, UK HMT, EU consolidated list, plus a PEP and adverse media data set.

## Match handling

A fuzzy match score of 80% or higher creates rule TM-07 and holds the payment with reason SANCTIONS_HIT.

1. **Compliance L2 screening analyst** reviews within 4 business hours. Compare date of birth, nationality, address and ID number with the list entry.
2. **False positive**: clear the TM-07 flag with the distinguishing data point (for example "DOB differs: 1984 vs 1961"), whitelist the pair for 12 months, release the payment.
3. **Possible or true match**: do not release. Freeze the account (see account freeze procedure), escalate to the MLRO the same day. A confirmed match to a MAS sanctions list must be reported to MAS and the Suspicious Transaction Reporting Office (STRO) immediately.

## What Payments Ops must not do

- Release, cancel or re-route a payment with an open SANCTIONS_HIT.
- Tell the customer that a sanctions screening match occurred. Use the generic hold template CS-HOLD-01.

## Records

Keep every match decision with the analyst's reasoning and the list version, for 5 years.
