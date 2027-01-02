# Why did a miner's pay change?

From the repository root with Python 3.11 or later, disconnect from the network and run

```sh
python3 examples/why-offline/run.py
```

## A 90-second walkthrough

1. **Look at the change.** On subnet 105, miner 237 went from 2.3 to 22.2 alpha a day, about 9.7 times as much. All miners together still got 2,950 alpha a day. The miner's share rose from 0.0778 % to 0.753 %.
2. **Check it yourself.** The command replays public replies through the same `auditor why` code. Find the owner's row under “Whose scores moved its part”. That account had 89.9 % of the scoring power. Putting just its earlier scores back gives the miner 0.0788 %. This shows the effect of those scores. The chain cannot tell us the reason for them.
3. **Know when to stop.** On subnet 68, UID 14 changed hands. The later hotkey took the place at block 9,836,197, between the payouts. At the bottom, the first UID is null. That hotkey held no place then. Both amounts are zero for this hotkey. The earlier occupant's income does not follow the UID. The tool leaves the score comparison empty.

## Evidence

Recorded on 2027-01-02 UTC from the Finney [public archive](https://archive.chain.opentensor.ai) with version 1.5.0 of this tool.
Each gzip contains JSON triples of RPC method, parameters and unmodified result, once per distinct request.
The runner checks SHA-256 before decoding, blocks Python socket operations and supplies the saved answers at `auditor.why.node`.
The two Markdown reports are followed by selected fields from the second command's `--json` output.

A checksum detects edits to a recording. It does not show that the recording is genuine. With a connection, this command
asks the public archive for every recorded answer once more and compares. On 2 January 2027 all 167 were the same.

```sh
python3 examples/why-offline/run.py --ask-the-chain
```

Or repeat the original queries, or check these hashes with `chain_getBlockHash` at any node that keeps the past.

```sh
python3 -m auditor why 105 237 --from 9839882 --to 9847082
python3 -m auditor why 68 14 --from 9835959 --to 9836319
```

| Subnet | Block | Hash |
| --- | ---: | --- |
| 105 | 9839882 | `0xe02adb465359ac9986b8671e93bbdef8a2b76bb5965d26c33448c7f4db4e409f` |
| 105 | 9847082 | `0x070379d22369c49fda94e4df00c89be3141eee4c35f656a47482ff26dcfec082` |
| 68 | 9835959 | `0xf96c87bcddb3318f36002a5b7e0dfd19e17c65db2ae4445550409294e0b8aebc` |
| 68 | 9836319 | `0x689f4c3cfa389a9f0c10e42c5a2c1d1c54b2a61489d1d6b5727d7088228b02bb` |
