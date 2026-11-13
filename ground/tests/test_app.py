"""The desktop app: formatting, model and replay session without Qt, plus an
offscreen smoke test of the real window (skipped without PySide6)."""

import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path

from spacenav_ground import rawlog
from spacenav_ground.app import formatting as f
from spacenav_ground.app.model import AppModel
from spacenav_ground.core import StationCore
from spacenav_ground.proto import device_link_msgs as dl
from spacenav_ground.proto import radio_msgs as rl

import sample_recording
from fakes import downlink

try:
    import PySide6  # noqa: F401
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


def rx(frame, rssi=-60, snr_q4=20, profile=0):
    return dl.RxFrameEvt(rx_time_us=0, profile=profile, rssi_dbm=rssi, snr_q4=snr_q4, freq_error_hz=0,
                         status=dl.RxStatus.LORA_CRC_OK, frame=frame)


class Formatting(unittest.TestCase):
    def test_unknown_values_are_none(self):
        self.assertIsNone(f.degrees(f.UNKNOWN_I32))
        self.assertIsNone(f.cm_to_m(f.UNKNOWN_I32))
        self.assertIsNone(f.centi_g_to_g(f.UNKNOWN_I16))
        self.assertIsNone(f.temperature_c(f.UNKNOWN_I8))
        self.assertIsNone(f.battery_v(0))
        self.assertEqual(f.fmt(None), f.DASH)
        self.assertAlmostEqual(f.degrees(353466000), 35.3466)
        self.assertEqual(f.fmt(12.345, "{:.1f}", "m"), "12.3 m")

    def test_faults(self):
        self.assertEqual(f.fault_names(0), [])
        self.assertEqual(f.fault_names(0x41), ["IMU", "RADIO"])
        self.assertEqual(f.fault_names(0x80), ["BARO"])
        self.assertEqual(f.fault_names(0x300), ["LOG", "0x200"])
        self.assertTrue(f.has_critical_fault(rl.FaultBits.LOG))
        self.assertTrue(f.has_critical_fault(rl.FaultBits.GPS))
        self.assertFalse(f.has_critical_fault(rl.FaultBits.LOG_SPACE_LOW))

    def test_fix_and_names(self):
        self.assertEqual(f.fix_and_sats((2 << 5) | 11), ("3D", 11))
        self.assertEqual(f.fix_and_sats(0), ("no fix", 0))
        self.assertEqual(f.state_name(3), "ASCENT")
        self.assertEqual(f.state_name(77), "#77")
        self.assertIn("LOCATE_BUZZER", f.message_summary(rl.AckMsg(command=0x22, result=0)))


