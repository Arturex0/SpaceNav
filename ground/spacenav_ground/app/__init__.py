"""The SpaceNav desktop ground app (PySide6 + pyqtgraph).

Layers:
  formatting, model   pure Python - telemetry -> display values and time series
  sessions            live device link or replay, running on the asyncio thread
  bridge              owns the asyncio thread, turns session callbacks into Qt signals
  panels, main_window the UI

Run with `spacenav-app` (or `python -m spacenav_ground.app`). Guide: docs/app.md.
"""
