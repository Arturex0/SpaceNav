"""Test doubles: a fake device speaking the device link over a
MemoryTransport, and a fake vehicle applying the same uplink rules as the
flight computer (command_auth.c / uplink.c)."""

from __future__ import annotations

import asyncio

from spacenav_ground import auth, radio_frame
from spacenav_ground.device_link import Deframer, MemoryTransport, encode_frame
from spacenav_ground.proto import device_link_msgs as dl
from spacenav_ground.proto import radio_msgs as rl


class FakeDevice:
    """Answers device link requests; emits events on demand."""

    def __init__(self, transport: MemoryTransport, *, link_major: int = dl.PROTO_MAJOR) -> None:
        self.t = transport
        self.link_major = link_major
        self.deframer = Deframer()
        self.event_seq = 0
        self.transmits: list[dl.TransmitReq] = []
        self.on_transmit = None          # callback(TransmitReq)
        self.silent = False              # stop answering requests
        self.task = asyncio.create_task(self._run())
        self.next_tx_id = 1

    async def _run(self) -> None:
        while True:
            data = await self.t.read()
            if not data:
                return
            for header, payload in self.deframer.feed(data):
                if not self.silent:
                    await self._handle(header, payload)

    async def _respond(self, header: dl.Header, payload: bytes = b"", error: int | None = None) -> None:
        flags = dl.HeaderFlags.RESPONSE
        if error is not None:
            flags |= dl.HeaderFlags.ERROR
            payload = dl.ErrorPayload(code=error).encode()
        await self.t.write(encode_frame(dl.Header(type=header.type, flags=flags, seq=header.seq), payload))

    async def _handle(self, header: dl.Header, payload: bytes) -> None:
        if header.type == dl.MSG_GET_INFO:
            info = dl.GetInfoResp(device_type=dl.DeviceType.MODEM, fw_version=0x0002,
                                  link_major=self.link_major, link_minor=0, radio_major=1, radio_minor=0,
                                  unique_id=bytes(range(8)), capabilities=dl.Capability.RADIO, max_message=512)
            await self._respond(header, info.encode())
        elif header.type == dl.MSG_PING:
            req = dl.PingReq.decode(payload)
            await self._respond(header, dl.PingResp(host_time=req.host_time, device_time_us=123456).encode())
        elif header.type == dl.MSG_GET_STATUS:
            await self._respond(header, dl.DeviceStatus(device_time_us=5).encode())
        elif header.type == dl.MSG_TRANSMIT:
            req = dl.TransmitReq.decode(payload)
            self.transmits.append(req)
            await self._respond(header, dl.TransmitResp(tx_id=self.next_tx_id).encode())
            self.next_tx_id += 1
            if self.on_transmit:
                self.on_transmit(req)
        elif header.type == dl.MSG_REBOOT:
            req = dl.RebootReq.decode(payload)
            self.reboots = getattr(self, "reboots", 0) + 1
            await self._respond(header, error=None if req.magic == 0x52424F54 else dl.Error.BAD_PARAM)
        elif header.type == dl.MSG_SET_PROFILE:
            req = dl.SetProfileReq.decode(payload)
            if req.profile > 1:
                await self._respond(header, error=dl.Error.BAD_PARAM)
            else:
                await self._respond(header)
        else:
            await self._respond(header, error=dl.Error.UNKNOWN_TYPE)

    async def emit(self, msg_type: int, event, *, skip_seq: int = 0) -> None:
        self.event_seq = (self.event_seq + skip_seq) & 0xFFFF
        await self.t.write(encode_frame(dl.Header(type=msg_type, flags=0, seq=self.event_seq), event.encode()))
        self.event_seq = (self.event_seq + 1) & 0xFFFF

    async def emit_frame(self, frame: bytes, *, rssi: int = -80, snr_q4: int = 20, lora_ok: bool = True) -> None:
        status = (dl.RxStatus.LORA_CRC_OK if lora_ok else dl.RxStatus.FORWARDED_BAD)
        await self.emit(dl.MSG_RX_FRAME, dl.RxFrameEvt(
            rx_time_us=1000, profile=0, rssi_dbm=rssi, snr_q4=snr_q4, freq_error_hz=-150,
            status=status, frame=frame))


def downlink(vehicle_id: int, msg, *, seq: int, boot: int = 1, state: int = rl.FlightState.STANDBY,
             flags: int | None = None) -> bytes:
    header = rl.FrameHeader(version=rl.PROTO_MAJOR, type=_type_of(msg), vehicle_id=vehicle_id,
                            flags=radio_frame.make_flags(radio_frame.DIR_DOWN, 0) if flags is None else flags,
                            seq=seq, boot=boot, time_ms=seq * 1000, state=state)
    return radio_frame.build(header, msg.encode())


