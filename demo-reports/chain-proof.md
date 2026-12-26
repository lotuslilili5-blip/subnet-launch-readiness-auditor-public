# bittensor 10 and the adapter on bittensor 11, on one chain

bittensor 10.5.0 (Python 3.12.16) against the adapter on bittensor 11.3.16 (Python 3.12.16), on the official local chain (runtime 601).

**Result: THE SAME.** 3,915 comparisons: 3,888 the same, 16 the same error in other words, 11 with a known difference (listed below), 0 different, 0 not compared.

> Made by `python3 examples/chain-proof/run.py --docker`. It shows what these calls do on a small test chain. It does not run the code of any subnet but the example's, and says nothing about calls that `chain-proof.json` does not list.

| Part | What | Compared | Same | Same error, other words | Known difference | Different | Not compared |
|---|---|---|---|---|---|---|---|
| Reads | amounts, keys, wallets, logging, helpers | 468 | 455 | 12 | 1 | 0 | 0 |
| Reads | message headers | 43 | 43 | 0 | 0 | 0 | 0 |
| Reads | chain reads, blocking | 190 | 189 | 0 | 1 | 0 | 0 |
| Reads | metagraph fields, blocking | 244 | 244 | 0 | 0 | 0 | 0 |
| Reads | chain reads, async | 185 | 185 | 0 | 0 | 0 | 0 |
| Reads | metagraph fields, async | 244 | 244 | 0 | 0 | 0 | 0 |
| Reads | chain reads, blocking, subnet with sealed weights | 185 | 184 | 0 | 1 | 0 | 0 |
| Reads | metagraph fields, blocking, subnet with sealed weights | 244 | 244 | 0 | 0 | 0 | 0 |
| Raw reads | every constant | 150 | 150 | 0 | 0 | 0 | 0 |
| Raw reads | every storage item | 580 | 579 | 0 | 1 | 0 | 0 |
| Raw reads | whole blocks | 5 | 5 | 0 | 0 | 0 | 0 |
| Raw reads | every type, 8 random values each | 876 | 871 | 0 | 5 | 0 | 0 |
| Writes | weights, blocking | 27 | 27 | 0 | 0 | 0 | 0 |
| Writes | weights, async | 27 | 27 | 0 | 0 | 0 | 0 |
| Writes | addresses, blocking | 11 | 10 | 0 | 1 | 0 | 0 |
| Writes | addresses, async | 11 | 10 | 0 | 1 | 0 | 0 |
| Writes | commitments, blocking | 11 | 9 | 2 | 0 | 0 | 0 |
| Writes | commitments, async | 11 | 9 | 2 | 0 | 0 | 0 |
| Writes | sealed weights, blocking | 6 | 6 | 0 | 0 | 0 | 0 |
| Writes | sealed weights, async | 6 | 6 | 0 | 0 | 0 | 0 |
| Payments | transfers, blocking | 34 | 34 | 0 | 0 | 0 | 0 |
| Payments | transfers, async | 34 | 34 | 0 | 0 | 0 | 0 |
| Payments | own calls, blocking | 54 | 54 | 0 | 0 | 0 | 0 |
| Payments | own calls, async | 53 | 53 | 0 | 0 | 0 | 0 |
| Payments | grouped client, blocking | 12 | 12 | 0 | 0 | 0 | 0 |
| Payments | grouped client, async | 12 | 12 | 0 | 0 | 0 | 0 |
| Payments | registrations, blocking | 20 | 20 | 0 | 0 | 0 | 0 |
| Payments | registrations, async | 20 | 20 | 0 | 0 | 0 | 0 |
| Subnet | example subnet | 4 | 4 | 0 | 0 | 0 | 0 |
| Messages | servers | 4 | 4 | 0 | 0 | 0 | 0 |
| Messages | client v10, server v10 | 36 | 36 | 0 | 0 | 0 | 0 |
| Messages | client v10, server v11 | 36 | 36 | 0 | 0 | 0 | 0 |
| Messages | client v11, server v10 | 36 | 36 | 0 | 0 | 0 | 0 |
| Messages | client v11, server v11 | 36 | 36 | 0 | 0 | 0 | 0 |