class Battery(unittest.TestCase):
    def test_soc_and_cells(self):
        from spacenav_ground.app import battery as b
        self.assertEqual(b.soc_percent(4.25), 100)
        self.assertEqual(b.soc_percent(3.0), 0)
        self.assertAlmostEqual(b.soc_percent(3.84), 50)
        self.assertEqual([b.detect_cells(v) for v in (4.2, 3.4, 8.4, 6.6, 12.6, 10.5)], [1, 1, 2, 2, 3, 3])

    def test_time_left(self):
        from spacenav_ground.app import battery as b
        # A 2S pack falling from 7.80 V to 7.70 V over 10 minutes.
        times = [i * 10.0 for i in range(61)]
        volts = [7.80 - 0.10 * i / 60 for i in range(61)]
        e = b.estimate(times, volts)
        self.assertTrue(e.plausible)
        self.assertEqual(e.cells, 2)
        self.assertGreater(e.remaining_s, 0)
        self.assertIn("left", e.summary())
        self.assertIsNone(b.estimate(times[:3], volts[:3]).remaining_s)          # too little data
        self.assertFalse(b.estimate([0.0], [4.98], cells=2).plausible)          # USB power, not a 2S pack
        self.assertIn("not a LiPo", b.estimate([0.0], [4.98], cells=2).summary())
        flat = b.estimate(times, [7.6] * 61)
        self.assertIsNone(flat.remaining_s)
        self.assertIn("not discharging", flat.summary())


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TimeAxisTest(unittest.TestCase):
    def test_clock_labels(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from spacenav_ground.app.panels.plots import TimeAxis
        ax = TimeAxis(orientation="bottom")
        self.assertEqual(ax.tickStrings([0, 60, 125], 1, 5), ["0:00", "1:00", "2:05"])
        self.assertEqual(ax.tickStrings([3600, 5400], 1, 1800), ["1:00:00", "1:30:00"])
        self.assertEqual(ax.tickStrings([1.5], 1, 0.5), ["0:01.5"])
        (major, _), (minor, _) = ax.tickSpacing(0, 3000, 600)
        self.assertIn(major, TimeAxis.STEPS)
        self.assertEqual(major % 60, 0)                         # minutes, not "ks"


class Model(unittest.TestCase):
    def test_series_frames_and_events(self):
        core, model = StationCore(), AppModel()
        core.subscribe(model.on_telemetry)
        flight = rl.FlightMsg(baro_alt=12345, vel_z=f.UNKNOWN_I16, accel_axial=250, lat=353466000, lon=-1178089000,
                              gps_alt=f.UNKNOWN_I32, quat_w=0)
        core.handle_rx_frame(rx(downlink(1, flight, seq=1, state=rl.FlightState.ASCENT)), 100.0)
        for i in range(3):        # an event and its two repeat copies
            core.handle_rx_frame(rx(downlink(1, rl.EventMsg(event=rl.Event.APOGEE, event_count=4), seq=2 + i)), 101.0)
        core.handle_rx_frame(rx(downlink(1, flight, seq=1, state=rl.FlightState.ASCENT)), 102.0)   # duplicate

        v = model.vehicles[1]
        self.assertEqual(list(v.series["baro_alt"].v), [123.45])
        self.assertEqual(list(v.series["accel"].v), [2.5])
        self.assertEqual(len(v.series["vel_z"].v), 0)          # unknown -> not plotted
        self.assertEqual(len(v.series["gps_alt"].v), 0)
        self.assertEqual(list(v.track_lat), [35.3466])
        self.assertEqual(f.state_name(v.state), "STANDBY")   # the last new frame (the event) was sent in STANDBY
        self.assertEqual(model.frames_added, 4)               # duplicate not added
        self.assertEqual([e.name for e in model.events], ["APOGEE"])   # repeats not listed twice
        self.assertIn("(repeat)", model.frames[-1].detail)

    def test_altitude_in_both_frames(self):
        core, model = StationCore(), AppModel()
        core.subscribe(model.on_telemetry)
        # No pad reference yet: only the frame each sensor reports in.
        core.handle_rx_frame(rx(downlink(1, rl.FlightMsg(baro_alt=1000, gps_alt=157000, vel_z=f.UNKNOWN_I16), seq=1)), 99.0)
        status = rl.StatusMsg(gps_alt=156050, baro_alt=20, pad_gps_alt=156000, pad_pressure=84200)
        core.handle_rx_frame(rx(downlink(1, status, seq=2)), 100.0)
        core.handle_rx_frame(rx(downlink(1, rl.FlightMsg(baro_alt=85400, gps_alt=241000, vel_z=f.UNKNOWN_I16), seq=3)), 101.0)
        v = model.vehicles[1]
        self.assertEqual(list(v.series["gps_alt"].v), [1570.0, 1560.5, 2410.0])
        self.assertEqual([round(x, 2) for x in v.series["gps_agl"].v], [0.5, 850.0])
        self.assertEqual(list(v.series["baro_alt"].v), [10.0, 0.2, 854.0])
        self.assertEqual([round(x, 2) for x in v.series["baro_msl"].v], [1560.2, 2414.0])
        self.assertEqual(v.pad_pressure_pa, 84200)

    def test_battery_series(self):
        core, model = StationCore(), AppModel()
        core.subscribe(model.on_telemetry)
        core.handle_rx_frame(rx(downlink(1, rl.StatusMsg(battery_mv=7400), seq=1)), 10.0)
        core.handle_rx_frame(rx(downlink(1, rl.BeaconMsg(battery_mv=0), seq=2)), 11.0)      # 0 = unknown
        core.handle_rx_frame(rx(downlink(1, rl.FlightMsg(battery_mv=7350), seq=3)), 12.0)
        v = model.vehicles[1]
        self.assertEqual(list(v.series["battery"].v), [7.4, 7.35])
        self.assertEqual(list(v.series["battery"].t), [0.0, 2.0])
        self.assertEqual(v.last_rel, 2.0)
        self.assertIn("battery 7.35 V", model.frames[-1].detail)

    def test_modem_events(self):
        model = AppModel()
        model.on_link_event(dl.MSG_RADIO_EVENT, dl.RadioEventEvt(kind=dl.RadioEventKind.PROFILE_CHANGED, value=1,
                                                                cause=dl.RadioEventCause.AUTO_FOLLOW_COUNTDOWN), 5.0)
        model.on_link_event(dl.MSG_HEARTBEAT, dl.DeviceStatus(device_time_us=9), 6.0)
        self.assertEqual(model.events[-1].name, "PROFILE_CHANGED")
        self.assertIn("BEACON", model.events[-1].detail)
        self.assertEqual(model.device_status.device_time_us, 9)


class RawlogEvents(unittest.TestCase):
    def test_event_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.jsonl"
            w = rawlog.RawLogWriter(path)
            ev = dl.TxResultEvt(tx_id=7, result=dl.TxResult.SENT, airtime_calc_us=1, airtime_measured_us=2, tx_end_us=3)
            w.write_event(dl.MSG_TX_RESULT, ev, 1.0)
            w.write_event(dl.MSG_RX_FRAME, rx(b"\x01\x02"), 2.0)
            w.close()
            recs = list(rawlog.iter_records(path))
            self.assertEqual(rawlog.event_from_record(recs[0]), (dl.MSG_TX_RESULT, ev))
            self.assertEqual(rawlog.event_from_record(recs[1])[1].frame, b"\x01\x02")
            self.assertIsNone(rawlog.event_from_record({"event": "from_the_future"}))


class ReplaySessionTest(unittest.IsolatedAsyncioTestCase):
    async def test_instant_replay(self):
        from spacenav_ground.app.sessions import ReplaySession

        class Sink:
            def __init__(self):
                self.telemetry_n, self.started_args, self.ended_reason, self.last_stats = 0, None, None, None
            def telemetry(self, t): self.telemetry_n += 1
            def link_event(self, *a): pass
            def started(self, *a): self.started_args = a
            def device_status(self, s): pass
            def stats(self, s): self.last_stats = s
            def ended(self, r): self.ended_reason = r

        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "s.jsonl")
            n = sample_recording.write(path)
            sink = Sink()
            session = ReplaySession(path, sink, speed=None)
            await session.start()
            await session._task
        self.assertEqual(sink.started_args[2], True)
        self.assertEqual(sink.telemetry_n, n)
        self.assertIn(f"{n} frames", sink.ended_reason)
        self.assertEqual(sink.last_stats["vehicles"][1]["received"], n)
        self.assertEqual(sink.last_stats["vehicles"][1]["lost"], 0)


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class WindowSmoke(unittest.TestCase):
    def test_replay_fills_the_panels(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ["SPACENAV_APP_PROFILE"] = "unittest"
        from PySide6.QtWidgets import QApplication
        from spacenav_ground.app.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "s.jsonl")
            n = sample_recording.write(path)
            win = MainWindow()
            try:
                win.open_recording(path, None)
                deadline = time.time() + 15
                while win.session is not None and time.time() < deadline:
                    app.processEvents()
                    time.sleep(0.01)
                for _ in range(20):
                    app.processEvents()
                win._refresh()
                self.assertIsNone(win.session, "replay didn't finish")
                self.assertEqual(win.vehicle.state.text(), "RECOVERY")
                self.assertEqual(win.link.table.item(0, 1).text(), str(n))
                self.assertEqual(win.vehicle.ident.values["callsign"].text(), "KN6XYZ")
                self.assertEqual(win.frames.table.rowCount(), n)
                self.assertFalse(win.commands.box.isEnabled())
                self.assertIn("APOGEE", [win.events.table.item(r, 2).text() for r in range(win.events.table.rowCount())])
            finally:
                win.close()
                win.settings.clear()

    def test_plot_board(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ["SPACENAV_APP_PROFILE"] = "unittest"
        from PySide6.QtWidgets import QApplication
        from spacenav_ground.app.main_window import MainWindow
        from spacenav_ground.app.panels.plots import DEFAULT_LAYOUT, KINDS

        app = QApplication.instance() or QApplication([])

        def settle():
            for _ in range(30):
                app.processEvents()
                time.sleep(0.005)

        win = MainWindow()
        try:
            win.show()
            win.plots.show_message(None)
            settle()
            board = win.plots.board
            self.assertEqual([d.kind for d in board.docks], list(DEFAULT_LAYOUT))

            # Switch one, remove one, add two.
            board.docks[2].title_bar.kind_chosen.emit("battery")
            self.assertEqual(board.docks[2].kind, "battery")
            self.assertEqual(board.docks[2].windowTitle(), KINDS["battery"].title)
            board.remove_plot(board.docks[3])
            board.add_plot("margin")
            board.add_plot("temperature")
            settle()
            kinds = [d.kind for d in board.docks]
            self.assertEqual(kinds, ["signal", "altitude", "battery", "margin", "temperature"])
            self.assertEqual(len({d.objectName() for d in board.docks}), 5)    # unique names
            win.plots.window_combo.setCurrentIndex(2)

            # Saved and restored - by a fresh window, as at the next start-up.
            saved = win.plots.save()
            win.close()
            settle()
            win = MainWindow()
            win.show()
            win.plots.show_message(None)
            settle()
            self.assertEqual([(d.objectName(), d.kind) for d in win.plots.board.docks],
                             [tuple(p) for p in saved["plots"]])
            self.assertTrue(all(d.isVisible() for d in win.plots.board.docks))
            self.assertEqual(win.plots.window_combo.currentIndex(), 2)
            self.assertEqual(win.plots.board.add_plot("rssi").objectName(), "plot-6")

            # Unusable saved data falls back to the defaults; an empty board shows its hint.
            win.plots.restore({"plots": "garbage"})
            self.assertEqual([d.kind for d in win.plots.board.docks], list(DEFAULT_LAYOUT))
            for d in list(win.plots.board.docks):
                win.plots.board.remove_plot(d)
            settle()
            self.assertTrue(win.plots.board.empty_hint.isVisible())
        finally:
            win.close()
            win.settings.clear()


if __name__ == "__main__":
    unittest.main()
