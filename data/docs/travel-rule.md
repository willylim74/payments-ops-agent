# Travel rule for digital-token transfers

Owner: Payments Operations with Compliance · Version 2.0

## Requirement

For any digital-token transfer of S$1,500 or more, HDX must collect and send originator and beneficiary information, in line with MAS requirements for digital payment token service providers.

Required data:

- Originator: name, HDX account number, and one of address, national ID number or date and place of birth.
- Beneficiary: name and wallet address, plus the receiving VASP when the wallet is hosted.

## Hosted versus unhosted wallets

- **Hosted (another VASP)**: send the data through the travel-rule messaging network before broadcasting the transaction. If the receiving VASP cannot be identified or does not respond within 24 hours, hold the transfer.
- **Unhosted (self-custody)**: the customer must declare that they own the wallet or name the beneficiary, and for transfers of S$1,500 or more prove control of the wallet (signed message or small test transfer) the first time it is used.

## Missing information

If required data is missing, the transfer is held with reason TRAVEL_RULE_MISSING.

1. L1 asks the customer for the missing fields in the app (template TR-REQ-01).
2. If the data arrives within 3 business days and is complete, release.
3. If not, reject the transfer and return the tokens to the customer's balance.
4. Repeated missing data (three times in 90 days) or a PEP customer sending to unhosted wallets: notify Compliance L1 for review.

## Incoming transfers

Incoming transfers without travel-rule data from a VASP are credited only after the data is received or Compliance approves.
