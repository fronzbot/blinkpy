"""Handles immis livestream."""

import asyncio
import logging
import urllib.parse
import ssl
from dataclasses import dataclass, field
from collections.abc import AsyncIterator
from blinkpy import api

_LOGGER = logging.getLogger(__name__)

# IMMI wire protocol constants.
_IMMI_HEADER_LEN = 9
_TS_SYNC_BYTE = 0x47
_SERIAL_MAX_LENGTH = 16
_TOKEN_MAX_LENGTH = 64
_CONN_ID_MAX_LENGTH = 16


def _first(response: dict, *keys, default=None):
    """Return the first present key (supports snake_case and camelCase)."""
    for key in keys:
        if response.get(key) is not None:
            return response.get(key)
    return default


@dataclass
class LiveViewSessionInfo:
    """Full LiveView session state (nothing thrown away).

    Mirrors the fields returned when a LiveView session is created, so
    callers can manage polling, continuation and teardown themselves.
    """

    server: str
    liveview_token: str | None = None
    command_id: int | None = None
    parent_command_id: int | None = None
    polling_interval: int = 1
    session_duration: int | None = None
    continue_interval: int | None = None
    continue_warning: int | None = None
    extended_duration: int | None = None
    liveview_type: str | None = None
    is_multi_client: bool = False
    is_first_joiner: bool = False
    video_id: int | None = None
    media_id: int | None = None
    join_available: bool | None = None
    join_state: str | None = None
    options: dict | None = field(default=None)

    @classmethod
    def from_response(cls, response: dict) -> "LiveViewSessionInfo":
        """Build from a liveview API response (snake_case or camelCase)."""
        return cls(
            server=response["server"],
            liveview_token=_first(response, "liveview_token", "liveViewToken", "token"),
            command_id=_first(response, "command_id", "commandId"),
            parent_command_id=_first(response, "parent_command_id", "parentCommandId"),
            polling_interval=_first(
                response, "polling_interval", "pollingIntervalInSeconds", default=1
            ),
            session_duration=_first(response, "duration", "sessionDuration"),
            continue_interval=_first(response, "continue_interval", "continueInterval"),
            continue_warning=_first(response, "continue_warning", "continueWarning"),
            extended_duration=_first(response, "extended_duration", "extendedDuration"),
            liveview_type=_first(response, "type", "liveViewType"),
            is_multi_client=bool(
                _first(
                    response,
                    "is_mclv",
                    "is_multi_client_live_view",
                    "isMultiClientLiveViewSession",
                    default=False,
                )
            ),
            is_first_joiner=bool(
                _first(response, "first_joiner", "isFirstJoiner", default=False)
            ),
            video_id=_first(response, "video_id", "videoId"),
            media_id=_first(response, "media_id", "mediaId"),
            join_available=_first(response, "join_available", "joinAvailable"),
            join_state=_first(response, "join_state", "joinState"),
            options=response.get("options"),
        )

    @property
    def joined_existing(self) -> bool:
        """True when this response joined a session another client started.

        join_available is ignored: new sessions can report it too.
        """
        return self.is_multi_client and not self.is_first_joiner


