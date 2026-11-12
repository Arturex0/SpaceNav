"""Client <-> station messages: JSON objects over a WebSocket, one per
WebSocket message, each with a "type". docs/ground-station-service.md has
the full description; in short:

station -> client
  hello    sent first: station identity, protocol version, the modem (if
           any), whether this client may send commands
  history  after `subscribe`: earlier records, oldest first, in chunks
  record   one device link event as it happens, in the raw log format
           (spacenav_ground.rawlog) - an `rx_frame` is a received radio frame
  modem    the modem was connected or disconnected
  status   once a second: clock, GPS, recording, clients, pointing, tracker
  tracker_status  the antenna tracker's live state, 10 times a second
  reply    the answer to a client request, matched by its "id"

client -> station
  subscribe  {"since": t | null}: start the record stream, beginning with
             the history newer than t (null: all the station still holds)
  command    {"id", "vehicle", "words": ["locate", "on"]}: sign and send a
             vehicle command (same words as `spacenav command`)
  device     {"id", "request": "set_profile", "fields": {"profile": 1}}:
             one of DEVICE_REQUESTS, passed to the modem
  set_time   {"id", "unix": t}: the client's clock, used if the station
             has nothing better (no internet, no GPS fix)
  tracker    {"id", "action": ..., ...}: the antenna tracker - enable, stop,
             home, jog, goto, point, set_position, calibrate_north, follow,
             probe, get_config, set_config, save_config, drivers, status
  settings   {"id", "values": {...} | null}: read (null) or change the
             station settings (tracker calibration, follow, manual position)
  station    {"id", "action": "restart"}: restart the station service
"""

from __future__ import annotations

import dataclasses
import json
from enum import IntEnum

from ..proto import device_link_msgs as dl

PROTOCOL_VERSION = 1
DEFAULT_PORT = 8765

HELLO, HISTORY, RECORD, MODEM, STATUS, REPLY = "hello", "history", "record", "modem", "status", "reply"
TRACKER_STATUS = "tracker_status"
SUBSCRIBE, COMMAND, DEVICE, SET_TIME = "subscribe", "command", "device", "set_time"
TRACKER, SETTINGS, STATION = "tracker", "settings", "station"

# Tracker actions anyone may use; the rest need command rights.
TRACKER_READ_ONLY = {"status", "get_config", "drivers"}

HISTORY_CHUNK = 500          # records per history message

# Modem requests a client may make, by name: (message type, request class).
# Deliberately not everything - raw TRANSMIT and the bootloader stay local.
DEVICE_REQUESTS: dict[str, tuple[int, type | None]] = {
    "get_status": (dl.MSG_GET_STATUS, None),
    "reset_stats": (dl.MSG_RESET_STATS, None),
    "set_profile": (dl.MSG_SET_PROFILE, dl.SetProfileReq),
    "set_tx_power": (dl.MSG_SET_TX_POWER, dl.SetTxPowerReq),
    "set_auto_follow": (dl.MSG_SET_AUTO_FOLLOW, dl.SetAutoFollowReq),
    "reboot": (dl.MSG_REBOOT, None),             # the station adds the magic number itself
}
DEVICE_REQUEST_NAMES = {msg_type: name for name, (msg_type, _) in DEVICE_REQUESTS.items()}

# Reply error kinds, so clients can react without parsing the text.
E_NOT_ALLOWED = "not_allowed"      # this client may only watch
E_NO_MODEM = "no_modem"
E_NO_KEY = "no_key"                # the station has no vehicle key
E_BAD_REQUEST = "bad_request"
E_TIMEOUT = "timeout"              # the vehicle never acknowledged
E_FAILED = "failed"                # anything else


def encode(msg: dict) -> str:
    return json.dumps(msg, separators=(",", ":"))


def decode(text: str | bytes) -> dict:
    msg = json.loads(text)
    if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
        raise ValueError("not a station message")
    return msg


def to_jsonable(obj) -> dict:
    """A generated message (dataclass) as a JSON-friendly dict: bytes as hex,
    enums as their numbers."""
    out = {}
    for f in dataclasses.fields(obj):
        v = getattr(obj, f.name)
        if isinstance(v, (bytes, bytearray)):
            v = v.hex()
        elif isinstance(v, IntEnum):
            v = int(v)
        out[f.name] = v
    return out


def from_jsonable(cls, d: dict):
    """The inverse of to_jsonable(). Unknown keys are ignored; missing ones
    raise (KeyError), so a malformed message never half-builds a request."""
    kwargs = {}
    for f in dataclasses.fields(cls):
        v = d[f.name]
        kwargs[f.name] = bytes.fromhex(v) if f.type == "bytes" else v
    return cls(**kwargs)


def info_to_dict(info: dl.GetInfoResp | None) -> dict | None:
    return None if info is None else to_jsonable(info)


def info_from_dict(d: dict | None) -> dl.GetInfoResp | None:
    return None if d is None else from_jsonable(dl.GetInfoResp, d)


def station_url(address: str) -> str:
    """"spacenav-gs", "192.168.4.1:9000" or a full ws:// URL -> a ws:// URL."""
    if "://" in address:
        return address
    host, _, port = address.rpartition(":") if address.count(":") == 1 else (address, "", "")
    return f"ws://{host}:{port or DEFAULT_PORT}"
