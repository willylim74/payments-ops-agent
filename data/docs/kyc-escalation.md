# KYC mismatch escalation path

Owner: KYC Operations · Applies to: onboarding and existing customers · Version 2.4

## When this applies

Use this procedure when customer data does not match: the name on a bank account differs from the KYC name, the ID document has expired, the selfie check fails, the address proof is older than 3 months, or information given in a call contradicts the file.

## Escalation path

1. **L1 KYC analyst** (first 1 business day). Ask the customer for the missing or corrected document through the in-app document request. Do not accept documents by email or chat. If the mismatch is a simple typo (one or two characters, same date of birth), correct it with a note and a second analyst's check.
2. **L2 KYC lead** (by end of business day 2). Takes over when the customer does not respond within 1 business day, when the documents look altered, or when the mismatch involves name, date of birth or nationality. L2 may restrict the account to "deposits and trading only" while waiting.
3. **Compliance L2** (business day 3 onwards). Takes over when fraud or identity theft is suspected, when the customer is a PEP, or when the mismatch is linked to an open high-severity risk flag. Compliance decides on account freeze, offboarding or an STR.
4. **MLRO** (Money Laundering Reporting Officer). Final decision on exiting the customer relationship and on any STR filing.

## Restrictions while a mismatch is open

- Withdrawals are held with reason KYC_REFRESH_DUE or remain on hold if already held.
- Deposits and trading may continue unless Compliance restricts them.
- New destinations cannot be added.

## Customer communication

Use template KYC-REQ-02. Tell the customer which document is needed and the deadline (14 calendar days). After the deadline, L2 restricts the account and sends KYC-REQ-03.

## Records

Keep the mismatch, the documents requested and received, each decision and who made it, for 5 years after the relationship ends.
