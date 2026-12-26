

# ---- bittensor_wallet, over bittensor 11's keys and key files


#:names bittensor_wallet Keypair Keyfile Wallet
def _sdk_name(module: str, name: str) -> Any:
    """A name of bittensor 11, looked up when it is needed."""
    return getattr(_load(module), name)


def _message_bytes(data: Any, action: str) -> bytes:
    if isinstance(data, (bytes, bytearray)):
        return bytes(data)
    if not isinstance(data, str):
        raise ConfigurationError(
            f"ConfigurationError: Keypair::{action}: Unsupported data format. Expected str or bytes."
        )
    if not data.startswith("0x"):
        return data.encode()
    try:
        return bytes.fromhex(data[2:])
    except ValueError as error:
        raise ConfigurationError(f"ConfigurationError: Invalid hex string: {error}") from None


def _key_bytes(text: Any, what: str) -> bytes:
    if not isinstance(text, str):
        raise TypeError(f"argument {what!r}: {type(text).__name__!r} object cannot be converted to 'PyString'")
    try:
        return bytes.fromhex(text.removeprefix("0x"))
    except ValueError as error:
        raise ValueError(f"Invalid `{what}` string: {error}") from None


class Keypair:
    """A key pair that takes text, hex text and bytes, as bittensor-wallet's does."""

    def __init__(
        self,
        ss58_address: Optional[str] = None,
        public_key: Optional[str] = None,
        private_key: Optional[str] = None,
        ss58_format: int = 42,
        seed_hex: Optional[bytes] = None,
        crypto_type: int = 1,
    ):
        native = _sdk_name("bittensor.keyfiles", "Keypair")
        if public_key is not None:
            key = _key_bytes(public_key, "public_key")
            if len(key) != 32:
                raise ValueError("Public key must be 32 bytes long.")
            self._native = native(public_key=key, crypto_type=crypto_type, ss58_format=ss58_format)
        elif ss58_address is not None:
            try:
                self._native = native(ss58_address=ss58_address, crypto_type=crypto_type)
            except ValueError as error:
                reason = str(error).removeprefix("invalid ss58 address: ")
                raise ValueError(f"Invalid SS58 address: {reason}") from None
        else:
            raise ValueError("No SS58 formatted address or public key provided.")

    @classmethod
    def _of(cls, native: Any) -> Keypair:
        if isinstance(native, cls):
            return native
        pair = object.__new__(cls)
        pair._native = native
        return pair

    def __getattr__(self, name: str) -> Any:
        if name == "_native":
            raise AttributeError(name)
        try:
            return getattr(self._native, name)
        except AttributeError:
            raise AttributeError(f"'Keypair' object has no attribute {name!r}") from None

    def __repr__(self) -> str:
        return f"<Keypair (address={self.ss58_address})>"

    @property
    def ss58_address(self) -> str:
        return self._native.ss58_address

    @property
    def public_key(self) -> bytes:
        return bytes(self._native.public_key)

    @property
    def crypto_type(self) -> int:
        return self._native.crypto_type

    @property
    def ss58_format(self) -> int:
        return self._native.ss58_format

    @staticmethod
    def generate_mnemonic(n_words: int = 12) -> str:
        if n_words not in (12, 15, 18, 21, 24):
            raise ValueError(
                f"mnemonic has an invalid word count: {n_words}. Word count must be 12, 15, 18, 21, or 24"
            )
        return _sdk_name("bittensor.keyfiles", "Keypair").generate_mnemonic(n_words)

    @staticmethod
    def create_from_mnemonic(mnemonic: str, crypto_type: int = 1) -> Keypair:
        native = _sdk_name("bittensor.keyfiles", "Keypair")
        return Keypair._of(native.create_from_mnemonic(mnemonic, crypto_type))

    @staticmethod
    def create_from_seed(seed: str, crypto_type: int = 1) -> Keypair:
        native = _sdk_name("bittensor.keyfiles", "Keypair")
        return Keypair._of(native.create_from_seed(_key_bytes(seed, "seed"), crypto_type))

    @staticmethod
    def create_from_private_key(private_key: str, crypto_type: int = 1) -> Keypair:
        native = _sdk_name("bittensor.keyfiles", "Keypair")
        return Keypair._of(native.create_from_private_key(private_key, crypto_type))

    @staticmethod
    def create_from_uri(uri: str, crypto_type: int = 1) -> Keypair:
        return Keypair._of(_sdk_name("bittensor.keyfiles", "Keypair").create_from_uri(uri, crypto_type))

    @staticmethod
    def create_from_encrypted_json(json_data: str, passphrase: str) -> Keypair:
        native = _sdk_name("bittensor.keyfiles", "Keypair")
        return Keypair._of(native.create_from_encrypted_json(json_data, passphrase))

    @staticmethod
    def encrypt_for(ss58_address: str, message: bytes, crypto_type: int = 0) -> bytes:
        native = _sdk_name("bittensor.keyfiles", "Keypair")
        return native.encrypt_for(ss58_address, message, crypto_type)

    def encrypt(self, message: bytes) -> bytes:
        return self._native.encrypt(message)

    def decrypt(self, ciphertext: bytes) -> bytes:
        return self._native.decrypt(ciphertext)

    def sign(self, data: Union[str, bytes, bytearray]) -> bytes:
        message = _message_bytes(data, "sign")
        try:
            return bytes(self._native.sign(message))
        except ValueError as error:
            if "private key" in str(error):
                raise ConfigurationError(
                    "ConfigurationError: No private key set to create signatures."
                ) from None
            raise

    def verify(self, data: Union[str, bytes, bytearray], signature: Union[str, bytes, bytearray]) -> bool:
        if isinstance(signature, str):
            if not signature.startswith("0x"):
                raise ValueError("Invalid signature format. Expected hex string.")
            try:
                signature = bytes.fromhex(signature[2:])
            except ValueError as error:
                raise ValueError(f"Invalid hex string: {error}") from None
        elif not isinstance(signature, (bytes, bytearray)):
            raise ValueError("Unsupported signature format. Expected str or bytes.")
        message = _message_bytes(data, "verify")
        if self.crypto_type in (0, 1) and len(signature) != 64:
            raise ValueError(f"Invalid {'SR' if self.crypto_type else 'ED'}25519 signature.")
        return bool(self._native.verify(message, bytes(signature)))


