"""Turning protocol values into text for people. Pure Python - no Qt."""

from __future__ import annotations

from ..proto import device_link_msgs as dl
from ..proto import radio_msgs as rl

UNKNOWN_I32 = -(2 ** 31)
UNKNOWN_I16 = -(2 ** 15)
UNKNOWN_I8 = -128
DASH = "—"

# Faults that block arming - mirrors CRITICAL_FAULT_MASK in common/core/health.c.
CRITICAL_FAULTS = (rl.FaultBits.IMU | rl.FaultBits.GPS | rl.FaultBits.FLASH_NOT_RESPONDING |
                   rl.FaultBits.FLASH_ID_MISMATCH | rl.FaultBits.LOG_SPACE_FULL | rl.FaultBits.RADIO |
                   rl.FaultBits.BARO | rl.FaultBits.LOG)

FIX_NAMES = {rl.FixType.NONE: "no fix", rl.FixType.FIX_2D: "2D", rl.FixType.FIX_3D: "3D", rl.FixType.DGPS: "DGPS"}


def _name(enum_cls, value) -> str:
    try:
        return enum_cls(value).name
    except ValueError:
        return f"#{value}"


def state_name(v: int) -> str:
    return _name(rl.FlightState, v)


def event_name(v: int) -> str:
    return _name(rl.Event, v)


def command_name(v: int) -> str:
    return _name(rl.Command, v)


def ack_result_name(v: int) -> str:
    return _name(rl.AckResult, v)


def profile_name(v: int) -> str:
    return _name(rl.Profile, v)


def radio_state_name(v: int) -> str:
    return _name(dl.RadioState, v)


def rest_mode_name(v: int) -> str:
    return _name(dl.RestMode, v)


def device_type_name(v: int) -> str:
    return _name(dl.DeviceType, v)


def flag_names(flag_cls, mask: int) -> list[str]:
    names, rest = [], mask
    for member in flag_cls:
        if mask & member.value:
            names.append(member.name)
            rest &= ~member.value
    if rest:
        names.append(f"0x{rest:X}")
    return names


def fault_names(mask: int) -> list[str]:
    return flag_names(rl.FaultBits, mask)


def has_critical_fault(mask: int) -> bool:
    return bool(mask & CRITICAL_FAULTS)


def capability_names(mask: int) -> list[str]:
    return flag_names(dl.Capability, mask)


# ---------------------------------------------------------------- unit conversions (None = unknown)

def degrees(v: int) -> float | None:
    return None if v == UNKNOWN_I32 else v / 1e7


def cm_to_m(v: int) -> float | None:
    return None if v == UNKNOWN_I32 else v / 100.0


def dm_s_to_m_s(v: int) -> float | None:
    return None if v == UNKNOWN_I16 else v / 10.0


def centi_g_to_g(v: int) -> float | None:
    return None if v == UNKNOWN_I16 else v / 100.0


def temperature_c(v: int) -> int | None:
    return None if v == UNKNOWN_I8 else v


def battery_v(mv: int) -> float | None:
    return None if mv == 0 else mv / 1000.0


def fix_and_sats(b: int) -> tuple[str, int]:
    return FIX_NAMES.get(b >> 5, f"#{b >> 5}"), b & 0x1F


def gps_age_s(v: int) -> float | None:
    return None if v == 255 else v / 100.0


def tenths_s(v: int) -> float | None:
    return None if v == 0xFFFF else v / 10.0


def fmt(v, spec: str = "{:.1f}", unit: str = "") -> str:
    if v is None:
        return DASH
    return spec.format(v) + (f" {unit}" if unit else "")


def fmt_age(seconds: float | None) -> str:
    if seconds is None:
        return "never"
    if seconds < 1:
        return "just now"
    if seconds < 120:
        return f"{seconds:.0f} s ago"
    return f"{seconds / 60:.0f} min ago"


def message_summary(msg) -> str:
    """A one-line, human summary of a decoded radio message for the frame log."""
    if msg is None:
        return "(unknown message type)"
    if isinstance(msg, rl.StatusMsg):
        fix, sats = fix_and_sats(msg.gps_fix_sats)
        faults = ",".join(fault_names(msg.faults)) or "none"
        return (f"faults {faults}, gps {fix}/{sats} sats, temp {fmt(temperature_c(msg.temperature), '{}', '°C')}, "
                f"log free {msg.log_free_pct if msg.log_free_pct != 255 else DASH}%, "
                f"battery {fmt(battery_v(msg.battery_mv), '{:.2f}', 'V')}, "
                f"pad {fmt(cm_to_m(msg.pad_gps_alt), '{:.1f}', 'm MSL')}")
    if isinstance(msg, rl.FlightMsg):
        return (f"alt {fmt(cm_to_m(msg.gps_alt), '{:.1f}', 'm')} (gps) / {fmt(cm_to_m(msg.baro_alt), '{:.1f}', 'm')} (baro), "
                f"accel {fmt(centi_g_to_g(msg.accel_axial), '{:.2f}', 'g')}, battery {fmt(battery_v(msg.battery_mv), '{:.2f}', 'V')}, "
                f"events {','.join(flag_names(rl.EventBits, msg.events)) or 'none'}")
    if isinstance(msg, rl.BeaconMsg):
        return (f"pos {fmt(degrees(msg.lat), '{:.6f}')}, {fmt(degrees(msg.lon), '{:.6f}')}, "
                f"landed {msg.time_since_landing} s ago, battery {fmt(battery_v(msg.battery_mv), '{:.2f}', 'V')}")
    if isinstance(msg, rl.SummaryMsg):
        return (f"apogee {fmt(cm_to_m(msg.apogee), '{:.1f}', 'm')}, max accel {fmt(centi_g_to_g(msg.max_accel), '{:.2f}', 'g')}, "
                f"t apogee {fmt(tenths_s(msg.t_apogee), '{:.1f}', 's')}")
    if isinstance(msg, rl.EventMsg):
        return f"{event_name(msg.event)} (#{msg.event_count}) value {msg.value}"
    if isinstance(msg, rl.AckMsg):
        return f"{command_name(msg.command)} -> {ack_result_name(msg.result)} (cmd seq {msg.ack_seq})"
    if isinstance(msg, rl.IdMsg):
        return f"callsign {msg.callsign or DASH}, fw {msg.fw_version >> 8}.{msg.fw_version & 0xFF}"
    if isinstance(msg, rl.TestMsg):
        return f"test #{msg.test_seq}, {len(msg.padding)} B padding"
    return type(msg).__name__
