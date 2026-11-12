"""SpaceNav ground software.

Layers, bottom up:
  proto/          generated message codecs (tools/protogen from schema/)
  cobs, radio_frame, auth
                  framing and command authentication, matching the firmware
  device_link     asyncio client for a device's binary USB link
  core            StationCore: decoding, link statistics, command tracking
  rawlog          append-only log of everything received, and replay
  cli             command-line tools
"""

__version__ = "0.3.0"
