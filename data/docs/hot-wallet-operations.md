# Hot wallet operations

Owner: Treasury Operations · Version 3.0

## Limits

Hot wallets hold only enough tokens for expected withdrawals. The rest stays in cold storage (multi-signature, 3 of 5 signers).

| Asset | Hot wallet target | Refill trigger | Maximum hot balance |
| --- | --- | --- | --- |
| BTC | 8 BTC | Below 3 BTC | 15 BTC |
| ETH | 120 ETH | Below 40 ETH | 250 ETH |
| USDT | 400,000 | Below 150,000 | 750,000 |
| USDC | 200,000 | Below 75,000 | 400,000 |

## Refill

1. Treasury L1 raises a cold-to-hot transfer request in the custody console.
2. Three of five signers approve, at least one from Finance.
3. Treasury confirms receipt and updates the wallet ledger.

Refills are done during business hours; out-of-hours refills need the on-call Treasury lead.

## Sweeps

When a hot balance is above its maximum at 6 pm SGT, Treasury sweeps the excess to cold storage the same day.

## Stuck or failed withdrawals

- A withdrawal unconfirmed after 2 hours: check the transaction on a block explorer and the gas or fee setting.
- Do not re-broadcast with a new nonce until the original is confirmed dropped. If many withdrawals are stuck on one chain, declare a SEV-2 incident.

## Security

Any unexpected outbound transfer from a hot wallet is a SEV-1 incident: pause withdrawals for that chain immediately and page Security.