class _WrongPassword(Exception):
    pass


def _public_only(keypair: Any) -> Any:
    native = _sdk_name("bittensor.keyfiles", "Keypair")
    return native(public_key=bytes(keypair.public_key), crypto_type=keypair.crypto_type)


def _in_environment(name: str) -> bool:
    """Also what was put there past Python: bittensor 11 stores a password so and does not find it to remove it."""
    try:
        import ctypes

        read = ctypes.CDLL(None).getenv
        read.argtypes, read.restype = [ctypes.c_char_p], ctypes.c_char_p
        return read(os.fsencode(name)) is not None
    except (ImportError, OSError, TypeError, AttributeError):  # Windows
        return name in os.environ


class Keyfile:
    def __init__(self, path: str, name: Optional[str] = None, should_save_to_env: bool = False):
        self.path = str(path)
        self._native = _sdk_name("bittensor.keyfiles", "Keyfile")(
            os.path.expanduser(self.path), name, should_save_to_env=should_save_to_env
        )

    def __str__(self) -> str:
        if not self.exists_on_device():
            return f"keyfile (empty, {self.path})>"
        state = "encrypted" if self.is_encrypted() else "decrypted"
        return f"keyfile ({state}, {self.path})>"

    __repr__ = __str__

    def exists_on_device(self) -> bool:
        return self._native.exists_on_device()

    def is_readable(self) -> bool:
        return self._native.is_readable()

    def is_writable(self) -> bool:
        return self.exists_on_device() and self._native.is_writable()

    def is_encrypted(self) -> bool:
        return self._native.is_encrypted()

    def make_dirs(self) -> None:
        self._native.make_dirs()

    def env_var_name(self) -> str:
        return self._native.env_var_name()

    def save_password_to_env(self, password: Optional[str] = None) -> str:
        return self._native.save_password_to_env(password)

    def remove_password_from_env(self) -> bool:
        name = self.env_var_name()
        known = _in_environment(name)
        self._native.remove_password_from_env()
        os.unsetenv(name)
        return known

    @property
    def data(self) -> Optional[bytes]:
        return Path(self._native.path).read_bytes() if self.exists_on_device() else None

    @property
    def keypair(self) -> Keypair:
        return self.get_keypair()

    def _open(self, password: Optional[str]) -> Keypair:
        """Read the key. Raises FileNotFoundError or _WrongPassword for the caller to word."""
        if not self.exists_on_device():
            raise FileNotFoundError(f"Keyfile at: {self.path} does not exist.")
        try:
            return Keypair._of(self._native.get_keypair(password))
        except _sdk_name("bittensor.keyfiles", "WrongPasswordError"):
            raise _WrongPassword("Wrong password for decryption.") from None
        except (OSError, ValueError, _sdk_name("bittensor.keyfiles", "KeyfileError")) as error:
            raise KeyFileError(f"Generic error: {error}") from error

    def get_keypair(self, password: Optional[str] = None) -> Keypair:
        try:
            return self._open(password)
        except FileNotFoundError as error:
            raise KeyFileError(f"File does not exist: {error}") from None
        except _WrongPassword as error:
            raise KeyFileError(f"Decryption error: {error}") from None

    def set_keypair(
        self, keypair: Any, encrypt: bool = True, overwrite: bool = False, password: Optional[str] = None
    ) -> None:
        try:
            self._native.set_keypair(_native_keypair(keypair), encrypt, overwrite, password)
        except (EOFError, FileExistsError):
            raise KeyFileError(f"File is not writable: Keyfile at: {self.path} is not writable") from None

    def encrypt(self, password: Optional[str] = None) -> None:
        if not self.is_encrypted():
            self._native.set_keypair(self._native.get_keypair(), True, True, password)

    def decrypt(self, password: Optional[str] = None) -> None:
        if self.is_encrypted():
            try:
                keypair = self._open(password)
            except _WrongPassword as error:
                raise ValueError(f"Decryption error: {error}") from None
            self._native.set_keypair(keypair._native, False, True)

    def check_and_update_encryption(self, print_result: bool = True, no_prompt: bool = False) -> bool:
        """bittensor 11 writes one format, so there is nothing to update."""
        return self.exists_on_device() and self.is_encrypted()


