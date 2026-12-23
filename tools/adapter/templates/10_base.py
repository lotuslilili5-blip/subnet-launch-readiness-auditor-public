
# ---- core/settings.py

#:take core/settings.py *
if not (READ_ONLY or _ON_V10):
    WALLETS_DIR.mkdir(parents=True, exist_ok=True)
    MINERS_DIR.mkdir(parents=True, exist_ok=True)


# ---- core/errors.py

#:names async_substrate_interface.errors BlockNotFound ExtrinsicNotFound MaxRetriesExceeded StateDiscardedError StorageFunctionNotFound SubstrateRequestException
try:
    from async_substrate_interface.errors import (
        BlockNotFound,
        ExtrinsicNotFound,
        MaxRetriesExceeded,
        StateDiscardedError,
        StorageFunctionNotFound,
        SubstrateRequestException,
    )
except ImportError:

    class SubstrateRequestException(Exception):
        pass

    class MaxRetriesExceeded(SubstrateRequestException):
        pass

    class StateDiscardedError(SubstrateRequestException):
        def __init__(self, block_hash: str):
            self.block_hash = block_hash
            super().__init__(
                f"State discarded for {block_hash}. This indicates the block is too old, and you should "
                "instead make this request using an archive node."
            )

    class StorageFunctionNotFound(ValueError):
        pass

    class BlockNotFound(Exception):
        pass

    class ExtrinsicNotFound(Exception):
        pass


#:names bittensor_wallet.errors WalletError KeyFileError PasswordError ConfigurationError
class WalletError(Exception):
    pass


class KeyFileError(Exception):
    pass


class PasswordError(Exception):
    pass


class ConfigurationError(Exception):
    pass


#:take core/errors.py *


# ---- core/config.py

#:take core/config.py *


# ---- Addresses (scalecodec.utils.ss58)

#:names utils/__init__.py ss58_encode ss58_decode hex_to_bytes
#:names utils/balance.py fixed_to_float FixedPoint
_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def ss58_encode(address: Union[str, bytes, bytearray], ss58_format: int = 42) -> str:
    if not 0 <= ss58_format <= 16383 or ss58_format in (46, 47):
        raise ValueError("Invalid value for ss58_format")
    if isinstance(address, str):
        address = bytes.fromhex(address.removeprefix("0x"))
    elif not isinstance(address, (bytes, bytearray)):
        raise TypeError("address must be bytes, bytearray, or hex str")
    if len(address) not in (1, 2, 4, 8, 32, 33):
        raise ValueError("Invalid length for address")
    if ss58_format < 64:
        prefix = bytes([ss58_format])
    else:
        prefix = bytes([ss58_format >> 2 & 0b11_1111 | 0b100_0000, ss58_format >> 8 | (ss58_format & 0b11) << 6])
    data = prefix + bytes(address)
    data += hashlib.blake2b(b"SS58PRE" + data).digest()[: 2 if len(address) >= 32 else 1]
    number, text = int.from_bytes(data, "big"), ""
    while number:
        number, digit = divmod(number, 58)
        text = _BASE58[digit] + text
    return "1" * (len(data) - len(data.lstrip(b"\0"))) + text


def ss58_decode(address: str, valid_ss58_format: Optional[int] = None) -> str:
    if address.startswith("0x"):
        return address
    if address == "":
        raise ValueError("Empty address provided")
    number = 0
    for char in address.encode("ascii").decode():
        digit = _BASE58.find(char)
        if digit < 0:
            raise ValueError(f"Invalid character {char!r}")
        number = number * 58 + digit
    data = number.to_bytes((number.bit_length() + 7) // 8, "big")
    data = b"\0" * (len(address) - len(address.lstrip("1"))) + data
    if data[0] & 0b0100_0000:
        width = 2
        ss58_format = ((data[0] & 0b0011_1111) << 2) | (data[1] >> 6) | ((data[1] & 0b0011_1111) << 8)
    else:
        width, ss58_format = 1, data[0]
    if ss58_format in (46, 47):
        raise ValueError(f"{ss58_format} is a reserved SS58 format")
    if valid_ss58_format is not None and ss58_format != valid_ss58_format:
        raise ValueError("Invalid SS58 format")
    lengths = {3: 1, 4: 1, 6: 1, 10: 1, 5: 2, 7: 2, 11: 2, 34 + width: 2, 35 + width: 2}
    lengths.update({8: 3, 12: 3, 9: 4, 13: 4, 14: 5, 15: 6, 16: 7, 17: 8})
    if len(data) not in lengths:
        raise ValueError("Invalid address length")
    size = lengths[len(data)]
    if hashlib.blake2b(b"SS58PRE" + data[:-size]).digest()[:size] != data[-size:]:
        raise ValueError("Invalid checksum")
    return data[width:-size].hex()


def _is_valid_ss58_address(value: str, valid_ss58_format: Optional[int] = None) -> bool:
    if value.startswith("0x"):
        return False
    try:
        ss58_decode(value, valid_ss58_format=valid_ss58_format)
    except ValueError:
        return False
    return True


def hex_to_bytes(hex_str: str) -> bytes:
    return bytes.fromhex(hex_str.removeprefix("0x"))


# ---- Fixed-point numbers (scalecodec.utils.math)


class FixedPoint(TypedDict):
    bits: int


def fixed_to_decimal(value: Union[int, FixedPoint, dict], frac_bits: int = 64) -> decimal.Decimal:
    if isinstance(value, dict) and "mantissa" in value:
        return decimal.Decimal(int(value["mantissa"])).scaleb(int(value["exponent"]))
    whole, part = divmod(int(value["bits"] if isinstance(value, dict) else value), 1 << frac_bits)
    return decimal.Decimal(whole) + decimal.Decimal(part) / decimal.Decimal(1 << frac_bits)


def fixed_to_float(value: Union[int, FixedPoint, dict], frac_bits: int = 64) -> float:
    if isinstance(value, dict) and "mantissa" in value:
        return float(fixed_to_decimal(value))
    whole, part = divmod(int(value["bits"] if isinstance(value, dict) else value), 1 << frac_bits)
    return whole + part / (1 << frac_bits)