## The example subnet

`examples/v10-subnet` was copied and migrated with one command, `python3 -m auditor migrate apply DIR --adapter --write`. It added the two adapter files and changed these lines:

```diff
# neurons/miner.py
- import bittensor as bt
+ from reverse_subnet import bittensor_v10 as bt
# neurons/validator.py
- import bittensor as bt
+ from reverse_subnet import bittensor_v10 as bt
# requirements.txt
- bittensor==10.5.0
+ bittensor>=11.3.16,<11.4
+ aiohttp>=3.13.4,<4.0
+ fastapi>=0.110.1
+ numpy>=2.0.1,<3.0.0
+ uvicorn>=0.20.0
# reverse_subnet/protocol.py
- import bittensor as bt
+ from reverse_subnet import bittensor_v10 as bt
```

One miner and one validator ran on each SDK, all four in one subnet with a third miner that never answers. Both validators asked every miner. They came to the same scores and left the same weights on the chain, and miners on either SDK answered validators on either SDK.

## Known differences (11)

- `utils.networking.ip_to_int('nope')` (amounts, keys, wallets, logging, helpers): bittensor 10 reads addresses with the netaddr package, which 11.3 does not bring
- `get_ema_tao_inflow(netuid)` (chain reads, blocking): where the chain has no value, bittensor 10.5.0's blocking client fails; its awaiting client returns None, and so does the adapter
- `get_ema_tao_inflow(netuid)` (chain reads, blocking, subnet with sealed weights): where the chain has no value, bittensor 10.5.0's blocking client fails; its awaiting client returns None, and so does the adapter
- `Ethereum.BlockHash` (every storage item): the key is a number of 256 bits, which bittensor 11.3 takes only as a list of four numbers of 64 bits
- `type 331: pallet_subtensor_utility::pallet::Call` (every type, 8 random values each): for a call inside another call, bittensor 10 hashes everything that follows it in the extrinsic as well; 11.3 gives the hash of the call
- `type 332: sequence of node_subtensor_runtime::RuntimeCall` (every type, 8 random values each): for a call inside another call, bittensor 10 hashes everything that follows it in the extrinsic as well; 11.3 gives the hash of the call
- `type 334: pallet_sudo::pallet::Call` (every type, 8 random values each): for a call inside another call, bittensor 10 hashes everything that follows it in the extrinsic as well; 11.3 gives the hash of the call
- `type 335: pallet_multisig::pallet::Call` (every type, 8 random values each): for a call inside another call, bittensor 10 hashes everything that follows it in the extrinsic as well; 11.3 gives the hash of the call
- `type 526: Option` (every type, 8 random values each): for a call inside another call, bittensor 10 hashes everything that follows it in the extrinsic as well; 11.3 gives the hash of the call
- `an address that is none` (addresses, blocking): bittensor 10 reads addresses with the netaddr package, which 11.3 does not bring: ValueError instead of AddrFormatError
- `an address that is none` (addresses, async): bittensor 10 reads addresses with the netaddr package, which 11.3 does not bring: ValueError instead of AddrFormatError

## The same error in other words (16)

The class of the error is the same.

- `Keypair(ss58_address='nope')` (amounts, keys, wallets, logging, helpers)
  - bittensor 10: `Invalid SS58 address: Invalid SS58 prefix byte.`
  - the adapter: `Invalid SS58 address: Length is bad`
- `Keypair(private_key='0x' + '33' * 32)` (amounts, keys, wallets, logging, helpers)
  - bittensor 10: `Secret key should be 64 bytes long.`
  - the adapter: `No SS58 formatted address or public key provided.`
