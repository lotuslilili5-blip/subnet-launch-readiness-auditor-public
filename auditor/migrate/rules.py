"""The Bittensor 10 → 11 rule catalogue.

Every dotted reference here is checked against the pinned 10.5.0 and 11.3.16
indexes by ``tests/test_migrate_rules.py``. Tiers: ``A`` automatic rewrite,
``B`` a task with an exact v11 target, ``C`` structural work (scaffold and
tasks), ``U`` uncertain (dynamic access, check by hand).
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    id: str
    tier: str
    title: str
    suggestion: str
    v10_ref: str | None
    v11_ref: str | None  # a dotted 11.3 path, or "removed:<name>"


@dataclass(frozen=True)
class MethodMap:
    v11: str | None  # replacement in blocking code, with {obj} and {args} placeholders
    v11_ref: str | None
    v10_ref: str
    note: str
    suggestion: str | None = None  # what to do when there is nothing to call instead


_LOGGER = (
    "Use a standard library logger (logger = logging.getLogger(__name__)) and pair the "
    "change with the logging-configuration task, so levels that bt.logging setters "
    "switched on still show."
)

RULES: dict[str, Rule] = {
    rule.id: rule
    for rule in (
        Rule(
            "A-LOG-CALL", "A", "bittensor logging call with one message",
            f"logger.<level>(message). {_LOGGER}",
            "bittensor.logging.info", "removed:logging",
        ),
        Rule(
            "A-LOG-LEVEL", "A", "bittensor logging level the standard library lacks",
            f"trace() becomes logger.debug() and success() becomes logger.info(). {_LOGGER}",
            "bittensor.logging.trace", "removed:logging",
        ),
        Rule(
            "A-LOG-IMPORT", "A", "import of bittensor's logging object",
            "Replace it with `import logging` and a module logger: "
            "logger = logging.getLogger(__name__).",
            "bittensor.logging", "removed:logging",
        ),
        Rule(
            "A-BLOCK", "A", "subtensor.get_current_block(): a property now",
            "Read the property instead: subtensor.block.",
            "bittensor.core.subtensor.Subtensor.get_current_block", "bittensor.Subtensor.block",
        ),
        Rule(
            "A-DEP-PIN", "A", "dependency pin that excludes bittensor 11",
            "Pin bittensor>=11.3.16,<11.4 once the code findings are migrated.",
            "bittensor.__version__", "bittensor.__version__",
        ),
        Rule(
            "B-LOG-ARGS", "B", "bittensor logging call with prefix, suffix or extra arguments",
            "bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the "
            "standard library reads extra arguments as %-format values. Build the string "
            "yourself, e.g. logger.info(f\"{prefix} - {message}\").",
            "bittensor.utils.btlogging.loggingmachine.LoggingMachine.info", "removed:logging",
        ),
        Rule(
            "B-LOG-CONFIG", "B", "bittensor logging configuration",
            "Configure the standard library instead: logging.basicConfig(level=...) for your "
            "own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.",
            "bittensor.logging.set_debug", "removed:logging",
        ),
        Rule(
            "B-LOG-SETUP", "B", "standard library logging is not configured where the program starts",
            "Configure logging where the miner and validator start, e.g. logging.basicConfig("
            "level=logging.INFO, format=\"%(asctime)s %(levelname)s %(name)s: %(message)s\"). "
            "The rewritten calls log through the standard library, which shows nothing below "
            "WARNING until it is configured; bittensor 10 showed INFO and DEBUG once switched on.",
            "bittensor.logging", "removed:logging",
        ),
        Rule(
            "B-ASYNC", "B", "AsyncSubtensor and its factories",
            "Use `async with bittensor.Subtensor(network) as client:` or "
            "`client = await bittensor.Subtensor(network)`.",
            "bittensor.AsyncSubtensor", "removed:AsyncSubtensor",
        ),
        Rule(
            "B-SUBTENSOR", "B", "Subtensor method or attribute that 11.3 does not have",
            "Use the 11.3 call named in the finding; reads moved to namespaces such as "
            "subtensor.subnets, subtensor.neurons and subtensor.staking.",
            "bittensor.core.subtensor.Subtensor", "bittensor.Subtensor",
        ),
        Rule(
            "B-METAGRAPH", "B", "Metagraph constructor or attribute that 11.3 does not have",
            "Fetch metagraphs with subtensor.subnets.metagraph(netuid) and read per-neuron "
            "fields from metagraph.neurons.",
            "bittensor.Metagraph", "bittensor.Subtensor.subnets.metagraph",
        ),
        Rule(
            "B-MOVED", "B", "name that moved to a new 11.3 location",
            "Import it from the 11.3 location named in the finding.",
            "bittensor.core", None,
        ),
        Rule(
            "B-WALLET", "B", "bittensor_wallet name that bittensor 11 replaces",
            "bittensor 11.3 has its own wallet code: use bittensor.Wallet, bittensor.wallets, "
            "bittensor.keyfiles and bittensor.sp_core instead of the bittensor_wallet package.",
            "bittensor.Wallet", "bittensor.Wallet",
        ),
        Rule(
            "B-MODULE", "B", "bittensor.core or bittensor.utils module with no 11.3 home",
            "11.3 has no bittensor.core or bittensor.utils packages: use the 11.3 API "
            "for this job or keep a copy of the helper in your own code.",
            "bittensor.utils", None,
        ),
        Rule(
            "B-UNKNOWN", "B", "bittensor name that 11.3 does not define",
            "Find the 11.3 replacement for this name, unless a later 11.3 release added it.",
            None, None,
        ),
        Rule(
            "B-SIGNATURE", "B", "call that 11.3 would reject",
            "Pass only the arguments the 11.3 signature accepts (listed in the finding).",
            None, None,
        ),
        Rule(
            "B-DEP-OPEN", "B", "dependency range that already admits bittensor 11",
            "This range lets an install pick 11.x while the code still uses 10-only API: cap "
            "it below 11 until the migration lands, then pin bittensor>=11.3.16,<11.4.",
            "bittensor.__version__", "bittensor.__version__",
        ),
        Rule(
            "B-DEP-SUPERSEDED", "B", "bittensor-wallet or bittensor-cli requirement that bittensor 11 supersedes",
            "Delete the requirement once nothing needs it. In an existing environment uninstall "
            "first: pip uninstall -y bittensor-cli bittensor-wallet, then pip install -U bittensor.",
            "bittensor.__version__", "bittensor.__version__",
        ),
        Rule(
            "B-DEP-LOCK", "B", "lock file that locks bittensor outside the 11.3 range",
            "Regenerate the lock file once the bittensor pin admits 11.3: uv lock, poetry lock, "
            "pdm lock or pipenv lock. Installs that use the lock keep the old version, or stop, "
            "until it is regenerated.",
            "bittensor.__version__", "bittensor.__version__",
        ),
        Rule(
            "B-DEP-INSTALL", "B", "install command, image or environment that asks for an older bittensor",
            "Ask for \"bittensor>=11.3.16,<11.4\" there too (in quotes: a shell takes > and < for itself), or "
            "install from the dependency file.",
            "bittensor.__version__", "bittensor.__version__",
        ),
        Rule(
            "B-DEP-IMAGE", "B", "Dockerfile that copies the code without the adapter it imports",
            "Copy the adapter's files to the same folder as in the repository.",
            None, None,
        ),
        Rule(
            "C-NEURON", "C", "axon, dendrite or Synapse networking stack",
            "11.3 has no miner/validator networking stack: serve your own HTTP endpoint, "
            "publish it with the ServeAxon intent and authenticate requests with "
            "bittensor.http_auth (sign on the caller, verify on the server).",
            "bittensor.core.axon.Axon", "removed:axon",
        ),
        Rule(
            "C-CONFIG", "C", "bittensor argparse configuration",
            "11.3 does not parse command-line arguments: use argparse (or your own "
            "settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.",
            "bittensor.Config", "removed:Config",
        ),
        Rule(
            "C-MOCK", "C", "MockSubtensor",
            "11.3 has no mock chain: test against a local node instead.",
            "bittensor.MockSubtensor", "removed:MockSubtensor",
        ),
        Rule(
            "U-DYNAMIC", "U", "dynamic access to bittensor",
            "The name is computed at run time; check this use by hand.",
            None, None,
        ),
    )
}

LOG_METHODS = frozenset({"debug", "info", "warning", "error", "exception", "critical"})
LOG_LEVEL_MERGE = {"trace": "debug", "success": "info"}
LOG_STD_KWARGS = frozenset({"exc_info", "stack_info", "stacklevel", "extra"})

NEURON_STACK = frozenset(
    {"axon", "Axon", "dendrite", "Dendrite", "Synapse", "StreamingSynapse", "SubnetsAPI", "Tensor"}
)
ASYNC_SUBTENSOR = frozenset({"AsyncSubtensor", "async_subtensor", "get_async_subtensor"})

# What a task points at instead of each piece of the removed networking stack:
# publishing the endpoint, signing requests, verifying them.
NEURON_TARGETS: dict[str, str | None] = {
    "axon": "bittensor.ServeAxon",
    "Axon": "bittensor.ServeAxon",
    "dendrite": "bittensor.http_auth.sign",
    "Dendrite": "bittensor.http_auth.sign",
    "Synapse": "bittensor.http_auth.verify",
    "StreamingSynapse": "bittensor.http_auth.verify",
    "SubnetsAPI": None,
    "Tensor": None,
}

# What each name in bittensor 11.3's _REMOVED_V10_HINTS becomes. Logging
# calls are classified by their shape; "logging" here is the fallback for
# any other use of the object.
REMOVED_RULES: dict[str, str] = {
    **{name: "B-ASYNC" for name in ASYNC_SUBTENSOR},
    **{name: "C-NEURON" for name in NEURON_STACK},
    "MockSubtensor": "C-MOCK",
    "logging": "B-LOG-CONFIG",
    "trace": "B-LOG-CONFIG",
    "debug": "B-LOG-CONFIG",
    "Config": "C-CONFIG",
    "Keypair": "B-MOVED",
    "Keyfile": "B-MOVED",
}

SUBTENSOR_CTORS = frozenset(
    {
        "bittensor.subtensor",
        "bittensor.Subtensor",
        "bittensor.core.subtensor.Subtensor",
        "bittensor.AsyncSubtensor",
        "bittensor.async_subtensor",
        "bittensor.get_async_subtensor",
        "bittensor.core.async_subtensor.AsyncSubtensor",
        "bittensor.core.async_subtensor.get_async_subtensor",
    }
)
METAGRAPH_CTORS = frozenset(
    {"bittensor.metagraph", "bittensor.Metagraph", "bittensor.core.metagraph.Metagraph"}
)

_V10_SUBTENSOR = "bittensor.core.subtensor.Subtensor."
# The account of private key zero. The chain stores it as the owner of a hotkey nobody owns.
ZERO_ACCOUNT = "5C4hrfjw9DjXZTzV3MwzrrAr9P1MJhSrvWGWqi1eSuyUpnhM"

_KEYPAIR_NOTE = (
    "The class now comes from the bittensor-core package: verify() takes bytes only, the "
    "constructor is Keypair(ss58_address, public_key, crypto_type, ss58_format) with no "
    "private_key or seed_hex (use Keypair.create_from_private_key or create_from_seed), "
    "and crypto_type is read-only. Wallets hand you keypairs (wallet.hotkey)."
)

_EXECUTE = (
    "execute() returns an ExtrinsicResult where 10.x returned an ExtrinsicResponse, and "
    "wait_for_inclusion, wait_for_finalization and period move to execute()."
)
_SLIPPAGE = (
    "Slippage protection is on by default, with rate_tolerance 0.05 (10.x: off unless "
    "asked for, with 0.005)."
)

SUBTENSOR_METHODS: dict[str, MethodMap] = {
    "metagraph": MethodMap(
        "{obj}.subnets.metagraph({args})", "bittensor.Subtensor.subnets.metagraph",
        _V10_SUBTENSOR + "metagraph",
        "Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and "
        "`mechid` are gone and S, I, uids, axons become per-neuron fields.",
    ),
    "get_current_block": MethodMap(
        "{obj}.block", "bittensor.Subtensor.block", _V10_SUBTENSOR + "get_current_block",
        "A property: no call and no arguments.",
    ),
    "set_weights": MethodMap(
        None, "bittensor.SetWeights", _V10_SUBTENSOR + "set_weights",
        "Run the intent on this client: subtensor.execute(bittensor.SetWeights(netuid=netuid, "
        "uids=uids, weights=weights, mechid=mechid), wallet), or pass weights as a "
        "{uid: weight} mapping. wait_for_inclusion, wait_for_finalization and period move to "
        "execute(); it returns an ExtrinsicResult (check .success or call "
        ".raise_for_failure()) instead of (success, message). version_key now defaults to 0, "
        "not the SDK version: pass the subnet's key if it enforces one. "
        "bittensor.set_weights(...) is no drop-in: it connects to its own network argument "
        "(finney by default), not to this client.",
    ),
    "get_uid_for_hotkey_on_subnet": MethodMap(
        "{obj}.neurons.uid({args})", "bittensor.Subtensor.neurons.uid",
        _V10_SUBTENSOR + "get_uid_for_hotkey_on_subnet",
        "Returns None when the hotkey is not registered; block is keyword-only.",
    ),
    "get_commitment": MethodMap(
        None, "bittensor.Subtensor.identity.commitment", _V10_SUBTENSOR + "get_commitment",
        "Takes the hotkey instead of the uid (metagraph.hotkeys[uid]) and returns a "
        "Commitment or None, where 10.x returned the text or an empty string.",
    ),
    "set_commitment": MethodMap(
        None, "bittensor.calls.Commitments.set_commitment", _V10_SUBTENSOR + "set_commitment",
        "11.3 has no one-call wrapper: build bittensor.calls.Commitments.set_commitment"
        "(netuid, info) and send it with subtensor.submit_call(call, wallet).",
    ),
    "set_reveal_commitment": MethodMap(
        None, "bittensor.SetChannelCommitment", _V10_SUBTENSOR + "set_reveal_commitment",
        "The nearest intent is bittensor.SetChannelCommitment(netuid=..., data=..., reveal_round=...). It takes the "
        "drand round itself instead of blocks_until_reveal, the coldkey signs it, and it writes a channel of its "
        "own: who reads bittensor 10's commitment does not find it there.",
    ),
    "query_subtensor": MethodMap(
        None, "bittensor.Subtensor.query", _V10_SUBTENSOR + "query_subtensor",
        "Pass a (pallet, item) pair: subtensor.query((\"SubtensorModule\", name), params, "
        "block=block), or a descriptor from bittensor.storage.",
    ),
    "get_block_hash": MethodMap(
        "{obj}.block_info({args}).hash", "bittensor.Subtensor.block_info",
        _V10_SUBTENSOR + "get_block_hash",
        "block_info returns a BlockInfo whose .hash is the block hash.",
    ),
    "is_hotkey_registered": MethodMap(
        "{obj}.neurons.uid({args}) is not None", "bittensor.Subtensor.neurons.uid",
        _V10_SUBTENSOR + "is_hotkey_registered",
        "With a netuid this is neurons.uid(hotkey, netuid) is not None; without one use "
        "bool(subtensor.neurons.netuids_for_hotkey(hotkey)).",
    ),
    "get_metagraph_info": MethodMap(
        "{obj}.subnets.metagraph({args})", "bittensor.Subtensor.subnets.metagraph",
        _V10_SUBTENSOR + "get_metagraph_info",
        "11.3 returns a Metagraph; mechid and selected_indices have no equivalent.",
    ),
    "sign_and_send_extrinsic": MethodMap(
        None, "bittensor.Subtensor.submit_call", _V10_SUBTENSOR + "sign_and_send_extrinsic",
        "Build calls with bittensor.calls (or subtensor.compose) and send them with "
        "subtensor.submit_call(call, wallet); high-level actions are intents run with "
        "subtensor.execute(intent, wallet).",
    ),
    "substrate": MethodMap(
        None, None, _V10_SUBTENSOR + "substrate",
        "11.3 does not expose the substrate interface: read storage with "
        "subtensor.query(...) or subtensor.query_map(...) and constants with "
        "subtensor.constant(...), and send calls built from bittensor.calls with "
        "subtensor.submit_call(call, wallet).",
    ),
    "chain_endpoint": MethodMap(
        "{obj}.endpoint", "bittensor.Subtensor.endpoint", _V10_SUBTENSOR + "chain_endpoint",
        "The URL the client connects to is now endpoint; network still names the network.",
    ),
    "get_hotkey_owner": MethodMap(
        "{obj}.neurons.hotkey_owner({args})", "bittensor.Subtensor.neurons.hotkey_owner",
        _V10_SUBTENSOR + "get_hotkey_owner",
        f"For a hotkey nobody owns it returns the all-zero account {ZERO_ACCOUNT}, where 10.x "
        "returned None: compare with that address. block is keyword-only.",
    ),
    "does_hotkey_exist": MethodMap(
        "{obj}.neurons.hotkey_owner({args}) != \"" + ZERO_ACCOUNT + "\"",
        "bittensor.Subtensor.neurons.hotkey_owner", _V10_SUBTENSOR + "does_hotkey_exist",
        "10.x compared the owner with the all-zero account the chain stores for a hotkey nobody "
        "owns; hotkey_owner returns that account, not None. block is keyword-only.",
    ),
    "get_delegate_take": MethodMap(
        "{obj}.delegation.delegate_take({args})[\"take\"]",
        "bittensor.Subtensor.delegation.delegate_take", _V10_SUBTENSOR + "get_delegate_take",
        "Returns a dict with the take, its raw value and the allowed range; take is the fraction "
        "10.x returned. block is keyword-only.",
    ),
    "get_mechanism_emission_split": MethodMap(
        None, "bittensor.Subtensor.subnets.mechanism_emission_split",
        _V10_SUBTENSOR + "get_mechanism_emission_split",
        "11.3 returns the chain's raw shares, and an empty list when no split is set; 10.x "
        "returned whole percentages, or None: split = "
        "subtensor.subnets.mechanism_emission_split(netuid), then "
        "[round(share / sum(split) * 100) for share in split] or None.",
    ),
    "get_all_commitments": MethodMap(
        "{hotkey: c.data for hotkey, c in {obj}.subnets.commitments({args}).items()}",
        "bittensor.Subtensor.subnets.commitments", _V10_SUBTENSOR + "get_all_commitments",
        "Returns a record per hotkey whose data is the text 10.x returned. It also lists timelocked "
        "commitments and ones the chain already revealed (see .status), which 10.x did not return.",
    ),
    "get_balance": MethodMap(
        "{obj}.balances.get({args})", "bittensor.Subtensor.balances.get",
        _V10_SUBTENSOR + "get_balance", "Returns the free balance as an 11.3 Balance.",
    ),
    "get_stake": MethodMap(
        "{obj}.staking.get({args})", "bittensor.Subtensor.staking.get",
        _V10_SUBTENSOR + "get_stake", "Same argument order: coldkey, hotkey, netuid.",
    ),
    # the guide's read table (11.3 return types checked against the source)
    "get_subnet_price": MethodMap(
        "{obj}.prices.alpha_price({args})", "bittensor.Subtensor.prices.alpha_price",
        _V10_SUBTENSOR + "get_subnet_price",
        "Returns a dict instead of a Balance: tao_per_alpha is the price as a float and "
        "price_rao the raw value. block is keyword-only.",
    ),
    "get_subnet_prices": MethodMap(
        "{obj}.prices.alpha_prices({args})", "bittensor.Subtensor.prices.alpha_prices",
        _V10_SUBTENSOR + "get_subnet_prices",
        "Returns {netuid: TAO per alpha} as floats instead of Balances. block is keyword-only.",
    ),
    "subnet_exists": MethodMap(
        None, "bittensor.Subtensor.query", _V10_SUBTENSOR + "subnet_exists",
        "10.x read the NetworksAdded storage item; in 11.3 that is "
        "bool(subtensor.query(bittensor.storage.SubtensorModule.NetworksAdded, [netuid])). "
        "subtensor.subnets.subnet(netuid) returns an object for every number: there it is the "
        "state that tells, None for a subnet that does not exist.",
    ),
    "blocks_since_last_update": MethodMap(
        "{obj}.epochs.blocks_since_last_update({args})",
        "bittensor.Subtensor.epochs.blocks_since_last_update",
        _V10_SUBTENSOR + "blocks_since_last_update",
        "Same arguments and result; block is keyword-only.",
    ),
    "recycle": MethodMap(
        "{obj}.subnets.burn({args})", "bittensor.Subtensor.subnets.burn",
        _V10_SUBTENSOR + "recycle", "Returns the registration burn as a Balance.",
    ),
    "get_subnet_hyperparameters": MethodMap(
        "{obj}.subnets.subnet_hyperparameters({args})",
        "bittensor.Subtensor.subnets.subnet_hyperparameters",
        _V10_SUBTENSOR + "get_subnet_hyperparameters",
        "Returns a dict of raw chain values keyed by the chain's hyperparameter names (None "
        "when the subnet does not exist) instead of a SubnetHyperparameters object: read "
        "hp[\"name\"] instead of hp.name and check the names you use. block is keyword-only.",
    ),
    "bonds": MethodMap(
        "{obj}.weights.bonds({args})", "bittensor.Subtensor.weights.bonds",
        _V10_SUBTENSOR + "bonds",
        "Returns {validator_uid: {miner_uid: bond}} scaled to 0..1 instead of a list of "
        "(uid, [(uid, raw u16 bond)]) pairs. block is keyword-only.",
    ),
    "neurons_lite": MethodMap(
        "{obj}.neurons.all({args})", "bittensor.Subtensor.neurons.all",
        _V10_SUBTENSOR + "neurons_lite",
        "Returns Neuron records (uid, hotkey, coldkey, active, validator_permit, "
        "last_update, total_stake) instead of NeuronInfoLite.",
    ),
    "all_subnets": MethodMap(
        "{obj}.subnets.all({args})", "bittensor.Subtensor.subnets.all",
        _V10_SUBTENSOR + "all_subnets",
        "Returns SubnetInfo records (netuid, tempo, burn, neuron_count) instead of "
        "DynamicInfo; alpha prices come from subtensor.prices.alpha_prices().",
    ),
    "get_all_subnets_info": MethodMap(
        "{obj}.subnets.all({args})", "bittensor.Subtensor.subnets.all",
        _V10_SUBTENSOR + "get_all_subnets_info",
        "The 11.3 SubnetInfo has only netuid, tempo, burn and neuron_count.",
    ),
    "get_total_subnets": MethodMap(
        "len({obj}.subnets.all({args}))", "bittensor.Subtensor.subnets.all",
        _V10_SUBTENSOR + "get_total_subnets",
        "11.3 has no count read: count the subnets that subnets.all() lists.",
    ),
    "get_all_subnets_netuid": MethodMap(
        "[s.netuid for s in {obj}.subnets.all({args})]", "bittensor.Subtensor.subnets.all",
        _V10_SUBTENSOR + "get_all_subnets_netuid",
        "11.3 has no netuid list read: take the netuids of the subnets that "
        "subnets.all() lists.",
    ),
    "get_children": MethodMap(
        "{obj}.delegation.children({args})", "bittensor.Subtensor.delegation.children",
        _V10_SUBTENSOR + "get_children",
        "Returns the list of (proportion, child_ss58) pairs itself instead of a (success, "
        "children, error) tuple, with each proportion the raw u64 (divide by 2**64 - 1 for "
        "the fraction 10.x gave); a failed read raises. block is keyword-only.",
    ),
    "get_delegates": MethodMap(
        "{obj}.delegation.delegates({args})", "bittensor.Subtensor.delegation.delegates",
        _V10_SUBTENSOR + "get_delegates",
        "Returns 11.3 DelegateInfo records. block is keyword-only.",
    ),
    "get_block_info": MethodMap(
        "{obj}.block_info({args})", "bittensor.Subtensor.block_info",
        _V10_SUBTENSOR + "get_block_info",
        "Returns a bittensor.BlockInfo: timestamp is a UTC datetime instead of an int, "
        "explorer is now explorer_url, and hash may be None. There is no block_hash "
        "argument: pass the block number.",
    ),
    **{
        name: MethodMap(
            f"{{obj}}.hyperparameters.{name}({{args}})",
            f"bittensor.Subtensor.hyperparameters.{name}", _V10_SUBTENSOR + name,
            "Same value; block is keyword-only.",
        )
        for name in ("difficulty", "immunity_period", "min_allowed_weights", "weights_rate_limit")
    },
    "max_weight_limit": MethodMap(
        "{obj}.hyperparameters.max_weight_limit({args}) / 65535",
        "bittensor.Subtensor.hyperparameters.max_weight_limit",
        _V10_SUBTENSOR + "max_weight_limit",
        "11.3 returns the raw u16 limit (0 to 65535); dividing by 65535 gives the "
        "fraction 10.x returned. block is keyword-only.",
    ),
    "tempo": MethodMap(
        "{obj}.subnets.info({args}).tempo", "bittensor.Subtensor.subnets.info",
        _V10_SUBTENSOR + "tempo",
        "subnets.info returns the subnet's tempo, burn and neuron_count together.",
    ),
    "subnetwork_n": MethodMap(
        "{obj}.subnets.info({args}).neuron_count", "bittensor.Subtensor.subnets.info",
        _V10_SUBTENSOR + "subnetwork_n",
        "subnets.info returns the subnet's tempo, burn and neuron_count together.",
    ),
    "neuron_for_uid": MethodMap(
        None, "bittensor.Metagraph.neuron", _V10_SUBTENSOR + "neuron_for_uid",
        "Read it from the metagraph: subtensor.subnets.metagraph(netuid).neuron(uid), which "
        "raises KeyError for an unknown uid where 10.x returned a null neuron.",
    ),
    "get_neuron_for_pubkey_and_subnet": MethodMap(
        None, "bittensor.Subtensor.neurons.uid",
        _V10_SUBTENSOR + "get_neuron_for_pubkey_and_subnet",
        "11.3 has no single call: uid = subtensor.neurons.uid(hotkey_ss58, netuid) (None "
        "when the hotkey is not registered), then "
        "subtensor.subnets.metagraph(netuid).neuron(uid).",
    ),
    "get_stake_availability_for_coldkeys": MethodMap(
        None, "bittensor.Subtensor.staking.stake_availability_for_coldkey",
        _V10_SUBTENSOR + "get_stake_availability_for_coldkeys",
        "11.3 reads one coldkey per call: "
        "subtensor.staking.stake_availability_for_coldkey(coldkey_ss58, netuids) returns a "
        "list of {netuid, total, locked, available} dicts. Pass the netuids: an empty list "
        "returns no rows.",
    ),
    "initialize": MethodMap(
        None, "bittensor.Subtensor", "bittensor.core.async_subtensor.AsyncSubtensor.initialize",
        "11.3 connects without it: async with bittensor.Subtensor(network) as client:, or "
        "client = await bittensor.Subtensor(network).",
    ),
    # the guide's transaction table: each call becomes an intent run on the same client
    "serve_axon": MethodMap(
        None, "bittensor.ServeAxon", _V10_SUBTENSOR + "serve_axon",
        "subtensor.execute(bittensor.ServeAxon(netuid=netuid, ip=ip, port=port), wallet) "
        "with the axon's external ip and port: there is no Axon argument, and a TLS "
        "certificate goes through bittensor.ServeAxonTls. " + _EXECUTE,
    ),
    "transfer": MethodMap(
        None, "bittensor.Transfer", _V10_SUBTENSOR + "transfer",
        "subtensor.execute(bittensor.Transfer(dest_ss58=destination_ss58, "
        "amount_tao=amount), wallet); transfer_all=True becomes "
        "bittensor.TransferAll(dest_ss58=...). " + _EXECUTE,
    ),
    "add_stake": MethodMap(
        None, "bittensor.AddStake", _V10_SUBTENSOR + "add_stake",
        "subtensor.execute(bittensor.AddStake(hotkey_ss58=hotkey_ss58, netuid=netuid, "
        "amount_tao=amount), wallet). " + _SLIPPAGE + " " + _EXECUTE,
    ),
    "unstake": MethodMap(
        None, "bittensor.RemoveStake", _V10_SUBTENSOR + "unstake",
        "subtensor.execute(bittensor.RemoveStake(hotkey_ss58=hotkey_ss58, netuid=netuid, "
        "amount_alpha=amount), wallet); amount_alpha also takes \"all\". " + _SLIPPAGE + " "
        + _EXECUTE,
    ),
    "unstake_all": MethodMap(
        None, "bittensor.RemoveStake", _V10_SUBTENSOR + "unstake_all",
        "10.x unstake_all(wallet, netuid, hotkey_ss58) emptied one subnet with a 0.005 price "
        "limit. bittensor.UnstakeAll(hotkey_ss58=...) empties every subnet with no price "
        "limit, so to keep the 10.x behaviour run bittensor.RemoveStake(hotkey_ss58="
        "hotkey_ss58, netuid=netuid, amount_alpha=\"all\", rate_tolerance=0.005). " + _EXECUTE,
    ),
    "burned_register": MethodMap(
        None, "bittensor.BurnedRegister", _V10_SUBTENSOR + "burned_register",
        "subtensor.execute(bittensor.BurnedRegister(netuid=netuid), wallet) registers the "
        "wallet's hotkey; pass hotkey_ss58 for another. " + _EXECUTE,
    ),
    "register": MethodMap(
        None, "bittensor.BurnedRegister", _V10_SUBTENSOR + "register",
        "subtensor.execute(bittensor.BurnedRegister(netuid=netuid), wallet) registers by "
        "burn and has no limit_price. " + _EXECUTE,
    ),
    "register_subnet": MethodMap(
        None, "bittensor.RegisterSubnet", _V10_SUBTENSOR + "register_subnet",
        "subtensor.execute(bittensor.RegisterSubnet(), wallet). " + _EXECUTE,
    ),
    "commit_weights": MethodMap(
        None, "bittensor.CommitWeights", _V10_SUBTENSOR + "commit_weights",
        "bittensor.CommitWeights timelock-encrypts the weights and the chain reveals them "
        "itself, so there is no salt and no reveal step: "
        "subtensor.execute(bittensor.CommitWeights(netuid=netuid, uids=uids, "
        "weights=weights), wallet). bittensor.SetWeights picks commit-reveal by itself when "
        "the subnet uses it. " + _EXECUTE,
    ),
    "reveal_weights": MethodMap(
        None, "bittensor.RevealWeights", _V10_SUBTENSOR + "reveal_weights",
        "bittensor.RevealWeights reveals only legacy salt-based commits; the chain reveals "
        "weights committed with bittensor.CommitWeights by itself. " + _EXECUTE,
    ),
    "transfer_stake": MethodMap(
        None, "bittensor.TransferStake", _V10_SUBTENSOR + "transfer_stake",
        "subtensor.execute(bittensor.TransferStake(dest_coldkey_ss58=..., hotkey_ss58=..., "
        "origin_netuid=..., dest_netuid=..., amount_alpha=...), wallet). " + _EXECUTE,
    ),
    "move_stake": MethodMap(
        None, "bittensor.MoveStake", _V10_SUBTENSOR + "move_stake",
        "subtensor.execute(bittensor.MoveStake(origin_hotkey_ss58=..., origin_netuid=..., "
        "dest_hotkey_ss58=..., dest_netuid=..., amount_alpha=...), wallet); amount_alpha "
        "does not take \"all\", so move_all_stake=True needs the staked amount. " + _EXECUTE,
    ),
    "swap_stake": MethodMap(
        None, "bittensor.SwapStake", _V10_SUBTENSOR + "swap_stake",
        "subtensor.execute(bittensor.SwapStake(hotkey_ss58=..., origin_netuid=..., "
        "dest_netuid=..., amount_alpha=...), wallet). " + _SLIPPAGE + " " + _EXECUTE,
    ),
    "is_hotkey_registered_on_subnet": MethodMap(
        "{obj}.neurons.uid({args}) is not None", "bittensor.Subtensor.neurons.uid",
        _V10_SUBTENSOR + "is_hotkey_registered_on_subnet",
        "10.x returned get_uid_for_hotkey_on_subnet(...) is not None; neurons.uid is that "
        "read in 11.3. block is keyword-only.",
    ),
    "is_hotkey_registered_any": MethodMap(
        "bool({obj}.neurons.netuids_for_hotkey({args}))",
        "bittensor.Subtensor.neurons.netuids_for_hotkey",
        _V10_SUBTENSOR + "is_hotkey_registered_any",
        "10.x checked that get_netuids_for_hotkey(...) was not empty. block is keyword-only.",
    ),
    "get_netuids_for_hotkey": MethodMap(
        "{obj}.neurons.netuids_for_hotkey({args})",
        "bittensor.Subtensor.neurons.netuids_for_hotkey",
        _V10_SUBTENSOR + "get_netuids_for_hotkey",
        "Returns the netuids as a sorted list. block is keyword-only.",
    ),
    "get_owned_hotkeys": MethodMap(
        "{obj}.neurons.owned_hotkeys({args})", "bittensor.Subtensor.neurons.owned_hotkeys",
        _V10_SUBTENSOR + "get_owned_hotkeys", "Same result; block is keyword-only.",
    ),
    "get_existential_deposit": MethodMap(
        "{obj}.balances.existential_deposit({args})",
        "bittensor.Subtensor.balances.existential_deposit",
        _V10_SUBTENSOR + "get_existential_deposit",
        "Returns a Balance; 11.3 takes no block argument.",
    ),
    "get_timestamp": MethodMap(
        "{obj}.timestamp({args})", "bittensor.Subtensor.timestamp",
        _V10_SUBTENSOR + "get_timestamp", "Returns the block's UTC datetime, as 10.x did.",
    ),
    "commit_reveal_enabled": MethodMap(
        "{obj}.subnets.commit_reveal_enabled({args})",
        "bittensor.Subtensor.subnets.commit_reveal_enabled",
        _V10_SUBTENSOR + "commit_reveal_enabled", "Same arguments and result.",
    ),
    "get_subnet_burn_cost": MethodMap(
        "{obj}.subnets.subnet_registration_cost({args})",
        "bittensor.Subtensor.subnets.subnet_registration_cost",
        _V10_SUBTENSOR + "get_subnet_burn_cost",
        "Returns the cost to register a new subnet as a Balance. block is keyword-only.",
    ),
    "get_subnet_reveal_period_epochs": MethodMap(
        "{obj}.hyperparameters.reveal_period({args})",
        "bittensor.Subtensor.hyperparameters.reveal_period",
        _V10_SUBTENSOR + "get_subnet_reveal_period_epochs",
        "Both read RevealPeriodEpochs. block is keyword-only.",
    ),
}


def _guide_row(ref: str | None, says: str) -> tuple[str | None, str]:
    return ref, f"The migration guide maps it to {says}."


_S = "bittensor.Subtensor."
# The guide's other table rows, repeated as the guide gives them: each 11.3 target is
# checked to exist, but its arguments and result were not compared with 10.x.
_GUIDE_ROWS: dict[str, tuple[str | None, str]] = {
    "get_balances": _guide_row(_S + "balances.get_many", "subtensor.balances.get_many([...])"),
    "get_stake_info_for_coldkey": _guide_row(
        _S + "staking.stake_for_coldkey",
        "subtensor.staking.stake_for_coldkey(coldkey_ss58=...), which returns StakePosition "
        "records",
    ),
    "get_stake_info_for_coldkeys": _guide_row(
        _S + "staking.stake_for_coldkeys", "subtensor.staking.stake_for_coldkeys(coldkey_ss58s=[...])"
    ),
    "get_stake_for_coldkey_and_hotkey": _guide_row(
        _S + "staking.stake",
        "subtensor.staking.stake(...) per netuid, or a filter of subtensor.staking.stake_for_coldkey",
    ),
    "get_staking_hotkeys": _guide_row(
        _S + "staking.staking_hotkeys", "subtensor.staking.staking_hotkeys(coldkey_ss58=...)"
    ),
    "get_auto_stakes": _guide_row(
        _S + "staking.auto_stake_all", "subtensor.staking.auto_stake_all(coldkey_ss58=...)"
    ),
    **{
        name: _guide_row(_S + "prices.quote_stake", "subtensor.prices.quote_stake(netuid=..., amount_tao=...)")
        for name in ("sim_swap", "get_stake_add_fee")
    },
    **{
        name: _guide_row(
            _S + "prices.quote_unstake", "subtensor.prices.quote_unstake(netuid=..., amount_alpha=...)"
        )
        for name in ("get_unstake_fee", "get_stake_movement_fee")
    },
    **{
        name: _guide_row(_S + "plan", "the fee of the plan: subtensor.plan(intent, wallet).fee")
        for name in ("get_transfer_fee", "get_extrinsic_fee")
    },
    **{
        name: _guide_row(_S + "locks.coldkey_lock", "subtensor.locks.coldkey_lock(coldkey_ss58=..., netuid=...)")
        for name in ("get_stake_lock", "get_coldkey_lock")
    },
    "get_stake_locks": _guide_row(
        _S + "locks.locks_for_coldkey", "subtensor.locks.locks_for_coldkey(coldkey_ss58=...)"
    ),
    "get_hotkey_conviction": _guide_row(_S + "locks.hotkey_conviction", "subtensor.locks.hotkey_conviction(...)"),
    "get_most_convicted_hotkey_on_subnet": _guide_row(
        _S + "locks.most_convicted_hotkey", "subtensor.locks.most_convicted_hotkey(netuid=...)"
    ),
    **{
        name: _guide_row(_S + "subnets.info", "subtensor.subnets.info(netuid)")
        for name in ("subnet", "get_subnet_info")
    },
    **{
        name: _guide_row(_S + f"epochs.{target}", f"subtensor.epochs.{target}(netuid=...)")
        for name, target in (
            ("blocks_since_last_step", "blocks_since_last_step"),
            ("blocks_until_next_epoch", "blocks_until_next_epoch"),
            ("get_next_epoch_start_block", "next_epoch_start_block"),
        )
    },
    "is_subnet_active": _guide_row(
        _S + "epochs.epoch_status",
        "subtensor.epochs.epoch_status(netuid=...) or subtensor.subnets.subnet_start_schedule(netuid=...)",
    ),
    "get_mechanism_count": _guide_row(_S + "subnets.mechanism_count", "subtensor.subnets.mechanism_count(...)"),
    "get_timelocked_weight_commits": _guide_row(
        _S + "weights.timelocked_weight_commits",
        "subtensor.weights.timelocked_weight_commits(netuid=..., mechid=0)",
    ),
    **{
        name: _guide_row(_S + f"delegation.{target}", f"subtensor.delegation.{target}(...)")
        for name, target in (
            ("get_delegate_by_hotkey", "delegate"),
            ("is_hotkey_delegate", "is_delegate"),
            ("get_delegated", "delegated"),
            ("get_children_pending", "pending_children"),
            ("get_parents", "parents"),
        )
    },
    "get_delegate_identities": _guide_row(
        _S + "identity.hotkey_identities", "subtensor.identity.hotkey_identities(hotkey_ss58s=[...])"
    ),
    "query_identity": _guide_row(_S + "identity.identity", "subtensor.identity.identity(coldkey_ss58=...)"),
    "get_commitment_metadata": _guide_row(
        _S + "identity.commitment", "subtensor.identity.commitment(netuid=..., hotkey_ss58=...)"
    ),
    **{
        name: _guide_row(
            _S + "identity.revealed_commitment",
            "subtensor.identity.revealed_commitment(netuid=..., hotkey_ss58=...)",
        )
        for name in ("get_revealed_commitment", "get_revealed_commitment_by_hotkey")
    },
    "get_neuron_certificate": (
        _S + "query",
        "The migration guide gives no named read for it: query the storage with subtensor.query(...).",
    ),
    "tx_rate_limit": _guide_row(_S + "chain.tx_rate_limit", "subtensor.chain.tx_rate_limit()"),
    "last_drand_round": _guide_row("bittensor.timelock.current_round", "bittensor.timelock.current_round()"),
    "get_proxies_for_real_account": _guide_row(_S + "balances.proxies", "subtensor.balances.proxies(coldkey_ss58=...)"),
    "get_coldkey_swap_announcement": _guide_row(
        _S + "balances.coldkey_swap_announcement",
        "subtensor.balances.coldkey_swap_announcement(coldkey_ss58=...)",
    ),
    **{
        name: _guide_row(_S + f"leasing.{target}", f"subtensor.leasing.{target}(...)")
        for name, target in (
            ("get_crowdloans", "crowdloans"),
            ("get_crowdloan_by_id", "crowdloan"),
            ("get_crowdloan_contributions", "crowdloan_contributors"),
        )
    },
    "get_mev_shield_next_key": _guide_row(_S + "chain.mev_shield_next_key", "subtensor.chain.mev_shield_next_key()"),
    **{
        name: _guide_row(
            _S + "staking.root_basket_owed",
            "subtensor.staking.root_basket_owed(coldkey_ss58=...) and the other root basket reads",
        )
        for name in (
            "get_root_claimable_rate", "get_root_claimable_stake", "get_root_claimed",
            "get_root_claimable_all_rates",
        )
    },
    **{
        name: (None, "The migration guide lists it as removed: root claim types were retired "
               "on chain in runtime v441, and claims are always TAO to root stake.")
        for name in ("get_root_claim_type", "set_root_claim_type")
    },
    **{
        name: (None, "The migration guide lists it as removed: the liquidity feature was "
               "retired on chain.")
        for name in (
            "get_liquidity_list", "add_liquidity", "modify_liquidity", "remove_liquidity",
            "toggle_user_liquidity",
        )
    },
    "query_module": _guide_row(_S + "query", "subtensor.query((module, name), params, block=block)"),
    "query_map_subtensor": _guide_row(
        _S + "query_map", "subtensor.query_map((\"SubtensorModule\", name), params, block=block)"
    ),
    "query_constant": _guide_row(_S + "constant", "subtensor.constant(...) with a bittensor.constants item"),
    **{
        name: _guide_row(_S + "runtime", "subtensor.runtime(...) with a bittensor.runtime_api method")
        for name in ("query_runtime_api", "state_call")
    },
    **{
        name: _guide_row("bittensor.Batch", "bittensor.Batch(intents=[...]) run with subtensor.execute")
        for name in ("add_stake_multiple", "unstake_multiple")
    },
    "proxy": _guide_row(_S + "execute", "subtensor.execute(intent, wallet, proxy_for=real_ss58)"),
    "mev_submit_encrypted": _guide_row(
        _S + "submit_shielded",
        "subtensor.submit_shielded(intent, wallet), or the default shielding on stake intents",
    ),
    "compose_call": _guide_row(
        _S + "submit_call",
        "a call from bittensor.calls sent with subtensor.submit_call(call, wallet, signer=...)",
    ),
    "set_delegate_take": _guide_row(
        "bittensor.SetTake",
        "bittensor.SetTake(take=...) run with subtensor.execute: a float is the 0-1 take and "
        "a plain integer the raw u16",
    ),
    "set_children": _guide_row(
        "bittensor.SetChildren",
        "bittensor.SetChildren(netuid=..., children=[...]) run with subtensor.execute: float "
        "proportions are 0-1 and a plain integer is the raw u64 share",
    ),
    "set_subnet_identity": _guide_row(
        "bittensor.SetSubnetIdentity",
        "bittensor.SetSubnetIdentity(netuid=..., subnet_name=..., ...) with flattened fields, "
        "run with subtensor.execute",
    ),
    "announce_coldkey_swap": _guide_row(
        "bittensor.SwapColdkey",
        "bittensor.SwapColdkey(new_coldkey_ss58=...) run with subtensor.execute, which swaps "
        "at once: the chain no longer takes new announcements",
    ),
    "claim_root": _guide_row(
        "bittensor.ClaimRootWithHotkey",
        "bittensor.ClaimRootWithHotkey(hotkey_ss58=...) run with subtensor.execute; "
        "bittensor.ClaimRoot still decodes but ignores its subnets",
    ),
    **{
        name: _guide_row(f"bittensor.{intent}", f"the intent bittensor.{intent} run with subtensor.execute")
        for name, intent in (
            ("set_auto_stake", "SetAutoStake"),
            ("lock_stake", "LockStake"),
            ("move_lock", "MoveLock"),
            ("set_perpetual_lock", "SetPerpetualLock"),
            ("root_register", "RootRegister"),
            ("start_call", "StartCall"),
            ("add_proxy", "AddProxy"),
            ("remove_proxy", "RemoveProxy"),
            ("remove_proxies", "RemoveProxies"),
            ("create_pure_proxy", "CreatePureProxy"),
            ("kill_pure_proxy", "KillPureProxy"),
            ("swap_coldkey_announced", "SwapColdkeyAnnounced"),
            ("dispute_coldkey_swap", "DisputeColdkeySwap"),
            ("clear_coldkey_swap_announcement", "ClearColdkeySwapAnnouncement"),
            ("create_crowdloan", "CreateCrowdloan"),
            ("contribute_crowdloan", "ContributeCrowdloan"),
            ("dissolve_crowdloan", "DissolveCrowdloan"),
            ("finalize_crowdloan", "FinalizeCrowdloan"),
            ("refund_crowdloan", "RefundCrowdloan"),
            ("withdraw_crowdloan", "WithdrawCrowdloan"),
            ("update_cap_crowdloan", "UpdateCrowdloanCap"),
            ("update_end_crowdloan", "UpdateCrowdloanEnd"),
            ("update_min_contribution_crowdloan", "UpdateCrowdloanMinContribution"),
        )
    },
}
GUIDE_ONLY_METHODS = frozenset(_GUIDE_ROWS)
_RETIRED = "Remove the call: the chain no longer has this feature."
SUBTENSOR_METHODS.update(
    {
        name: MethodMap(None, ref, _V10_SUBTENSOR + name, note, None if ref else _RETIRED)
        for name, (ref, note) in _GUIDE_ROWS.items()
    }
)


# Members that 10.5.0 and 11.3 both have, with another meaning in 11.3. Only a call
# written for 10.x is reported: a call of a member that 11.3 makes a namespace, a call
# whose arguments do not bind to the 11.3 signature, or a string as the first argument
# where 11.3 takes a storage item.
CHANGED_MEMBERS: dict[str, MethodMap] = {
    "neurons": MethodMap(
        "{obj}.neurons.all({args}, lite=False)", "bittensor.Subtensor.neurons.all",
        _V10_SUBTENSOR + "neurons",
        "it is a namespace of neuron reads, not a method. subtensor.neurons.all(netuid, "
        "lite=False) lists the neurons as Neuron records (uid, hotkey, coldkey, active, "
        "validator_permit, last_update, total_stake), with the weights and bonds only in "
        ".raw; lite=True, the default, leaves them out.",
    ),
    "weights": MethodMap(
        "{obj}.weights.weights({args})", "bittensor.Subtensor.weights.weights",
        _V10_SUBTENSOR + "weights",
        "it is a namespace of weight reads, not a method. subtensor.weights.weights(netuid, "
        "mechid) returns {validator_uid: {miner_uid: weight}} with each row normalized to sum "
        "to 1, instead of a list of (uid, [(uid, raw u16 weight)]) pairs.",
    ),
    "query_map": MethodMap(
        None, "bittensor.Subtensor.query_map", _V10_SUBTENSOR + "query_map",
        "it takes the storage item as one (pallet, item) pair or a bittensor.storage "
        "descriptor instead of module and name: subtensor.query_map((\"SubtensorModule\", "
        "name), params, block=block). block is keyword-only, and it returns a list of "
        "decoded (key, value) pairs instead of a QueryMapResult.",
    ),
}


def _per_neuron(field: str) -> str:
    return f"[n.{field} for n in {{obj}}.neurons]"


_NO_PERSISTENCE = "no 11.3 equivalent: store the fields you need yourself"

METAGRAPH_ATTRS: dict[str, str] = {
    **{name: _per_neuron("total_stake") for name in ("S", "stake", "total_stake")},
    **{name: _per_neuron("alpha_stake") for name in ("AS", "alpha_stake")},
    **{name: _per_neuron("tao_stake") for name in ("TS", "tao_stake")},
    **{name: _per_neuron("incentive") for name in ("I", "incentive")},
    **{name: _per_neuron("emission") for name in ("E", "emission")},
    **{name: _per_neuron("consensus") for name in ("C", "consensus")},
    **{name: _per_neuron("dividends") for name in ("D", "dividends")},
    **{
        name: "[v / 65535 for v in subtensor.query(bittensor.storage.SubtensorModule.ValidatorTrust, "
        "[{obj}.netuid], block={obj}.block)] (the 11.3 metagraph leaves it out)"
        for name in ("Tv", "validator_trust")
    },
    "ranks": _per_neuron("rank"),
    "trust": _per_neuron("trust"),
    "active": _per_neuron("active"),
    "last_update": _per_neuron("last_update"),
    "validator_permit": _per_neuron("validator_permit"),
    "pruning_score": _per_neuron("pruning_score"),
    "block_at_registration": _per_neuron("block_at_registration"),
    "uids": _per_neuron("uid"),
    "axons": _per_neuron("axon"),
    "addresses": _per_neuron("axon") + " (format host:port yourself)",
    "n": "{obj}.num_uids",
    **{name: "subtensor.weights.weights({obj}.netuid)" for name in ("W", "weights")},
    **{name: "subtensor.weights.bonds({obj}.netuid)" for name in ("B", "bonds")},
    "sync": "{obj} = subtensor.subnets.metagraph({obj}.netuid)",
    **{name: _NO_PERSISTENCE for name in ("save", "load", "load_from_path", "state_dict")},
    "network": "the network belongs to the client: subtensor.network",
    "subtensor": "keep your own bittensor.Subtensor client",
}

_NEURON_FIELD = re.compile(r"\[n\.(\w+) for n in \{obj\}\.neurons\]")

# The 11.3 name each METAGRAPH_ATTRS replacement reads.
METAGRAPH_REFS: dict[str, str] = {
    **{
        name: f"bittensor.MetagraphNeuron.{match.group(1)}"
        for name, text in METAGRAPH_ATTRS.items()
        if (match := _NEURON_FIELD.match(text))
    },
    "n": "bittensor.Metagraph.num_uids",
    **{name: "bittensor.Subtensor.weights.weights" for name in ("W", "weights")},
    **{name: "bittensor.Subtensor.weights.bonds" for name in ("B", "bonds")},
    **{name: "bittensor.storage.SubtensorModule.ValidatorTrust" for name in ("Tv", "validator_trust")},
    "sync": "bittensor.Subtensor.subnets.metagraph",
    "network": "bittensor.Subtensor.network",
    "subtensor": "bittensor.Subtensor",
}

MOVED_SYMBOLS: dict[str, tuple[str, str]] = {
    "bittensor.core.subtensor.Subtensor": (
        "bittensor.Subtensor",
        "Blocking by default; await it or use `async with` for the async client.",
    ),
    "bittensor.core.metagraph.Metagraph": (
        "bittensor.Metagraph",
        "An 11.3 Metagraph is a snapshot from subtensor.subnets.metagraph(netuid).",
    ),
    "bittensor.utils.balance.Balance": (
        "bittensor.Balance",
        "Mixing TAO and alpha amounts raises bittensor.UnitMismatchError.",
    ),
    "bittensor.utils.balance.tao": ("bittensor.tao", ""),
    "bittensor.utils.balance.rao": ("bittensor.rao", ""),
    "bittensor.core.chain_data.NeuronInfo": (
        "bittensor.Neuron", "Field names differ; check each field you read.",
    ),
    "bittensor.core.chain_data.NeuronInfoLite": (
        "bittensor.Neuron",
        "subtensor.neurons.all(netuid) lists them without weights and bonds. Field names differ; "
        "check each field you read.",
    ),
    "bittensor.core.chain_data.SubnetInfo": (
        "bittensor.SubnetInfo", "Field names differ; check each field you read.",
    ),
    "bittensor.core.chain_data.StakeInfo": (
        "bittensor.StakePosition",
        "hotkey_ss58 and coldkey_ss58 are now hotkey and coldkey; emission, drain and locked are gone.",
    ),
    "bittensor.core.chain_data.DelegateInfoLite": (
        "bittensor.DelegateInfo", "delegate_ss58 and owner_ss58 are now hotkey and owner.",
    ),
    "bittensor.core.errors.ChainError": ("bittensor.ChainError", ""),
    "bittensor.core.errors.ChainConnectionError": (
        "bittensor.RpcConnectionError", "It derives from bittensor.BittensorError, no longer from ChainError.",
    ),
    "bittensor.core.errors.BalanceUnitMismatchError": (
        "bittensor.UnitMismatchError",
        "It subclasses TypeError, which 11.3 raises where 10.x raised BalanceTypeError.",
    ),
    "bittensor.core.types.ExtrinsicResponse": (
        "bittensor.ExtrinsicResult",
        "success, message and data keep their names; extrinsic_fee is now fee, "
        "extrinsic_receipt gives way to block_hash, extrinsic_id and events, as_dict is now "
        "to_dict, and error is a bittensor.ChainError whose .code is a bittensor.ErrorCode. "
        "Instead of raise_error=True, call result.raise_for_failure().",
    ),
    "bittensor.core.types.BlockInfo": (
        "bittensor.BlockInfo",
        "timestamp is a UTC datetime instead of an int, explorer is now explorer_url, and "
        "hash may be None.",
    ),
    "bittensor.Keypair": ("bittensor.sp_core.Keypair", _KEYPAIR_NOTE),
    "bittensor.Keyfile": ("bittensor.keyfiles.Keyfile", ""),
    "bittensor.KeyFileError": (
        "bittensor.sp_core.KeyfileError",
        "A bittensor-core class. 11.3 raises its subclass WrongPasswordError for a wrong password, and "
        "FileNotFoundError or PermissionError for a missing or unreadable keyfile.",
    ),
    **{
        f"bittensor.{name}": (f"bittensor.sp_core.{new or name}", f"A bittensor-core function{difference}.")
        for name, new, difference in (
            ("decrypt_keyfile_data", "", "; it takes no password_env_var"),
            ("encrypt_keyfile_data", "", "; it needs the password and does not ask for it"),
            ("get_coldkey_password_from_environment", "get_password_from_environment", ""),
            ("deserialize_keypair_from_keyfile_data", "", ""),
            ("serialized_keypair_to_keyfile_data", "", ""),
            ("keyfile_data_encryption_method", "", ""),
            ("keyfile_data_is_encrypted", "", ""),
            ("keyfile_data_is_encrypted_ansible", "", ""),
            ("keyfile_data_is_encrypted_legacy", "", ""),
            ("keyfile_data_is_encrypted_nacl", "", ""),
        )
    },
    "bittensor.utils.ss58_address_to_bytes": (
        "bittensor.sp_core.ss58_decode",
        "A bittensor-core function; it also takes the addresses of other networks, which 10.x refused.",
    ),
    "bittensor.utils.determine_chain_endpoint_and_network": (
        "bittensor.settings.resolve_endpoint",
        "It raises ValueError for a name it does not know, where 10.x returned (\"unknown\", name).",
    ),
    "bittensor.core.settings.BLOCKTIME": ("bittensor.settings.BLOCKTIME", "A float, 12.0."),
    "bittensor.core.settings.DEFAULT_NETWORK": ("bittensor.settings.DEFAULT_NETWORK", ""),
    "bittensor.core.settings.DEFAULT_PERIOD": ("bittensor.settings.DEFAULT_ERA_PERIOD", ""),
}


def _chain_error(name: str, code: str) -> tuple[str, str]:
    return (
        f"bittensor.ErrorCode.{code}",
        f'A failed transaction is reported in its ExtrinsicResult: result.error.name is "{name}" and '
        f"result.error.code is bittensor.ErrorCode.{code}.",
    )


_NETWORK_ERROR = (
    "bittensor.http_auth.AuthError",
    "It belongs to the Axon and Dendrite, which 11.3 does not have: your HTTP server and client have errors of "
    "their own, and bittensor.http_auth.verify raises a bittensor.http_auth.AuthError for a request it refuses.",
)
_KEYFILE_PROMPT = (
    "bittensor.keyfiles.resolve_key_password",
    "bittensor.keyfiles.resolve_key_password(confirm=True) asks for a new password twice; it takes any that is "
    "not empty.",
)
_LOG_LEVEL = "logging.getLogger('bittensor').setLevel(...) sets the level of the SDK's logs."

# Names of bittensor 10 for which 11.3 has no new name, but something else that does the job: where that is
# (or None), and how to use it. A name is looked up by what it stands for, so each path to it gets this.
NAME_ADVICE: dict[str, tuple[str | None, str]] = {
    "bittensor.AxonInfo": (
        "bittensor.MetagraphNeuron.axon",
        "Each neuron of subtensor.subnets.metagraph(netuid) has the address it serves in .axon (\"ip:port\", or "
        "None), next to .hotkey and .coldkey; the chain's whole record is in the metagraph's .raw[\"axons\"].",
    ),
    "bittensor.PrometheusInfo": (
        "bittensor.storage.SubtensorModule.Prometheus",
        "subtensor.query(bittensor.storage.SubtensorModule.Prometheus, [netuid, hotkey_ss58]) reads the record, "
        "and the intent bittensor.ServePrometheus publishes it.",
    ),
    "bittensor.IPInfo": (
        "bittensor.ServeAxon",
        "11.3 has no such record: bittensor.ServeAxon takes ip, port and protocol and packs them for the chain.",
    ),
    "bittensor.DynamicInfo": (
        "bittensor.Subtensor.subnets.metagraph",
        "11.3 splits it up. subtensor.subnets.metagraph(netuid) has the subnet's name, symbol, price, moving_price, "
        "tempo, identity and owner keys, and the pool in .raw; subtensor.prices.alpha_prices() gives every "
        "subnet's price, and subtensor.prices.quote_stake(netuid, amount_tao) what a trade costs.",
    ),
    "bittensor.MetagraphInfoParams": (
        "bittensor.Subtensor.subnets.subnet_hyperparameters",
        "subtensor.subnets.subnet_hyperparameters(netuid) returns them as a dict of raw chain values.",
    ),
    "bittensor.SubnetHyperparameters": (
        "bittensor.Subtensor.subnets.subnet_hyperparameters",
        "subtensor.subnets.subnet_hyperparameters(netuid) returns a dict of raw chain values, or None when the "
        "subnet does not exist: read hp[\"tempo\"] instead of hp.tempo.",
    ),
    "bittensor.SubnetIdentity": (
        "bittensor.Subtensor.subnets.subnet_identity",
        "subtensor.subnets.subnet_identity(netuid) returns a dict or None, and the intent "
        "bittensor.SetSubnetIdentity writes it.",
    ),
    "bittensor.ChainIdentity": (
        "bittensor.Subtensor.identity.identity",
        "subtensor.identity.identity(coldkey_ss58) returns a dict or None, and the intent bittensor.SetIdentity "
        "writes it.",
    ),
    "bittensor.SubnetState": (
        "bittensor.Subtensor.subnets.metagraph",
        "The neurons of subtensor.subnets.metagraph(netuid) have these values. subtensor.subnets.state(netuid) is "
        "something else in 11.3: whether the subnet is registered, started or dissolving.",
    ),
    "bittensor.WeightCommitInfo": (
        "bittensor.Subtensor.weights.timelocked_weight_commits",
        "subtensor.weights.timelocked_weight_commits(netuid) returns {epoch: [commit, ...]}; each commit is a dict "
        "with hotkey, commit_block, reveal_round, reveals_at and ciphertext.",
    ),
    **{
        f"bittensor.{name}": (
            "bittensor.Subtensor.balances.coldkey_swap_announcement",
            "subtensor.balances.coldkey_swap_announcement(coldkey_ss58) returns the state of a swap, its dispute "
            "included, as a dict, or None.",
        )
        for name in ("ColdkeySwapDisputeInfo", "ScheduledColdkeySwapInfo")
    },
    **{
        f"bittensor.{name}": (None, "11.3 has no reads of senate votes: keep a copy if you still need the record.")
        for name in ("ProposalVoteData", "ProposalCallData")
    },
    "bittensor.ProxyInfo": (
        "bittensor.Subtensor.balances.proxies",
        "subtensor.balances.proxies(coldkey_ss58) returns {\"proxies\": [...], \"deposit\": ...}; each proxy is a dict "
        "with delegate, proxy_type and delay.",
    ),
    "bittensor.ProxyAnnouncementInfo": (
        "bittensor.Subtensor.balances.proxy_announcements",
        "subtensor.balances.proxy_announcements(delegate_ss58) returns {\"announcements\": [...], \"deposit\": ...}; "
        "each announcement is a dict with real, call_hash and height.",
    ),
    "bittensor.ProxyConstants": (
        "bittensor.constants.Proxy",
        "Read the ones you need: subtensor.constant(bittensor.constants.Proxy.MaxProxies).",
    ),
    "bittensor.ProxyType": (
        "bittensor.AddProxy",
        "11.3 names the types with plain strings: bittensor.AddProxy(delegate_ss58=..., proxy_type=\"Staking\").",
    ),
    "bittensor.ProxyTypeInfo": (
        "bittensor.runtime_api.ProxyFilterRuntimeApi.get_proxy_types",
        "subtensor.runtime(bittensor.runtime_api.ProxyFilterRuntimeApi.get_proxy_types) returns them as dicts.",
    ),
    "bittensor.ProxyFilterInfo": (
        "bittensor.runtime_api.ProxyFilterRuntimeApi.get_proxy_filters",
        "subtensor.runtime(bittensor.runtime_api.ProxyFilterRuntimeApi.get_proxy_filters, ...) returns them as dicts.",
    ),
    "bittensor.SubtensorApi": (
        "bittensor.Subtensor",
        "11.3's own bittensor.Subtensor groups its calls (subtensor.neurons, subtensor.staking, subtensor.subnets "
        "and so on), with other names than 10.x: look each one up.",
    ),
    "bittensor.TerminalInfo": (
        "bittensor.http_auth.Caller",
        "bittensor.http_auth.verify returns a Caller with the sender's hotkey in hotkey_ss58; address, status and "
        "timing are those of your HTTP server and client.",
    ),
    "bittensor.PriorityThreadPoolExecutor": (
        None,
        "11.3 has no thread pool: use concurrent.futures.ThreadPoolExecutor, or keep a copy if you rely on the order.",
    ),
    "bittensor.mock": (
        None,
        "11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor(\"local\"), or put a "
        "unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: "
        "only an instance has the groups such as .neurons).",
    ),
    "bittensor.DEFAULTS": (
        None,
        "11.3 reads no config: keep your own settings and pass their values to bittensor.Subtensor and bittensor.Wallet.",
    ),
    "bittensor.info": (None, _LOG_LEVEL),
    "bittensor.warning": (None, _LOG_LEVEL),
    "bittensor.BalanceTypeError": (
        "bittensor.UnitMismatchError",
        "11.3 raises TypeError for an operand that does not fit; bittensor.UnitMismatchError is one, for mixed units.",
    ),
    **{
        f"bittensor.{name}": _chain_error(name, code)
        for name, code in (  # as in bittensor/error_map.py of 11.3.16
            ("DelegateTakeTooHigh", "INVALID_ARGUMENT"),
            ("DelegateTakeTooLow", "INVALID_ARGUMENT"),
            ("DelegateTxRateLimitExceeded", "RATE_LIMITED"),
            ("DuplicateChild", "INVALID_ARGUMENT"),
            ("HotKeyAccountNotExists", "NOT_REGISTERED"),
            ("InvalidChild", "INVALID_ARGUMENT"),
            ("NonAssociatedColdKey", "NOT_AUTHORIZED"),
            ("NotEnoughStakeToSetChildkeys", "INSUFFICIENT_BALANCE"),
            ("ProportionOverflow", "INVALID_ARGUMENT"),
            ("RegistrationNotPermittedOnRootSubnet", "INVALID_ARGUMENT"),
            ("SubnetNotExists", "SUBNET_NOT_EXISTS"),
            ("TooManyChildren", "LIMIT_EXCEEDED"),
            ("TxRateLimitExceeded", "RATE_LIMITED"),
        )
    },
    **{
        f"bittensor.core.errors.{name}": _NETWORK_ERROR
        for name in (
            "SynapseException", "UnknownSynapseError", "SynapseParsingError", "NotVerifiedException",
            "BlacklistedException", "PriorityException", "PostProcessException", "RunException",
            "InternalServerError", "SynapseDendriteNoneException", "InvalidRequestNameError",
        )
    },
    "bittensor.ask_password_to_encrypt": _KEYFILE_PROMPT,
    "bittensor.validate_password": _KEYFILE_PROMPT,
    "bittensor.legacy_encrypt_keyfile_data": (
        "bittensor.sp_core.encrypt_keyfile_data",
        "11.3 only writes the current format: bittensor.sp_core.encrypt_keyfile_data(keyfile_data, password).",
    ),
    "bittensor.get_explorer_url_for_network": (
        "bittensor.settings.explorer_extrinsic_url",
        "bittensor.settings.explorer_extrinsic_url(network, extrinsic_id) returns one address or None, and an "
        "ExtrinsicResult has its own in .explorer_url.",
    ),
    "bittensor.ss58_to_vec_u8": (
        "bittensor.sp_core.ss58_decode", "It is list(bittensor.sp_core.ss58_decode(address)).",
    ),
    "bittensor.get_hash": (None, "It is hashlib.sha3_256(text.encode()).hexdigest()."),
    "bittensor.u16_normalized_float": (None, "It is x / 65535."),
    "bittensor.u64_normalized_float": (None, "It is x / (2**64 - 1)."),
    "bittensor.strtobool": (
        None,
        "Keep a copy: y, yes, t, true, on and 1 give True, n, no, f, false, off and 0 give False, and anything else "
        "raises ValueError.",
    ),
    "bittensor.utils.get_mechid_storage_index": (None, "It is mechid * 4096 + netuid."),
    "bittensor.utils.networking.ip_to_int": (None, "It is int(ipaddress.ip_address(ip))."),
    "bittensor.utils.networking.int_to_ip": (None, "It is str(ipaddress.ip_address(number))."),
    "bittensor.utils.networking.get_external_ip": (
        "bittensor.ServeAxon",
        "11.3 does not look up your address: find it yourself and pass it to the intent bittensor.ServeAxon as ip.",
    ),
    "bittensor.core.settings.version_as_int": (
        None,
        "bittensor 10 sent it as version_key when it set weights; 11.3 sends 0 unless you pass version_key to "
        "bittensor.SetWeights, and a subnet refuses keys below its own weights version.",
    ),
    "bittensor.core.settings.TYPE_REGISTRY": (
        None, "Not needed in 11.3, which registers no types of its own: the client reads them from the chain.",
    ),
}

# What to do instead of a bittensor 10 module that has no 11.3 home, where the
# migration guide or the 11.3 source says; other modules get B-MODULE's advice.
MODULE_ADVICE: dict[str, str] = {
    "bittensor.utils.weight_utils": (
        "Not needed in 11.3: bittensor.SetWeights takes float weights on any scale, or a "
        "{uid: weight} mapping, and clips, normalizes and quantizes them itself "
        "(bittensor.intents.normalize is the canonical implementation)."
    ),
    "bittensor.core.extrinsics": (
        "11.3 replaces the extrinsic functions with intents run by "
        "subtensor.execute(intent, wallet), or calls from bittensor.calls sent with "
        "subtensor.submit_call(call, wallet)."
    ),
    "bittensor.core.errors": (
        "A failed transaction is reported in its ExtrinsicResult: branch on result.error.code "
        "(a bittensor.ErrorCode) instead of exception types. A failed read raises "
        "bittensor.ChainError and a transport failure bittensor.RpcConnectionError; both "
        "derive from bittensor.BittensorError."
    ),
    **{
        f"bittensor.core.{name}": RULES["C-NEURON"].suggestion
        for name in ("axon", "dendrite", "synapse", "stream")
    },
    "bittensor.core.chain_data.metagraph_info": (
        "11.3 has no field selection: subtensor.subnets.metagraph(netuid) returns the whole "
        "snapshot, so drop SelectiveMetagraphIndex and read the fields you need."
    ),
}


def module_advice(module: str) -> str | None:
    """``MODULE_ADVICE`` for a bittensor 10 module, or for what is defined below it."""
    parts = module.split(".")
    for size in range(len(parts), 1, -1):
        advice = MODULE_ADVICE.get(".".join(parts[:size]))
        if advice is not None:
            return advice
    return None


# The bittensor-wallet package, which bittensor 11.3 replaces with its own wallet
# code and no longer installs. Each name maps to its 11.3 path, or to None when no
# single path replaces it; the note says what changed.
WALLET_PACKAGE = "bittensor_wallet"

_WALLET_NOTE = (
    "Same keyfiles on disk. Wallet(name, hotkey, path) takes strings (None no longer means "
    "the default) and no config; create_if_non_existent, create, recreate, new_coldkey, "
    "new_hotkey, the set_* setters and the *_from_uri helpers are gone: create keys with "
    "create_new_coldkey()/create_new_hotkey() or bittensor.wallets.create(), which refuse to "
    "overwrite existing keyfiles unless overwrite=True."
)
_ERRORS_NOTE = (
    "11.3 raises bittensor.sp_core.WrongPasswordError for a wrong password (a subclass of "
    "KeyfileError, so catch it first) and FileNotFoundError or PermissionError for a missing "
    "or unreadable keyfile."
)
_CONFIG_NOTE = "11.3 has no wallet Config: pass name, hotkey and path to bittensor.Wallet."

WALLET_SYMBOLS: dict[str, tuple[str | None, str]] = {
    "bittensor_wallet.Wallet": ("bittensor.Wallet", _WALLET_NOTE),
    "bittensor_wallet.wallet.Wallet": ("bittensor.Wallet", _WALLET_NOTE),
    "bittensor_wallet.Keypair": ("bittensor.sp_core.Keypair", _KEYPAIR_NOTE),
    "bittensor_wallet.keypair.Keypair": ("bittensor.sp_core.Keypair", _KEYPAIR_NOTE),
    "bittensor_wallet.Keyfile": ("bittensor.keyfiles.Keyfile", ""),
    "bittensor_wallet.keyfile.Keyfile": ("bittensor.keyfiles.Keyfile", ""),
    **{
        f"bittensor_wallet.{module}{name}": (f"bittensor.sp_core.{name}", "")
        for module in ("", "keypair.")
        for name in ("CRYPTO_ED25519", "CRYPTO_SR25519")
    },
    "bittensor_wallet.errors.KeyFileError": ("bittensor.sp_core.KeyfileError", _ERRORS_NOTE),
    "bittensor_wallet.errors.PasswordError": ("bittensor.sp_core.WrongPasswordError", _ERRORS_NOTE),
    "bittensor_wallet.errors": (
        None,
        "KeyFileError becomes bittensor.sp_core.KeyfileError and PasswordError becomes "
        "bittensor.sp_core.WrongPasswordError; 11.3 has no ConfigurationError or "
        f"WalletError. {_ERRORS_NOTE}",
    ),
    "bittensor_wallet.Config": (None, _CONFIG_NOTE),
    "bittensor_wallet.config": (None, _CONFIG_NOTE),
    "bittensor_wallet.wallet": (
        None,
        "Import the names you use (from bittensor import Wallet). In 11.3 the name "
        "bittensor.wallet binds the Wallet class, so `import bittensor.wallet as m` and "
        "`from bittensor import wallet` give the class, not the module.",
    ),
    "bittensor_wallet.keypair": (None, "Import Keypair from bittensor.sp_core."),
    "bittensor_wallet.keyfile": (
        None,
        "11.3 has bittensor.keyfiles.Keyfile, and keyfile-data helpers of the same names "
        "in bittensor.sp_core (bittensor-core functions: check their arguments).",
    ),
    "bittensor_wallet.utils": (
        None,
        "11.3 checks an address in Bittensor's ss58 format with "
        "bittensor.wallets.is_bittensor_address(address) and decodes one with "
        "bittensor.sp_core.ss58_decode.",
    ),
    "bittensor_wallet.mock": (
        None,
        "11.3 has no mock wallet. Where it expects a wallet it accepts any object with "
        "coldkey, coldkeypub and hotkey keypairs, for example development keys built with "
        "bittensor.sp_core.Keypair.create_from_uri.",
    ),
}


def wallet_entry(parts: list[str]) -> tuple[str, int] | None:
    """The ``WALLET_SYMBOLS`` key a bittensor_wallet path starts with, and how many parts name it."""
    for size in range(len(parts), 1, -1):
        key = ".".join(parts[:size])
        if key in WALLET_SYMBOLS:
            return key, size
    return None


# Requirements that bittensor 11 supersedes, and why (from the migration guide).
SUPERSEDED_PACKAGES: dict[str, str] = {
    "bittensor-wallet": (
        "bittensor 11.3 replaces it with its own bittensor.wallet and no longer installs it; "
        "remove it once no code imports bittensor_wallet."
    ),
    "bittensor-cli": (
        "bittensor 11.3 includes the btcli command, and bittensor-cli 9.x installs a btcli "
        "of its own; check scripts that call btcli against the 11.3 commands."
    ),
}
