"""The ground station service (runs on the ground station's Raspberry Pi).

It owns the radio modem, records everything it receives, and serves it to
any number of clients (the desktop app, the `spacenav` command) over a
WebSocket. Clients send commands through it; the station signs them with
the vehicle key it holds. Later it also drives the antenna tracker.

  protocol.py  the client <-> station messages (JSON over WebSocket)
  server.py    the station itself
  client.py    the client side, used by the app and the CLI
  service.py   the `spacenav-station` command (config file, logging)
  modem.py     finding and holding the modem's link port
  gps.py       the station's own GPS receiver; nmea.py parses its output
  geo.py       pointing: azimuth / elevation / range to a vehicle
  clock.py     setting the Pi's clock (it has no battery-backed clock)

The full description is docs/ground-station-service.md.
"""
