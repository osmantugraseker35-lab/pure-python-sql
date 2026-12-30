"""Değerlerin bayta çevrilmesi.

İki ayrı biçim var. Satır biçimi kısa yer tutar. Anahtar biçiminde ise baytların
sırası değerlerin sırasıyla aynıdır, böylece B+ ağacı değerleri çözmeden karşılaştırır.
"""

from __future__ import annotations

import struct
from collections.abc import Sequence

from .errors import CorruptError

Value = int | float | str | None

_INT = struct.Struct(">Q")
_REAL = struct.Struct(">d")
_SIGN = 1 << 63

NULL_TAG, INT_TAG, REAL_TAG, TEXT_TAG = 0, 1, 2, 3


def encode_row(values: Sequence[Value]) -> bytes:
    out = bytearray()
    for value in values:
        if value is None:
            out.append(NULL_TAG)
        elif isinstance(value, int):
            out.append(INT_TAG)
            _write_varint(out, value * 2 if value >= 0 else -value * 2 - 1)
        elif isinstance(value, float):
            out.append(REAL_TAG)
            out += _REAL.pack(value)
        else:
            data = value.encode()
            out.append(TEXT_TAG)
            _write_varint(out, len(data))
            out += data
    return bytes(out)


def decode_row(data: bytes) -> tuple[Value, ...]:
    values: list[Value] = []
    at = 0
    try:
        while at < len(data):
            tag = data[at]
            at += 1
            if tag == NULL_TAG:
                values.append(None)
            elif tag == INT_TAG:
                raw, at = _read_varint(data, at)
                values.append(-(raw + 1) // 2 if raw & 1 else raw // 2)
            elif tag == REAL_TAG:
                values.append(_REAL.unpack_from(data, at)[0])
                at += 8
            elif tag == TEXT_TAG:
                size, at = _read_varint(data, at)
                values.append(data[at : at + size].decode())
                at += size
            else:
                raise ValueError("bilinmeyen değer türü")
    except (IndexError, ValueError, struct.error) as error:
        raise CorruptError("Satır okunamadı.") from error
    return tuple(values)


def _write_varint(out: bytearray, value: int) -> None:
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)


def _read_varint(data: bytes, at: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        byte = data[at]
        at += 1
        result |= (byte & 0x7F) << shift
        if byte < 0x80:
            return result, at
        shift += 7


def encode_key(values: Sequence[Value]) -> bytes:
    return b"".join(map(_encode_key_part, values))


def _encode_key_part(value: Value) -> bytes:
    if value is None:
        return bytes((NULL_TAG,))
    if isinstance(value, int):
        # İşaret biti ters çevrilince eksi sayılar artılardan önce gelir.
        return bytes((INT_TAG,)) + _INT.pack(value + _SIGN)
    if isinstance(value, float):
        bits: int = _INT.unpack(_REAL.pack(value + 0.0))[0]
        # Eksi kesirlerde büyük mutlak değer daha küçüktür, bütün bitler çevrilir.
        bits = bits ^ (2 * _SIGN - 1) if bits & _SIGN else bits | _SIGN
        return bytes((REAL_TAG,)) + _INT.pack(bits)
    # Metin 00 00 ile biter. İçindeki 00 baytı 00 FF yazılır ki bitişle karışmasın.
    return bytes((TEXT_TAG,)) + value.encode().replace(b"\0", b"\0\xff") + b"\0\0"


def encode_rowid(rowid: int) -> bytes:
    return _INT.pack(rowid + _SIGN)


def decode_rowid(data: bytes) -> int:
    return int(_INT.unpack(data[-8:])[0]) - _SIGN


def after_prefix(prefix: bytes) -> bytes | None:
    """Bu önekle başlayan bütün anahtarlardan büyük en küçük anahtar."""
    trimmed = prefix.rstrip(b"\xff")
    return trimmed[:-1] + bytes((trimmed[-1] + 1,)) if trimmed else None
