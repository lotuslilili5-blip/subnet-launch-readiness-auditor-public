

# ---- utils/balance.py

#:take utils/balance.py *


# ---- utils/networking.py


def _ip_text(value: Union[int, str]) -> str:
    """An address as netaddr writes it, which for IPv6 is the C library's way."""
    address = ipaddress.ip_address(value)
    if address.version == 4:
        return str(address)
    return socket.inet_ntop(socket.AF_INET6, address.packed)


def _fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=30) as reply:
        return reply.read().decode()


#:take utils/networking.py *


# ---- utils/epoch_schedule.py

#:take utils/epoch_schedule.py *


# ---- utils/__init__.py

#:take utils/__init__.py *


# ---- utils/weight_utils.py


def _scale_u16s(values: list) -> bytes:
    """A SCALE Vec<u16>: a compact length, then two bytes per value."""
    size = len(values)
    if size < 64:
        head = (size << 2).to_bytes(1, "little")
    elif size < 1 << 14:
        head = (size << 2 | 1).to_bytes(2, "little")
    else:
        head = (size << 2 | 2).to_bytes(4, "little")
    return head + b"".join(value.to_bytes(2, "little") for value in values)



#:take utils/weight_utils.py *
