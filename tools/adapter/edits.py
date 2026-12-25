"""What the adapter leaves out of bittensor 10.5.0, and every place where its copy differs.

The texts are the ones `ast.unparse` gives, so quotes are single quotes.
"""

_SKIPPED = {
    "core/settings.py": "MAX_MEV_SHIELD_PERIOD MLKEM768_PUBLIC_KEY_SIZE PIPADDRESS __version__ __version_split _version_info _version_int_base version_as_int",
    "core/chain_data/utils.py": "ChainDataType from_scale_encoding from_scale_encoding_using_type_string",
    "core/errors.py": "BlockNotFound ExtrinsicNotFound SHIELD_VALIDATION_ERRORS StorageFunctionNotFound SubstrateRequestException map_shield_error",
    "core/types.py": "CrowdloansResponse LockState PositionResponse Salt UIDs Weights",
    "utils/__init__.py": "VersionCheckError check_version hex_to_bytes logging ss58_decode ss58_encode torch use_torch",
    "utils/weight_utils.py": "U16_MAX",
}
SKIP = {(module, name) for module, names in _SKIPPED.items() for name in names.split()}
# Methods the adapter does not carry, because hardly any published subnet uses them.
SKIP |= {("core/subtensor.py", f"Subtensor.{name}") for name in """
        _decode_crowdloan_entry get_crowdloan_by_id get_crowdloan_constants get_crowdloan_contributions
        get_crowdloan_next_id get_crowdloans get_coldkey_swap_announcement get_coldkey_swap_announcement_delay
        get_coldkey_swap_announcements get_coldkey_swap_constants get_coldkey_swap_dispute
        get_coldkey_swap_disputes get_coldkey_swap_reannouncement_delay get_proxies
        get_proxies_for_real_account get_proxy_announcement get_proxy_announcements get_proxy_constants
        get_proxy_filter get_proxy_types get_coldkey_lock get_hotkey_conviction
        get_most_convicted_hotkey_on_subnet get_stake_lock get_stake_locks is_perpetual_lock
        get_root_alpha_dividends_per_subnet get_root_claim_type get_root_claimable_all_rates
        get_root_claimable_rate get_root_claimable_stake get_root_claimed get_liquidity_list
        get_mev_shield_current_key get_mev_shield_next_key get_vote_data
        add_liquidity add_proxy add_stake add_stake_burn add_stake_multiple announce_coldkey_swap
        announce_proxy claim_root clear_coldkey_swap_announcement contribute_crowdloan create_crowdloan
        create_pure_proxy dispute_coldkey_swap dissolve_crowdloan finalize_crowdloan kill_pure_proxy
        lock_stake mev_submit_encrypted modify_liquidity move_lock move_stake poke_deposit proxy
        proxy_announced refund_crowdloan register_subnet reject_proxy_announcement remove_liquidity
        remove_proxies remove_proxy remove_proxy_announcement root_set_activity_cutoff_factor
        root_set_pending_childkey_cooldown set_activity_cutoff_factor set_auto_stake set_children
        set_delegate_take set_perpetual_lock set_root_claim_type set_subnet_identity set_tempo start_call
        swap_coldkey_announced swap_stake toggle_user_liquidity transfer_stake trigger_epoch unstake
        unstake_all unstake_multiple update_cap_crowdloan update_end_crowdloan
        update_min_contribution_crowdloan withdraw_crowdloan
    """.split()}
# Methods that the templates define themselves.
WRITTEN = {
    ("core/subtensor.py", f"Subtensor.{name}")
    for name in "__init__ __enter__ __exit__ close block determine_block_hash _get_substrate".split()
} | {("core/metagraph.py", "Metagraph.__init__")}