class BlinkLiveStream:
    """Class to initialize individual stream."""

    # Reference: https://github.com/amattu2/blink-liveview-middleware

    def __init__(self, camera, response):
        """Initialize BlinkLiveStream."""
        self.camera = camera
        self.info = LiveViewSessionInfo.from_response(response)
        # Backward-compatible attribute access.
        self.command_id = self.info.command_id
        self.polling_interval = self.info.polling_interval
        self.liveview_token = self.info.liveview_token
        self.target = urllib.parse.urlparse(self.info.server)
        self.server = None
        self.clients = []
        self.target_reader = None
        self.target_writer = None
        self._closed = False
        self._stopped = False
        self._command_done = False
        self._done_lock = asyncio.Lock()
        self._tasks = []

    def add_auth_header_string_field(self, auth_header, field_string, max_length):
        """Add string field to authentication header."""
        _LOGGER.debug("Field string: %s", field_string)
        field_bytes = field_string.encode("utf-8")[:max_length]
        field_bytes = field_bytes.ljust(max_length, b"\x00")
        _LOGGER.debug("Field bytes: %s", field_bytes)
        field_length = len(field_bytes).to_bytes(4, byteorder="big")
        _LOGGER.debug("Field length: %s (%d)", field_length, len(field_length))
        auth_header.extend(field_length)
        auth_header.extend(field_bytes)

    def get_auth_header(self):
        """Get authentication header."""
        auth_header = bytearray()

        # Magic number (4 bytes)
        # fmt: off
        magic_number = [
            0x00, 0x00, 0x00, 0x28, # Magic number (4 bytes)
        ]
        # fmt: on
        auth_header.extend(magic_number)
        # Total packet length: 4 bytes

        # Device Serial field (4-byte length prefix, 16 serial bytes)
        serial = self.camera.serial
        self.add_auth_header_string_field(auth_header, serial, _SERIAL_MAX_LENGTH)
        # Total packet length: 24 bytes

        # Client ID field (4 bytes)
        client_id = urllib.parse.parse_qs(self.target.query).get("client_id", [0])[0]
        _LOGGER.debug("Client ID: %s", client_id)
        client_id_field = int(client_id).to_bytes(4, byteorder="big")
        _LOGGER.debug("Client ID field: %s (%d)", client_id_field, len(client_id_field))
        auth_header.extend(client_id_field)
        # Total packet length: 28 bytes

        # Static field (2 bytes)
        # fmt: off
        static_field = [
            0x01, 0x08, # Static value (2 bytes)
        ]
        # fmt: on
        auth_header.extend(static_field)
        # Total packet length: 30 bytes

        # Auth Token field (4-byte length prefix, 64-byte token).
        # Walnut Player.setAuthToken(liveview_token) -> IMMIStreamSource.
        # Do not log the token value itself. Fall back to nulls only
        # for backward compat (old captures had no token).
        token = self.liveview_token or ""
        token_bytes = token.encode("utf-8")[:_TOKEN_MAX_LENGTH]
        token_bytes = token_bytes.ljust(_TOKEN_MAX_LENGTH, b"\x00")
        _LOGGER.debug(
            "Auth token length: %d (padded to %d)",
            len(token.encode("utf-8")[:_TOKEN_MAX_LENGTH]),
            _TOKEN_MAX_LENGTH,
        )
        auth_header.extend(len(token_bytes).to_bytes(4, byteorder="big"))
        auth_header.extend(token_bytes)
        # Total packet length: 98 bytes

        # Connection ID field (4-byte length prefix, 16 connection ID bytes)
        conn_id = self.target.path.split("/")[-1].split("__")[0]
        self.add_auth_header_string_field(auth_header, conn_id, _CONN_ID_MAX_LENGTH)
        # Total packet length: 118 bytes

        # Trailer (static 4-byte trailer)
        # fmt: off
        trailer_static = [
            0x00, 0x00, 0x00, 0x01,
        ]
        # fmt: on
        auth_header.extend(trailer_static)
        # Total packet length: 122 bytes

        _LOGGER.debug("Auth header length: %d", len(auth_header))
        return auth_header

    async def start(self, host="127.0.0.1", port=None):
        """Start the stream."""
        self.server = await asyncio.start_server(self.join, host, port)
        return self.server

    @property
    def socket(self):
        """Return the socket."""
        return self.server.sockets[0]

    @property
    def url(self):
        """Return the URL of the stream."""
        sockname = self.socket.getsockname()
        return f"tcp://{sockname[0]}:{sockname[1]}"

    @property
    def is_serving(self):
        """Check if the stream is active."""
        return self.server and self.server.is_serving()

    @property
    def is_joinable(self):
        """Check if new clients can still join the stream.

        A stream that is not connected to the target yet can be joined, so
        clients can join before feed() starts. Once the stream was closed or
        stopped, or the target ended the connection, it cannot be joined
        anymore and a new LiveView session is needed.
        """
        if self._closed or self._stopped:
            return False
        if self.target_writer is None:
            return True
        return not (
            self.target_writer.is_closing()
            or (self.target_reader is not None and self.target_reader.at_eof())
        )

    async def feed(self):
        """Connect to and stream from the target server."""
        try:
            await self.auth()
            await asyncio.gather(self.recv(), self.send(), self.poll())
        except Exception:
            _LOGGER.exception("Error while handling stream")
        finally:
            # Close all connections
            _LOGGER.debug("Streaming was aborted, stopping server")
            self.stop()

    async def auth(self):
        """Connect to and authenticate with the target server."""
        ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE
        self.target_reader, self.target_writer = await asyncio.open_connection(
            self.target.hostname, self.target.port, ssl=ssl_context
        )

        auth_header = self.get_auth_header()
        self.target_writer.write(auth_header)
        await self.target_writer.drain()

    async def _read_packet(self):
        """Read one IMMI packet, return (msgtype, payload) or (None, None)."""
        header = await self.target_reader.readexactly(_IMMI_HEADER_LEN)
        msgtype = header[0]
        payload_length = int.from_bytes(header[5:9], byteorder="big")
        if payload_length <= 0:
            _LOGGER.debug("Invalid payload length: %d", payload_length)
            return None, None
        payload = await self.target_reader.readexactly(payload_length)
        return msgtype, payload

    async def iter_mpegts(self) -> AsyncIterator[bytes]:
        """Yield raw MPEG-TS payloads (no TCP proxy needed).

        Owns the full session: authenticate, run keepalive/latency and
        command polling in the background (relays drop silent consumers),
        stream until cancelled or the relay ends, then mark done::

            async with camera.liveview() as stream:
                async for chunk in stream.iter_mpegts():
                    ...
        """
        await self.auth()
        self._tasks = [
            asyncio.create_task(self.send()),
            asyncio.create_task(self.poll()),
        ]
        try:
            # NOTE: do not exit when the poller finishes; only EOF (or
            # cancellation) ends iteration. poll() marks command/done itself.
            while not self.target_reader.at_eof():
                try:
                    msgtype, payload = await self._read_packet()
                except asyncio.IncompleteReadError:
                    break
                except ssl.SSLError as err:
                    if err.reason != "APPLICATION_DATA_AFTER_CLOSE_NOTIFY":
                        _LOGGER.exception("SSL error while receiving data")
                    break
                except OSError:
                    break
                if payload is None or msgtype != 0x00:
                    continue
                if not payload or payload[0] != _TS_SYNC_BYTE:
                    continue
                yield payload
                await asyncio.sleep(0)
        finally:
            await self._cancel_tasks()
            await self.aclose()

    async def _cancel_tasks(self):
        """Cancel the background tasks and wait for them to finish."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _mark_command_done(self):
        """Mark the LiveView command done, once per session."""
        if self._command_done or self.command_id is None:
            return
        async with self._done_lock:
            if self._command_done or self.command_id is None:
                return
            response = await api.request_command_done(
                self.camera.sync.blink, self.camera.network_id, self.command_id
            )
            self._command_done = True
            _LOGGER.debug("Command done response: %s", response)

    async def aclose(self):
        """Close target connection and mark the LiveView command done."""
        if self._closed:
            return
        self._closed = True
        await self._cancel_tasks()
        try:
            if self.target_writer and not self.target_writer.is_closing():
                self.target_writer.close()
        finally:
            try:
                await self._mark_command_done()
            except Exception:
                _LOGGER.debug("command/done failed", exc_info=True)
            self.stop()

    async def __aenter__(self) -> "BlinkLiveStream":
        """Enter async context (connection opens on first use)."""
        return self

    async def __aexit__(self, exc_type, exc, tb):
        """Guarantee teardown: sockets, server, command/done."""
        await self.aclose()

    async def join(self, client_reader, client_writer):
        """Join client to the stream."""
        # Client connected
        self.clients.append(client_writer)

        try:
            while not client_writer.is_closing():
                # Read data from the client
                data = await client_reader.read(1024)
                if not data:
                    _LOGGER.debug("Client disconnected")
                    break

                # Yield control to the event loop
                await asyncio.sleep(0)
        except ConnectionResetError:
            _LOGGER.debug("Client connection reset")
        except Exception:
            _LOGGER.exception("Error while handling client")
        finally:
            # Client disconnecting
            if client_writer in self.clients:
                self.clients.remove(client_writer)
            if not client_writer.is_closing():
                client_writer.close()

            # If no clients are connected, stop everything
            if not self.clients:
                _LOGGER.debug("Last client disconnected, stopping server")
                self.stop()

    async def recv(self):
        """Copy data from one reader to multiple writers."""
        try:
            _LOGGER.debug("Starting copy from target to clients")
            while not self.target_reader.at_eof():
                # Read header from the target server
                try:
                    data = await self.target_reader.readexactly(9)
                except asyncio.IncompleteReadError as err:
                    _LOGGER.warning(
                        "Insufficient data for header: %d bytes, expected 9",
                        len(err.partial),
                    )
                    break

                # Handle the 9-byte IMMI protocol header
                msgtype = data[0]
                sequence = int.from_bytes(data[1:5], byteorder="big")
                payload_length = int.from_bytes(data[5:9], byteorder="big")
                _LOGGER.debug(
                    "Received packet: msgtype=%d, sequence=%d, payload_length=%d",
                    msgtype,
                    sequence,
                    payload_length,
                )

                # Skip packets with invalid payload length
                if payload_length <= 0:
                    _LOGGER.debug("Invalid payload length: %d", payload_length)
                    continue

                # Read payload from the target server
                try:
                    data = await self.target_reader.readexactly(payload_length)
                except asyncio.IncompleteReadError as err:
                    _LOGGER.warning(
                        "Insufficient data for payload: %d bytes, expected %d",
                        len(err.partial),
                        payload_length,
                    )
                    break

                # Skip packets other than msgtype 0x00 (regular video stream)
                if msgtype != 0x00:
                    _LOGGER.debug("Skipping unsupported msgtype %d", msgtype)
                    continue

                # Skip video payloads missing 0x47 (transport stream packet start)
                if data[0] != 0x47:
                    _LOGGER.debug("Skipping video payload missing 0x47 at start")
                    continue

                # Send data to all connected clients
                _LOGGER.debug("Sending %d bytes to clients", len(data))
                for writer in list(self.clients):
                    if not writer.is_closing():
                        try:
                            writer.write(data)
                            await writer.drain()
                        except (ConnectionResetError, BrokenPipeError, OSError):
                            _LOGGER.debug("Client write failed, removing client")
                            if writer in self.clients:
                                self.clients.remove(writer)
                            if not writer.is_closing():
                                writer.close()

                # Yield control to the event loop
                await asyncio.sleep(0)
        except ssl.SSLError as e:
            if e.reason != "APPLICATION_DATA_AFTER_CLOSE_NOTIFY":
                _LOGGER.exception("SSL error while receiving data")
        except Exception:
            _LOGGER.exception("Error while receiving data")
        finally:
            # Abort sending by closing the target writer
            self.target_writer.close()
            _LOGGER.debug("Receiving was aborted, aborting sending")

    async def send(self):
        """Send keep-alive and latency-stats messages to the server."""
        # fmt: off
        latency_stats_packet = [
            # [1-byte msgtype, 4-byte sequence (static 1000), 4-byte payload length]
            0x12, 0x00, 0x00, 0x03, 0xe8, 0x00, 0x00, 0x00, 0x18, # 9-byte header
            0x00, 0x00, 0x00, 0x00, # 4-byte audioAverageLatencyInMS
            0x00, 0x00, 0x00, 0x00, # 4-byte audioMaxLatencyInMS
            0x00, 0x00, # 2-byte audioFramesPresented
            0x00, 0x00, # 2-byte audioFramesDropped
            0x00, 0x00, 0x00, 0x00, # 4-byte videoAverageLatencyInMS
            0x00, 0x00, 0x00, 0x00, # 4-byte videoMaxLatencyInMS
            0x00, 0x00, # 2-byte videoFramesPresented
            0x00, 0x00, # 2-byte videoFramesDropped
        ]
        # fmt: on
        every10s = 0
        sequence = 0
        try:
            while not self.target_writer.is_closing():
                if (every10s % 10) == 0:
                    every10s = 0
                    sequence += 1
                    sequence_bytes = sequence.to_bytes(4, byteorder="big")

                    # fmt: off
                    keepalive_packet = [
                        # [1-byte msgtype, 4-byte sequence, 4-byte payload length]
                        0x0A, *sequence_bytes, 0x00, 0x00, 0x00, 0x00, # 9-byte header
                        # no payload, just the header
                    ]
                    # fmt: on

                    # Send keep-alive packet to the target server
                    _LOGGER.debug("Sending keep-alive packet")
                    self.target_writer.write(bytearray(keepalive_packet))
                    await self.target_writer.drain()

                # Send latency-stats packet to the target server
                _LOGGER.debug("Sending latency-stats packet")
                self.target_writer.write(bytearray(latency_stats_packet))
                await self.target_writer.drain()

                # Yield and sleep for the latency-stats interval
                every10s += 1
                await asyncio.sleep(1)
        except Exception:
            _LOGGER.exception("Error while sending keep-alive or latency-stats")
        finally:
            # Abort receiving by closing the target reader
            self.target_reader.feed_eof()
            _LOGGER.debug("Sending was aborted, aborting receiving")

    async def poll(self):
        """Poll the command API for the stream."""
        if self.command_id is None:
            return
        try:
            while not self.target_reader.at_eof():
                _LOGGER.debug("Polling command API")
                response = await api.request_command_status(
                    self.camera.sync.blink, self.camera.network_id, self.command_id
                )
                _LOGGER.debug("Polling response: %s", response)

                if not response:
                    _LOGGER.warning("Polling command API returned empty response")
                    await asyncio.sleep(self.polling_interval)
                    continue

                # Check if the response is successful
                if response.get("status_code", 0) != 908:
                    _LOGGER.error("Polling command API failed: %s", response)
                    break

                # Check if the command is still running
                for commands in response.get("commands", []):
                    if commands.get("id") == self.command_id:
                        _LOGGER.debug("Command %d state found", self.command_id)
                        state_condition = commands.get("state_condition")
                        _LOGGER.debug("Command state condition: %s", state_condition)
                        state_stage = commands.get("state_stage")
                        _LOGGER.debug("Command state stage: %s", state_stage)
                        if state_condition in ("new", "running"):
                            break
                        else:
                            return

                # Sleep and yield for the polling interval
                await asyncio.sleep(self.polling_interval)
        except Exception:
            _LOGGER.exception("Error while polling command API")
        finally:
            _LOGGER.debug("Done polling command API")
            await self._mark_command_done()

    def stop(self):
        """Stop the stream."""
        self._stopped = True
        # Close all connections
        _LOGGER.debug("Stopping server, closing remaining connections")
        if self.server and self.server.is_serving():
            _LOGGER.debug("Closing listen server")
            self.server.close()
        if self.target_writer and not self.target_writer.is_closing():
            _LOGGER.debug("Closing target writer")
            self.target_writer.close()
        for writer in self.clients:
            if not writer.is_closing():
                _LOGGER.debug("Closing client writer")
                writer.close()
        _LOGGER.debug("All remaining connections closed")
