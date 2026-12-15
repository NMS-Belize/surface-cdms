"""Station decoder registry and interval validation for LRGS."""
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from wx.decoders import nesa, sat_tx325

# Register equipment modules here. Database decoder names must match exactly.
DECODER_MAP = {
    'NESA': nesa,
    'SAT_TX325': sat_tx325,
}

CODES = {
    'G': 'Good transmission', '?': 'Parity error', 'M': 'Expected transmission missing',
    'D': 'Duplicate transmission', 'T': 'Outside assigned time', 'U': 'Unexpected transmission',
    'W': 'Wrong channel', 'A': 'Address corrected', 'B': 'Unknown address',
    'I': 'Invalid address', 'N': 'Incomplete platform configuration', 'Q': 'Poor reception',
    'E': 'End of transmission missing', 'F': 'Near interference',
}


class ConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class Profile:
    format_id: int
    interval_id: int
    seconds: int
    interval_lookup_table: Mapping[str, int]


def profile(name, mappings):
    if name not in DECODER_MAP:
        raise ConfigurationError('Select a registered decoder for this association.')
    module = DECODER_MAP[name]
    fmt, variables = module.LRGS_FORMAT_ID, module.ELEMENTS
    keys = {str(i) for i in range(1, len(variables) + 1)}
    seen = set()
    intervals = set()
    for key, interval, seconds in mappings:
        key = str(key)
        if key not in keys:
            continue
        if key in seen or not interval or not seconds or seconds <= 0:
            raise ConfigurationError(f'Check format {fmt}, mapping {key} for a duplicate or invalid interval.')
        seen.add(key)
        intervals.add((interval, seconds))
    if keys - seen:
        missing = ', '.join(sorted(keys - seen, key=int))
        raise ConfigurationError(f'Format {fmt} needs interval mappings for positions {missing}.')
    if len(intervals) != 1:
        raise ConfigurationError(f'Format {fmt} has mixed intervals. Check the station configuration.')
    interval_id, seconds = intervals.pop()
    return Profile(fmt, interval_id, seconds, MappingProxyType(dict.fromkeys(keys, seconds)))