# (module, name): [(old, new) or (old, new, how often it occurs), ...]
EDITS = {
    ("utils/mock/subtensor_mock.py", "MockSubtensor"): [
        (
            "        mock_substrate_interface = MagicMock(autospec=SubstrateInterface)\n        with patch.object(subtensor_module, 'SubstrateInterface', return_value=mock_substrate_interface):\n            super().__init__()\n            self.__dict__ = __GLOBAL_MOCK_STATE__\n            if not hasattr(self, 'chain_state') or getattr(self, 'chain_state') is None:\n                self.setup()",
            "        super().__init__(mock=True)\n        self.__dict__ = __GLOBAL_MOCK_STATE__\n        if not hasattr(self, 'chain_state') or getattr(self, 'chain_state') is None:\n            self.setup()\n\n    @property\n    def _chain(self) -> Any:\n        return self.substrate\n\n    @_chain.setter\n    def _chain(self, connection: Any) -> None:\n        pass",
        ),
        (
            "            self.substrate = MagicMock(autospec=SubstrateInterface)",
            "            from unittest.mock import MagicMock\n            self.substrate = MagicMock()",
        ),
        ("sha256(", "hashlib.sha256("),
        ("randint(", "random.randint("),
    ],
    ("utils/__init__.py", "ss58_address_to_bytes"): [
        ("scalecodec.ss58_decode(", "ss58_decode("),
    ],
    ("utils/networking.py", "_IP_LOOKUP_EXCEPTIONS"): [
        (
            "(requests.exceptions.RequestException, netaddr.core.AddrFormatError, OSError, urllib_error.URLError, ValueError, KeyError, AssertionError, ExternalIPNotFound)",
            "(OSError, ValueError, KeyError, AssertionError, ExternalIPNotFound)",
        ),
    ],
    ("utils/networking.py", "int_to_ip"): [
        ("str(netaddr.IPAddress(int_val))", "_ip_text(int_val)"),
    ],
    ("utils/networking.py", "ip_to_int"): [
        ("netaddr.IPAddress(", "ipaddress.ip_address("),
    ],
    ("utils/networking.py", "ip_version"): [
        ("netaddr.IPAddress(", "ipaddress.ip_address("),
    ],
    ("core/chain_data/axon_info.py", "AxonInfo"): [
        ("str(netaddr.IPAddress(data['ip']))", "_ip_text(data['ip'])"),
    ],
    ("core/chain_data/prometheus_info.py", "PrometheusInfo"): [
        ("str(netaddr.IPAddress(data['ip']))", "_ip_text(data['ip'])"),
    ],
    ("core/chain_data/ip_info.py", "IPInfo"): [
        ("net.ip_to_int", "ip_to_int"),
        ("net.int_to_ip", "int_to_ip"),
    ],
    ("core/types.py", "ExtrinsicResponse"): [
        ("Optional['GenericExtrinsic']", "Any"),
        ("Optional['AsyncExtrinsicReceipt | ExtrinsicReceipt']", "Any", 2),
    ],
    ("utils/networking.py", "get_external_ip"): [
        (
            "requests.get('https://checkip.amazonaws.com').text.strip()",
            "_fetch('https://checkip.amazonaws.com').strip()",
        ),
        ("urllib_request.urlopen('https://ident.me').read().decode('utf8')", "_fetch('https://ident.me')"),
        (
            "    try:\n        external_ip = requests.get('https://www.wikipedia.org').headers['X-Client-IP']\n        assert isinstance(ip_to_int(external_ip), int)\n        return str(external_ip)\n    except _IP_LOOKUP_EXCEPTIONS:\n        pass\n",
            "",
        ),
    ],
    ("utils/weight_utils.py", "normalize_max_weight"): [
        ("@legacy_torch_api_compat\n", ""),
    ],
    ("utils/weight_utils.py", "generate_weight_hash"): [
        (
            "    wallet_address = ScaleBytes(Keypair(ss58_address=address).public_key)\n    netuid = ScaleBytes(netuid.to_bytes(2, 'little'))\n    vec_uids = Vec(data=None, sub_type='U16')\n    vec_uids.value = [U16(ScaleBytes(uid.to_bytes(2, 'little'))) for uid in uids]\n    uids = ScaleBytes(vec_uids.encode().data)\n    vec_values = Vec(data=None, sub_type='U16')\n    vec_values.value = [U16(ScaleBytes(value.to_bytes(2, 'little'))) for value in values]\n    values = ScaleBytes(vec_values.encode().data)\n    version_key = ScaleBytes(version_key.to_bytes(8, 'little'))\n    vec_salt = Vec(data=None, sub_type='U16')\n    vec_salt.value = [U16(ScaleBytes(salts.to_bytes(2, 'little'))) for salts in salt]\n    salt = ScaleBytes(vec_salt.encode().data)\n    data = wallet_address + netuid + uids + values + salt + version_key\n    blake2b_hash = hashlib.blake2b(data.data, digest_size=32)\n",
            "    data = Keypair(ss58_address=address).public_key + netuid.to_bytes(2, 'little')\n    data += _scale_u16s(uids) + _scale_u16s(values) + _scale_u16s(salt)\n    data += version_key.to_bytes(8, 'little')\n    blake2b_hash = hashlib.blake2b(data, digest_size=32)\n",
        ),
    ],
    # ---- The client. Where v10's own async copy differs, `self._awaits` keeps both behaviours.
    ("core/subtensor.py", "Subtensor._get_block_hash"): [
        ("@lru_cache(maxsize=128)\n", ""),  # bittensor 11 caches the hashes of finalized blocks
    ],
    ("core/subtensor.py", "Subtensor._runtime_method_exists"): [
        (
            "    if runtime.metadata_v15 is not None:\n        try:\n            _ = runtime.runtime_api_map[api][method]\n            return True\n        except KeyError:\n            return False\n    else:\n        try:\n            self.substrate.get_metadata_runtime_call_function(api=api, method=method, block_hash=block_hash)\n            return True\n        except ValueError:\n            return False",
            "    return method in runtime.runtime_api_map.get(api, ())",
        ),
    ],
    ("core/subtensor.py", "Subtensor.blocks_since_last_update"): [
        ("block or self.get_current_block()", "self._number_of(block)"),
    ],
    ("core/subtensor.py", "Subtensor.blocks_until_next_epoch"): [
        ("block or self.block", "self._number_of(block)"),
    ],
    ("core/subtensor.py", "Subtensor.get_epoch_schedule_state"): [
        ("block or self.block", "self._number_of(block)"),
    ],
    ("core/subtensor.py", "Subtensor.is_in_admin_freeze_window"): [
        ("block or self.block", "self._number_of(block)"),
    ],
    ("core/subtensor.py", "Subtensor.filter_netuids_by_registered_hotkeys"): [
        ("    self._get_block_hash(block)\n", ""),
        (
            "[self.get_netuids_for_hotkey(wallet.hotkey.ss58_address, block=block) for wallet in all_hotkeys]",
            "(yield _Together((self.get_netuids_for_hotkey(wallet.hotkey.ss58_address, block=block) for wallet in all_hotkeys)))",
        ),
    ],
    ("core/subtensor.py", "Subtensor.get_stake_for_coldkey_and_hotkey"): [
        ("results = [self.query_runtime_api(", "results = yield _Together((self.query_runtime_api("),
        (" for netuid in all_netuids]", " for netuid in all_netuids))"),
    ],
    ("core/subtensor.py", "Subtensor.get_ema_tao_inflow"): [
        ("if query is None:", "if query.value is None:"),  # v10's blocking copy crashes here
    ],
    ("core/subtensor.py", "Subtensor.get_stake_info_for_coldkey"): [
        (
            "return StakeInfo.list_from_dicts(result)",
            "stakes = StakeInfo.list_from_dicts(result)\n    return [stake for stake in stakes if stake.stake > 0] if self._awaits else stakes",
        ),
    ],
    ("core/subtensor.py", "Subtensor.get_last_commitment_bonds_reset_block"): [
        ("self.metagraph(netuid, block=block)", "self.metagraph(netuid, block=self._number_of(block))"),
    ],
    ("core/subtensor.py", "Subtensor.get_staking_hotkeys"): [
        ("return result.value or []", "return (result if self._awaits else result.value) or []"),
    ],
    ("core/subtensor.py", "Subtensor.get_timestamp"): [
        (
            "datetime.fromtimestamp(unix.value / 1000, tz=timezone.utc)",
            "datetime.datetime.fromtimestamp(unix.value / 1000, tz=datetime.timezone.utc)",
        ),
    ],
    ("core/subtensor.py", "Subtensor.query_identity"): [
        ("    print(coldkey_ss58)\n", ""),
        ("ChainIdentity.from_dict(decode_hex_identity_dict(identity_data))", "_identity(identity_data)"),
    ],
    ("core/subtensor.py", "Subtensor.get_delegate_identities"): [
        ("ChainIdentity.from_dict(decode_hex_identity_dict(identity))", "_identity(identity)"),
    ],
    ("core/subtensor.py", "Subtensor.metagraph"): [
        ("metagraph = Metagraph(", "metagraph = (AsyncMetagraph if self._awaits else Metagraph)("),
        ("    metagraph.sync(", "    yield metagraph.sync("),
    ],
    # A price is asked of bittensor 11, which sends the transfer too.
    ("core/subtensor.py", "Subtensor.get_transfer_fee"): [
        (
            "self.compose_call(call_module='Balances', call_function=call_function, call_params=call_params)",
            "self.substrate.compose(('Balances', call_function, call_params))",
        ),
        (
            "self.substrate.get_payment_info(call=call, keypair=wallet.coldkeypub)",
            "{'partial_fee': self.substrate.estimate_fee(call, wallet.coldkeypub, period=None).rao}",
        ),
    ],
    # Calls that a subnet builds itself stay with async-substrate-interface: see `_RAW` in recipes.py.
    ("core/subtensor.py", "Subtensor.sign_and_send_extrinsic"): [
        ("get_caller_name()", "get_caller_name(3)"),  # the driver is one more function in between
        ("if response.is_success:", "if (yield response.is_success):"),
        ("response.total_fee_amount", "(yield response.total_fee_amount)", 2),
        ("= response.error_message", "= (yield response.error_message)"),
        (
            "    except SubstrateRequestException as error:\n",
            "    except SubstrateRequestException as error:\n        if self._awaits:\n            self.substrate.clear_nonce_cache_for_account(signing_keypair.ss58_address)\n",
        ),
    ],
    # ---- `SubtensorApi`. Its groups are one class here, and nothing opens v10's connection unasked.
    ("extras/subtensor_api/__init__.py", "SubtensorApi"): [
        ("class SubtensorApi:", "class SubtensorApi(_Grouped):"),
        *(
            (f"_{group}(self.inner_subtensor)", f"_Group(self.inner_subtensor, '{group}')")
            for group in """Chain Commitments Crowdloans Delegates Extrinsics Metagraphs MevShield Neurons Proxy
                Queries Staking Subnets Wallets""".split()
        ),
        ("        self.substrate = self.inner_subtensor.substrate\n", ""),
        ("        self.start_call = self.inner_subtensor.start_call\n", ""),
        ("return self.substrate.url", "return self.chain_endpoint"),
        ("await self.substrate.close()", "await self.inner_subtensor.close()"),
        ("_add_classic_fields(", "add_legacy_methods("),
        ("Union['_Subtensor', '_AsyncSubtensor']", "Union['Subtensor', 'AsyncSubtensor']"),
        ("= _AsyncSubtensor(", "= AsyncSubtensor("),
        ("return _Subtensor(", "return Subtensor("),
        ("_Subtensor.add_args(", "Subtensor.add_args("),
    ],
    ("extras/subtensor_api/utils.py", "add_legacy_methods"): [
        ("{'inner_subtensor', 'initialize'}", "{'inner_subtensor', 'initialize', 'substrate', 'v11'}"),
    ],
    # ---- The writing functions. `mev_protection` and the sending itself: see recipes.py.
    ("core/extrinsics/transfer.py", "transfer_extrinsic"): [
        (
            "getattr(Balances(subtensor), call_function)(**call_params)",
            "('Balances', call_function, call_params)",
        ),
    ],
    ("core/extrinsics/registration.py", "burned_register_extrinsic"): [
        ("time.sleep(0.5)", "subtensor._pause(0.5)"),
    ],
    ("core/extrinsics/registration.py", "register_limit_extrinsic"): [
        ("time.sleep(0.5)", "subtensor._pause(0.5)"),
    ],
    ("core/extrinsics/root.py", "root_register_extrinsic"): [
        ("time.sleep(0.5)", "subtensor._pause(0.5)"),
    ],
    ("core/extrinsics/serving.py", "serve_extrinsic"): [
        ("net.ip_to_int(", "ip_to_int("),
        ("net.ip_version(", "ip_version("),
        (
            "call_function = SubtensorModule(subtensor).serve_axon_tls if certificate else SubtensorModule(subtensor).serve_axon\n        call = call_function(**params.as_dict())",
            "call = ('SubtensorModule', 'serve_axon_tls' if certificate else 'serve_axon', params.as_dict())",
        ),
    ],
    ("core/extrinsics/serving.py", "serve_axon_extrinsic"): [
        ("net.get_external_ip()", "subtensor._external_ip()"),
    ],
    # ---- The metagraph
    ("core/metagraph.py", "latest_block_path"): [
        ("listdir(", "os.listdir("),
        ("os.path.expanduser(join(", "os.path.expanduser(os.path.join("),
    ],
    ("core/metagraph.py", "MetagraphMixin"): [
        ("copy.deepcopy(", "deepcopy("),
        # Names instead of numpy's types, so that the file can be imported without numpy.
        (
            "{'int64': np.int64, 'float32': np.float32, 'bool': bool}",
            "{'int64': 'int64', 'float32': 'float32', 'bool': bool}",
        ),
    ],
    ("core/metagraph.py", "NonTorchMetagraph"): [
        (
            "    try:\n            with open(graph_filename, 'rb') as graph_file:\n                state_dict = pickle.load(graph_file)\n        except pickle.UnpicklingError:\n            logging.info('Unable to load file. Attempting to restore metagraph using torch.')\n            logging.warning(':warning: This functionality exists to load metagraph state from legacy saves, but will not be supported in the future.')\n            try:\n                import torch as real_torch\n                with safe_globals():\n                    state_dict = real_torch.load(graph_filename)\n                for key in METAGRAPH_STATE_DICT_NDARRAY_KEYS:\n                    state_dict[key] = state_dict[key].detach().numpy()\n                del real_torch\n            except (RuntimeError, ImportError):\n                logging.error('Unable to load file. It may be corrupted.')\n                raise\n",
            "    with open(graph_filename, 'rb') as graph_file:\n            state_dict = _Unpickler(graph_file).load()\n",
        ),
    ],
    ("core/metagraph.py", "Metagraph._initialize_subtensor"): [
        ("        from bittensor.core.subtensor import Subtensor\n", ""),
        (
            "        subtensor = Subtensor(network=self.chain_endpoint)\n",
            "        subtensor = (AsyncSubtensor if self._awaits else Subtensor)(network=self.chain_endpoint)\n        if self._awaits:\n            yield subtensor.initialize()\n",
        ),
    ],
    # ---- The network file
    ("core/tensor.py", "cast_dtype"): [
        ("raw: Union[None, np.dtype, str]", "raw: Union[None, 'np.dtype', str]"),
        (
            "    if use_torch() and isinstance(raw, torch.dtype):\n        return dtypes[raw]\n    elif",
            "    if",
        ),
    ],
    ("core/tensor.py", "Tensor"): [
        ("def tensor(self) -> np.ndarray:", "def tensor(self) -> 'np.ndarray':"),
        # msgpack is imported by the two methods that use it.
        (
            "    def deserialize(self) -> 'np.ndarray':\n",
            "    def deserialize(self) -> 'np.ndarray':\n        import msgpack\n        import msgpack_numpy\n",
        ),
        (
            "    def serialize(tensor_: 'np.ndarray') -> 'Tensor':\n",
            "    def serialize(tensor_: 'np.ndarray') -> 'Tensor':\n        import msgpack\n        import msgpack_numpy\n",
        ),
    ],
    ("core/dendrite.py", "Dendrite"): [
        ("class Dendrite(DendriteMixin, BaseModel):", "class Dendrite(DendriteMixin):"),
        (
            "        DendriteMixin.__init__(self, wallet)",
            "        DendriteMixin.__init__(self, wallet)\n\n    async def __call__(self, *args, **kwargs):\n        return await self.forward(*args, **kwargs)",
        ),
    ],
}