def _new_key(kind: str, n_words: int, crypto_type: int) -> tuple[str, Keypair]:
    try:
        mnemonic = Keypair.generate_mnemonic(n_words)
    except ValueError as error:
        raise KeyFileError(f'Generic error: Failed to create new {kind}: KeyGeneration("{error}")') from None
    return mnemonic, Keypair.create_from_mnemonic(mnemonic, crypto_type)


def _native_keypair(keypair: Any) -> Any:
    return keypair._native if isinstance(keypair, Keypair) else keypair


def _tell_mnemonic(mnemonic: str, kind: str) -> None:
    print(
        "\nIMPORTANT: Store this mnemonic in a secure (preferable offline place), as anyone who has "
        "possession of this mnemonic can use it to regenerate the key and access your tokens.\n"
    )
    print(f"The mnemonic to the new {kind} is: {mnemonic}")
    print("You can use the mnemonic to recreate the key with `btcli` in case it gets lost.")


class Wallet:
    """bittensor-wallet's Wallet. Its keys sign for bittensor 11 calls too."""

    def __init__(
        self,
        name: Optional[str] = None,
        hotkey: Optional[str] = None,
        path: Optional[str] = None,
        config: Optional[Any] = None,
    ):
        chosen = getattr(config, "wallet", None)
        self.name = name or getattr(chosen, "name", None) or "default"
        self.hotkey_str = hotkey or getattr(chosen, "hotkey", None) or "default"
        self.path = path or getattr(chosen, "path", None) or "~/.bittensor/wallets/"
        self._keys: dict[str, Keypair] = {}

    def __str__(self) -> str:
        return f"Wallet (Name: '{self.name}', Hotkey: '{self.hotkey_str}', Path: '{self.path}')"

    __repr__ = to_string = __str__

    @classmethod
    def add_args(cls, parser: argparse.ArgumentParser, prefix: Optional[str] = None) -> argparse.ArgumentParser:
        start = "--" if prefix is None else f"--{prefix}."
        arguments = (
            ("name", "default", "The name of the wallet to unlock for running bittensor"),
            ("hotkey", "default", "The name of the wallet's hotkey."),
            ("path", "~/.bittensor/wallets/", "The path to your bittensor wallets"),
        )
        for name, default, text in arguments:
            default = os.environ.get(f"BT_WALLET_{name.upper()}", default)
            with contextlib.suppress(argparse.ArgumentError):
                parser.add_argument(f"{start}wallet.{name}", default=default, required=False, help=text)
        return parser

    # Files

    def _file(self, *parts: str) -> Keyfile:
        return Keyfile(os.path.join(os.path.expanduser(self.path), self.name, *parts), parts[-1])

    @property
    def coldkey_file(self) -> Keyfile:
        return self._file("coldkey")

    @property
    def coldkeypub_file(self) -> Keyfile:
        return self._file("coldkeypub.txt")

    @property
    def hotkey_file(self) -> Keyfile:
        return self._file("hotkeys", self.hotkey_str)

    @property
    def hotkeypub_file(self) -> Keyfile:
        return self._file("hotkeys", f"{self.hotkey_str}pub.txt")

    # Keys

    def _get(self, kind: str, action: str = "get", password: Optional[str] = None) -> Keypair:
        """The key that was unlocked or set, or else the one in the file, read anew each time. Errors are v10's."""
        if action != "read" and kind in self._keys:
            return self._keys[kind]
        file = getattr(self, f"{kind}_file")
        try:
            keypair = file.get_keypair(password) if action == "read" else file._open(None)
        except FileNotFoundError as error:
            reason = "Keyfile error" if (action, kind) == ("unlock", "coldkey") else f"Failed to {action} {kind}"
            raise KeyFileError(f'Generic error: {reason}: FileNotFound("{error}")') from None
        except _WrongPassword as error:
            if action == "unlock":
                raise PasswordError(f"PasswordError: Decryption failed: Decryption error: {error}") from None
            raise KeyFileError(f'Generic error: Failed to get {kind}: DecryptionError("{error}")') from None
        if action == "unlock":
            self._keep(kind, keypair)
        return keypair

    def _keep(self, kind: str, keypair: Keypair) -> None:
        if kind in ("coldkey", "hotkey"):  # the public halves are always read
            self._keys[kind] = keypair

    @property
    def coldkey(self) -> Keypair:
        return self._get("coldkey")

    @property
    def coldkeypub(self) -> Keypair:
        return self._get("coldkeypub")

    @property
    def hotkey(self) -> Keypair:
        return self._get("hotkey")

    @property
    def hotkeypub(self) -> Keypair:
        return self._get("hotkeypub")

    def get_coldkey(self, password: Optional[str] = None) -> Keypair:
        return self._get("coldkey", "read", password)

    def get_coldkeypub(self, password: Optional[str] = None) -> Keypair:
        return self._get("coldkeypub", "read", password)

    def get_hotkey(self, password: Optional[str] = None) -> Keypair:
        return self._get("hotkey", "read", password)

    def get_hotkeypub(self, password: Optional[str] = None) -> Keypair:
        return self._get("hotkeypub", "read", password)

    def unlock_coldkey(self) -> Keypair:
        return self._get("coldkey", "unlock")

    def unlock_coldkeypub(self) -> Keypair:
        return self._get("coldkeypub", "unlock")

    def unlock_hotkey(self) -> Keypair:
        return self._get("hotkey", "unlock")

    def unlock_hotkeypub(self) -> Keypair:
        return self._get("hotkeypub", "unlock")

    # Writing keys

    def _set(self, kind: str, keypair: Any, encrypt: bool, overwrite: bool, env: bool, password: Optional[str]) -> None:
        file = getattr(self, f"{kind}_file")
        file.set_keypair(keypair, encrypt or password is not None, overwrite, password)
        if env and password is not None:
            file.save_password_to_env(password)
        self._keep(kind, Keypair._of(_native_keypair(keypair)))

    def set_coldkey(
        self,
        keypair: Any,
        encrypt: bool = True,
        overwrite: bool = False,
        save_coldkey_to_env: bool = False,
        coldkey_password: Optional[str] = None,
    ) -> None:
        self._set("coldkey", keypair, encrypt, overwrite, save_coldkey_to_env, coldkey_password)

    def set_coldkeypub(self, keypair: Any, encrypt: bool = False, overwrite: bool = False) -> None:
        self._set("coldkeypub", _public_only(keypair), encrypt, overwrite, False, None)

    def set_hotkey(
        self,
        keypair: Any,
        encrypt: bool = False,
        overwrite: bool = False,
        save_hotkey_to_env: bool = False,
        hotkey_password: Optional[str] = None,
    ) -> None:
        self._set("hotkey", keypair, encrypt, overwrite, save_hotkey_to_env, hotkey_password)

    def set_hotkeypub(self, keypair: Any, encrypt: bool = False, overwrite: bool = False) -> None:
        self._set("hotkeypub", _public_only(keypair), encrypt, overwrite, False, None)

    def _store(self, kind: str, keypair: Any, encrypt: bool, overwrite: bool, env: bool, password: Optional[str]) -> Wallet:
        self._set(kind, keypair, encrypt, overwrite, env, password)
        self._set(f"{kind}pub", _public_only(keypair), False, overwrite, False, None)
        return self

    def create_new_coldkey(
        self,
        n_words: int = 12,
        use_password: bool = True,
        overwrite: bool = False,
        suppress: bool = False,
        save_coldkey_to_env: bool = False,
        coldkey_password: Optional[str] = None,
        crypto_type: int = 1,
    ) -> Wallet:
        mnemonic, keypair = _new_key("coldkey", n_words, crypto_type)
        self._store("coldkey", keypair, use_password, overwrite, save_coldkey_to_env, coldkey_password)
        if not suppress:
            _tell_mnemonic(mnemonic, "coldkey")
        return self

    def create_new_hotkey(
        self,
        n_words: int = 12,
        use_password: bool = False,
        overwrite: bool = False,
        suppress: bool = False,
        save_hotkey_to_env: bool = False,
        hotkey_password: Optional[str] = None,
        crypto_type: int = 1,
    ) -> Wallet:
        mnemonic, keypair = _new_key("hotkey", n_words, crypto_type)
        self._store("hotkey", keypair, use_password, overwrite, save_hotkey_to_env, hotkey_password)
        if not suppress:
            _tell_mnemonic(mnemonic, "hotkey")
        return self

    def create_if_non_existent(
        self,
        coldkey_use_password: bool = True,
        hotkey_use_password: bool = False,
        save_coldkey_to_env: bool = False,
        save_hotkey_to_env: bool = False,
        coldkey_password: Optional[str] = None,
        hotkey_password: Optional[str] = None,
        overwrite: bool = False,
        suppress: bool = False,
    ) -> Wallet:
        if self.coldkey_file.exists_on_device() or self.coldkeypub_file.exists_on_device():
            print(f"ColdKey for the wallet '{self.name}' already exists.")
        else:
            self.create_new_coldkey(
                use_password=coldkey_use_password,
                overwrite=overwrite,
                suppress=suppress,
                save_coldkey_to_env=save_coldkey_to_env,
                coldkey_password=coldkey_password,
            )
        if self.hotkey_file.exists_on_device():
            print(f"HotKey for the wallet '{self.name}' already exists.")
        else:
            self.create_new_hotkey(
                use_password=hotkey_use_password,
                overwrite=overwrite,
                suppress=suppress,
                save_hotkey_to_env=save_hotkey_to_env,
                hotkey_password=hotkey_password,
            )
        return self

    create = create_if_non_existent

    def recreate(
        self,
        coldkey_use_password: bool = True,
        hotkey_use_password: bool = False,
        save_coldkey_to_env: bool = False,
        save_hotkey_to_env: bool = False,
        coldkey_password: Optional[str] = None,
        hotkey_password: Optional[str] = None,
        overwrite: bool = False,
        suppress: bool = False,
    ) -> Wallet:
        self.create_new_coldkey(
            12, coldkey_use_password, overwrite, suppress, save_coldkey_to_env, coldkey_password
        )
        return self.create_new_hotkey(
            12, hotkey_use_password, overwrite, suppress, save_hotkey_to_env, hotkey_password
        )

    def create_coldkey_from_uri(
        self,
        uri: str,
        use_password: bool = False,
        overwrite: bool = False,
        suppress: bool = True,
        save_coldkey_to_env: bool = False,
        coldkey_password: Optional[str] = None,
        crypto_type: int = 1,
    ) -> None:
        keypair = Keypair.create_from_uri(uri, crypto_type)
        self._store("coldkey", keypair, use_password, overwrite, save_coldkey_to_env, coldkey_password)

    def create_hotkey_from_uri(
        self,
        uri: str,
        use_password: bool = False,
        overwrite: bool = False,
        suppress: bool = True,
        save_hotkey_to_env: bool = False,
        hotkey_password: Optional[str] = None,
        crypto_type: int = 1,
    ) -> None:
        keypair = Keypair.create_from_uri(uri, crypto_type)
        self._store("hotkey", keypair, use_password, overwrite, save_hotkey_to_env, hotkey_password)

    @staticmethod
    def _regenerated(kind: str, mnemonic, seed, json, suppress: bool, crypto_type: int) -> Keypair:
        if mnemonic is not None:
            if not suppress:
                _tell_mnemonic(mnemonic, kind)
            return Keypair.create_from_mnemonic(mnemonic, crypto_type)
        if seed is not None:
            return Keypair.create_from_seed(seed, crypto_type)
        if json is not None:
            return Keypair.create_from_encrypted_json(*json)
        raise KeyFileError(
            f'Generic error: Failed to regenerate {kind}: Generic("Must pass either mnemonic, seed, or json.")'
        )

    def regenerate_coldkey(
        self,
        mnemonic: Optional[str] = None,
        seed: Optional[str] = None,
        json: Optional[tuple[str, str]] = None,
        use_password: bool = True,
        overwrite: bool = False,
        suppress: bool = False,
        save_coldkey_to_env: bool = False,
        coldkey_password: Optional[str] = None,
        crypto_type: int = 1,
    ) -> Wallet:
        keypair = self._regenerated("coldkey", mnemonic, seed, json, suppress, crypto_type)
        return self._store("coldkey", keypair, use_password, overwrite, save_coldkey_to_env, coldkey_password)

    def regenerate_hotkey(
        self,
        mnemonic: Optional[str] = None,
        seed: Optional[str] = None,
        json: Optional[tuple[str, str]] = None,
        use_password: bool = False,
        overwrite: bool = False,
        suppress: bool = False,
        save_hotkey_to_env: bool = False,
        hotkey_password: Optional[str] = None,
        crypto_type: int = 1,
    ) -> Wallet:
        keypair = self._regenerated("hotkey", mnemonic, seed, json, suppress, crypto_type)
        return self._store("hotkey", keypair, use_password, overwrite, save_hotkey_to_env, hotkey_password)

    def regenerate_coldkeypub(
        self,
        ss58_address: Optional[str] = None,
        public_key: Optional[str] = None,
        overwrite: bool = False,
        crypto_type: int = 1,
    ) -> Wallet:
        self.set_coldkeypub(Keypair(ss58_address, public_key, crypto_type=crypto_type), overwrite=overwrite)
        return self

    def regenerate_hotkeypub(
        self,
        ss58_address: Optional[str] = None,
        public_key: Optional[str] = None,
        overwrite: bool = False,
        crypto_type: int = 1,
    ) -> Wallet:
        self.set_hotkeypub(Keypair(ss58_address, public_key, crypto_type=crypto_type), overwrite=overwrite)
        return self


#:names bittensor_wallet.mock get_mock_wallet
def get_mock_wallet(coldkey: Optional[Any] = None, hotkey: Optional[Any] = None) -> Wallet:
    """A wallet for tests: these keys or new ones, not encrypted, in the folder bittensor-wallet uses for it."""
    wallet = Wallet("mock_wallet", "mock", "/tmp/mock_wallet")
    coldkey = coldkey or Keypair.create_from_mnemonic(Keypair.generate_mnemonic())
    hotkey = hotkey or Keypair.create_from_mnemonic(Keypair.generate_mnemonic())
    wallet.set_coldkey(coldkey, encrypt=False, overwrite=True)
    wallet.set_coldkeypub(coldkey, encrypt=False, overwrite=True)
    wallet.set_hotkey(hotkey, encrypt=False, overwrite=True)
    return wallet