- `Keypair.create_from_uri('nonsense')` (amounts, keys, wallets, logging, helpers)
  - bittensor 10: `Invalid phrase`
  - the adapter: `invalid secret uri`
- `Keypair.create_from_mnemonic('a b')` (amounts, keys, wallets, logging, helpers)
  - bittensor 10: `Invalid phrase`
  - the adapter: `invalid mnemonic`
- `Keypair.create_from_mnemonic(WORDS, 42)` (amounts, keys, wallets, logging, helpers)
  - bittensor 10: `Unsupported crypto type: 42.`
  - the adapter: `unsupported signing scheme`
- `Keypair.create_from_private_key('0x33')` (amounts, keys, wallets, logging, helpers)
  - bittensor 10: `Failed to create SR25519 pair from private key: Invalid seed length`
  - the adapter: `invalid sr25519 private key`
- `alice.private_key` (amounts, keys, wallets, logging, helpers)
  - bittensor 10: `'builtins.Keypair' object has no attribute 'private_key'`
  - the adapter: `'Keypair' object has no attribute 'private_key'`
- `alice.seed_hex` (amounts, keys, wallets, logging, helpers)
  - bittensor 10: `'builtins.Keypair' object has no attribute 'seed_hex'`
  - the adapter: `'Keypair' object has no attribute 'seed_hex'`
- `alice.verify('text', '0xzz')` (amounts, keys, wallets, logging, helpers)
  - bittensor 10: `Invalid hex string: InvalidHexCharacter { c: 'z', index: 0 }`
  - the adapter: `Invalid hex string: non-hexadecimal number found in fromhex() arg at position 0`
- `alice.sign('0xzz')` (amounts, keys, wallets, logging, helpers)
  - bittensor 10: `ConfigurationError: Invalid hex string: Invalid character 'z' at position 0`
  - the adapter: `ConfigurationError: Invalid hex string: non-hexadecimal number found in fromhex() arg at position 0`
- `alice.encrypt(b'x')` (amounts, keys, wallets, logging, helpers)
  - bittensor 10: `Encrypt/decrypt is only supported for ED25519 keypairs.`
  - the adapter: `encrypt/decrypt is only supported for ed25519 keypairs`
- `made('p1', 'set_coldkey', alice, encrypt=False) #278` (amounts, keys, wallets, logging, helpers)
  - bittensor 10: `Generic error: File is not writable: Keyfile at: <tmp>/p1/coldkey is not writable`
  - the adapter: `File is not writable: Keyfile at: <tmp>/p1/coldkey is not writable`
- `129 bytes` (commitments, blocking)
  - bittensor 10: `Subtensor returned: Value 'Raw129' not present in type_mapping of this enum`
  - the adapter: `Subtensor returned: no variant named "Raw129" in type 345`
- `not only ASCII` (commitments, blocking)
  - bittensor 10: `Subtensor returned: Value should be 5 bytes long`
  - the adapter: `Subtensor returned: expected 5 bytes, got 6`
- `129 bytes` (commitments, async)
  - bittensor 10: `Subtensor returned: Value 'Raw129' not present in type_mapping of this enum`
  - the adapter: `Subtensor returned: no variant named "Raw129" in type 345`
- `not only ASCII` (commitments, async)
  - bittensor 10: `Subtensor returned: Value should be 5 bytes long`
  - the adapter: `Subtensor returned: expected 5 bytes, got 6`

## What ran

- chain: `ghcr.io/raofoundation/subtensor-localnet@sha256:4615833058d65418e1cd36bab562669a6d59766c0fc35c7794e40e334d69caaf`
- `bittensor_v10.py`: SHA-256 `b498592730eebc908d6b386d2899eeff6b80ae09e101ee1c65da7c4e3bc2f4a8`
- `bittensor_v10_net.py`: SHA-256 `d05413c0a596ad9ea730e1e319069421a976a1e868e75b4d410cf6437b468ea9`
