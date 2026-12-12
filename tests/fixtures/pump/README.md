# Pump explorer audit

Reviewed 20 finalized transactions against Solscan on 12 December 2026. The pinned
JSON files are raw `getTransaction` results from the public Solana mainnet RPC. The
[regression manifest](explorer-audit.json) includes exact base units, instruction
positions, and full signatures. CI reads the files offline.

The table records the token and SOL amounts used for the explorer comparison. For
PumpSwap swaps, these are the wallet transfers shown in the explorer. The bonding
curve comparisons use the curve transfer or its SOL balance change for `4t5yDzzz`,
`646xzf9Z`, `8h4AGzG6`, and `1bAYxgQ1`, and the wallet's System Program transfer
for the two v3 buys. Migration rows use the amounts deposited into the new pool.
Wallet transfer fields preserve the observed debits and credits alongside the
program's event amounts, since fees and exact-quote variants can change the figures.

| Solscan transaction | Slot | Activity | Token amount checked | SOL checked |
|---|---:|---|---:|---:|
| [4t5yDzzz](https://solscan.io/tx/4t5yDzzzA9PjweLsics9nQ2v7BiRXa747Y2aikdK2q2arPZC45Cize8Za4ToWBASzRwHnWr1QbaWE5rNVuv4oVRp) | 471593001 | Pump.fun buy | 209,703,036.161609 | 7.287285081 |
| [xPrBynCx](https://solscan.io/tx/xPrBynCxh44WuWS6J2thpfKgPqzNgjJk3FsN5RMVAxgzFq1TzC4PSkCiYpBxjiuVVQyyDvBr3oF14eWuSCB9bnM) | 468265315 | Pump.fun buy | 35,123,281.798997 | 1.2 |
| [5S61DdSi](https://solscan.io/tx/5S61DdSiEoRAvqiZiotT9tgP1PzniBgD7cnt77MgmkhLZKwRot18bYYcefuhBfxzd5pzB2tVrjUWqs64VvbvSQEi) | 475538333 | Pump.fun buy | 6,516,679.994247 | 0.39 |
| [646xzf9Z](https://solscan.io/tx/646xzf9ZRS8FKXVQwk7p9UdFPgtoeF8wgfcBCgNzRd4wUS8xLw69usCWPpLaJWjJKBk7jMX23S8KZcLUdyr6W6uF) | 301705302 | Pump.fun sell | 1,412,544.482667 | 0.047004541 |
| [8h4AGzG6](https://solscan.io/tx/8h4AGzG62nDYDweHGcQ2tEgSRjLQDCNYaxmEe1CgsVxjJnabacCmH2VULm751vXubRzZXKQzaR5T3q3baTQF9yR) | 322045844 | Pump.fun sell | 435,724.4679 | 0.012279599 |
| [1bAYxgQ1](https://solscan.io/tx/1bAYxgQ1pbLXEnnMQ1AwivVQnDprK8dvGdTtdPceqqSd8gez32ujmsTEHdt7CHEV9RJ3SUDK39QRY7zPxqbZDc) | 391251596 | Pump.fun sell | 417,195.298156 | 0.106441931 |
| [1kRvXELT](https://solscan.io/tx/1kRvXELTqbsKeKefSo7i9mCoqyW9oK3hoKaDsexR2fuhitVcEJqJh3YZuXv54iHrfA34RXHDB2JvKMA7MCTDEm) | 447271443 | PumpSwap buy | 700,762.557461 | 0.157651756 |
| [T82T7SQn](https://solscan.io/tx/T82T7SQndCqa8hNXFyEc5BvksBsKktUw4a14AYJSRt82spcftuZP2m42TUSh1kPwVUtyVn5hg7WNFbXhjUdf36M) | 429262593 | PumpSwap buy | 149,068.162609 | 9.9 |
| [59NFz8Sx](https://solscan.io/tx/59NFz8SxRGNE5QXmqrrBvfDUaJbgTbPM8e2roRFpsRhiPf4qFveY9QGCQYXZ11iaBaGJbjvbAj3HT5wxqbQ7CZMD) | 467393003 | PumpSwap buy | 23,238.274989 | 0.022918327 |
| [3CgzUbNJ](https://solscan.io/tx/3CgzUbNJgmUMDat8UjDztKnpEFBYAhR1E7cAmSyqTxVgt94zDC7tHFSpPkPNaJvJ4UvHmbZBigkLb6HP2oDdFMB2) | 405552259 | PumpSwap buy | 12,435.139387 | 0.99 |
| [YwxmmJ5j](https://solscan.io/tx/YwxmmJ5jEYy6TxfsfCtBChiqie67KLGAzhJbaaxbSfwnR984ZjUED5EZSxrkB7ESJRPyzbK3UybzFFW2rmDu1XT) | 430493857 | PumpSwap buy | 60.637727 | 0.073590206 |
| [24pDSk7z](https://solscan.io/tx/24pDSk7zRFo5oKE2sSUWDGmBUCRoJx2bG7bP2JahtHCGQi1kordXuHxfvYdXkLYW266UWmbTr3dfDbHMKTTfD9Dq) | 346069726 | PumpSwap sell | 435,981.295548 | 0.008738112 |
| [4juLGwe3](https://solscan.io/tx/4juLGwe38aszJNLFCrxwFyGcUGc7od4r6hge1cmcjSjPjQJC2JXkhLsgbEBvZi3oBoojEMrmfbdwjN8WpyEFnz7V) | 461519477 | PumpSwap sell | 291,962.247071 | 1.021872293 |
| [1k3EWS7h](https://solscan.io/tx/1k3EWS7hxQG5EL6F2ECFYvXMuvXqKXkMmu8Zxra1kgp5cFb14eBponqJywkq1WbtdQX71QFCLzQ88GyJmuVfnY) | 427223592 | PumpSwap buy | 210.528555398 | 0.046452606 |
| [3BuCh3Y8](https://solscan.io/tx/3BuCh3Y8oQid3jK5DyDhxGgWNwqT9iiXdKf1Jda2vkw48x28mET8WCKn8h6Qp54abBvQNp8BXeBUxWxsUjGCsNUG) | 401530449 | Pump → PumpSwap migration | 206,900,000 | 84.990359642 |
| [3j6Fba8e](https://solscan.io/tx/3j6Fba8eS448BWWbsLUCt9MuC4Tg1Y2iSZ7U7PnqDgmBRNYRQak5hwkCPDhMxdZWpvjWQwqMxEy18os8qSC3s4oV) | 417395215 | Pump → PumpSwap migration | 206,900,000 | 84.990361007 |
| [4NXg3BhM](https://solscan.io/tx/4NXg3BhMk7VHaa5mWkptwSweHXZCuBeFcL5hqonuFmMTNFbu4sRLkp4i81psZFbBkAJCF18Vbm8kpp8KPmGhF1kx) | 442956394 | Pump → PumpSwap migration | 206,900,000 | 0.130811327 |
| [3bvbzXPS](https://solscan.io/tx/3bvbzXPSFpPdYdAxMHSNRucxHPbSEDD31SnWsYCSZtX58JpKYEs4GBoEnrXVWFnqaSmBHePwa3ST4Y1XLw3fyQVE) | 410465003 | Pump → PumpSwap migration | 206,900,000 | 84.99035906 |
| [3Sutan1L](https://solscan.io/tx/3Sutan1LF7aifmXs9MqkDEjU1SZkn4X4o3gP7taX34XHGgmCkoqqyYNkzkFpn2mJ9jKYrsmN3KE9sqqdXw1Unuec) | 369298886 | Pump → PumpSwap migration | 206,900,000 | 84.990360874 |
| [KbTjDfUb](https://solscan.io/tx/KbTjDfUbAGdvz25Yst3CosXQ71mzPMBphDNyqmRCBGiK5pDw9VXCe6bSbBQun9mM2m9nhxygDQy5YcFC9bweGJh) | 376524191 | Pump → PumpSwap migration | 206,900,000 | 84.990359125 |

The DOT fixture includes the preceding curve buy. The joe and DIO fixtures include
PumpSwap buys after migration. Their individual observations are in the manifest.
The extra `migration-v2`, `amm-sell-v2`, and `non-sol-curve` files cover more recent
program variants or out-of-scope input and are outside the 20-transaction audit.

The decoder uses the [Pump IDL](https://github.com/pump-fun/pump-public-docs/blob/e244b35ba70864c029411e81ed1bbd4dee4d2926/idl/pump.json)
and [PumpSwap IDL](https://github.com/pump-fun/pump-public-docs/blob/e244b35ba70864c029411e81ed1bbd4dee4d2926/idl/pump_amm.json)
at revision `e244b35ba70864c029411e81ed1bbd4dee4d2926`.