def _type_of(msg) -> int:
    for t, cls in rl.MESSAGES.items():
        if isinstance(msg, cls):
            return t
    raise ValueError(f"not a radio message: {msg!r}")


class FakeVehicle:
    """The flight computer's uplink rules, in Python: MAC over nonce +
    frame, retry cache of 4, half-window replay check, two-step arming."""

    def __init__(self, key: bytes, *, vehicle_id: int = 1, nonce: int = 0xCAFEF00D) -> None:
        self.key = key
        self.vehicle_id = vehicle_id
        self.nonce = nonce
        self.last_seq: int | None = None
        self.cache: dict[int, bytes] = {}
        self.cache_order: list[int] = []
        self.executed: list[int] = []
        self.drop_acks = 0               # lose this many ACKs on the way back
        self.arm_token: int | None = None
        self.armed = False
        self.seq = 0

    def status_frame(self) -> bytes:
        self.seq += 1
        return downlink(self.vehicle_id, rl.StatusMsg(session_nonce=self.nonce, lat=-2147483648,
                                                       lon=-2147483648, gps_alt=-2147483648,
                                                       baro_alt=-2147483648, temperature=-128,
                                                       uplink_rssi=-32768, log_free_pct=255),
                        seq=self.seq)

    def _ack(self, seq: int, command: int, result: int, data: bytes = b"") -> bytes:
        return rl.AckMsg(ack_seq=seq, command=command, result=result, data=data).encode()

    def handle(self, frame_bytes: bytes) -> bytes | None:
        """Returns the downlink ACK frame for an uplink COMMAND frame, or None."""
        frame = radio_frame.parse(frame_bytes)
        h = frame.header
        if frame.direction != radio_frame.DIR_UP or h.vehicle_id != self.vehicle_id or h.type != rl.MSG_COMMAND:
            return None
        cmd = rl.CommandMsg.decode(frame.payload)
        if len(frame.payload) != 2 + len(cmd.args) + auth.MAC_LEN:
            return None
        covered = frame_bytes[:radio_frame.HEADER_SIZE + len(frame.payload) - auth.MAC_LEN]

        if auth.compute_mac(self.key, self.nonce, covered) != cmd.mac:
            ack = self._ack(h.seq, cmd.command, rl.AckResult.AUTH_FAILED)
        elif h.seq in self.cache:
            ack = self.cache[h.seq]
        elif self.last_seq is not None and not (0 < ((h.seq - self.last_seq) & 0xFFFF) <= 32767):
            return None
        else:
            ack = self._execute(h.seq, cmd)
            self.last_seq = h.seq
            self.cache[h.seq] = ack
            self.cache_order.append(h.seq)
            if len(self.cache_order) > 4:
                self.cache.pop(self.cache_order.pop(0), None)

        if self.drop_acks > 0:
            self.drop_acks -= 1
            return None
        self.seq += 1
        return downlink(self.vehicle_id, rl.AckMsg.decode(ack), seq=self.seq)

    def _execute(self, seq: int, cmd: rl.CommandMsg) -> bytes:
        self.executed.append(cmd.command)
        if cmd.command == rl.Command.ARM_REQUEST:
            self.arm_token = 0x1234ABCD
            return self._ack(seq, cmd.command, rl.AckResult.PENDING_CONFIRM,
                             rl.AckArmToken(token=self.arm_token).encode())
        if cmd.command == rl.Command.ARM_CONFIRM:
            token = rl.ArgsArmConfirm.decode(cmd.args).token
            ok = self.arm_token is not None and token == self.arm_token
            self.arm_token = None
            self.armed = ok
            return self._ack(seq, cmd.command, rl.AckResult.OK if ok else rl.AckResult.BAD_ARGS)
        return self._ack(seq, cmd.command, rl.AckResult.OK)


def wire_vehicle(device: FakeDevice, vehicle: FakeVehicle) -> None:
    """TRANSMIT requests reach the vehicle; its ACKs come back as RX_FRAME events."""
    def on_tx(req: dl.TransmitReq) -> None:
        ack = vehicle.handle(req.frame)
        if ack is not None:
            asyncio.get_running_loop().create_task(device.emit_frame(ack))
    device.on_transmit = on_tx


__all__ = ["FakeDevice", "FakeVehicle", "downlink", "wire_vehicle"]
