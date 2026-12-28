"""Tests for BlinkLiveStream class."""

import asyncio
import ssl
import urllib.parse
from unittest import mock
from unittest import IsolatedAsyncioTestCase

from blinkpy.blinkpy import Blink
from blinkpy.helpers.util import BlinkURLHandler
from blinkpy.sync_module import BlinkSyncModule
from blinkpy.camera import BlinkCameraMini
from blinkpy.livestream import BlinkLiveStream, LiveViewSessionInfo

from .test_api import COMMAND_DONE


@mock.patch("blinkpy.auth.Auth.query", return_value={})
class TestBlinkLiveStream(IsolatedAsyncioTestCase):
    """Test BlinkLiveStream functions in blinkpy."""

    def setUp(self):
        """Set up Blink module."""
        self.blink = Blink(session=mock.Mock())
        self.blink.urls = BlinkURLHandler("test")
        self.blink.sync["test"] = BlinkSyncModule(self.blink, "test", 1234, [])
        self.camera = BlinkCameraMini(self.blink.sync["test"])
        self.camera.name = "test_camera"
        self.camera.camera_id = "5678"
        self.camera.network_id = "1234"
        self.camera.serial = "PONLMKJIHGFED"
        self.blink.sync["test"].cameras["test_camera"] = self.camera

        # Mock response for livestream initialization
        self.livestream_response = {
            "command_id": 987654321,
            "join_available": True,
            "join_state": "available",
            "server": "immis://1.2.3.4:443/ABCDEFGHIJKML__IMDS_1234567812345678?client_id=123456",
            "duration": 300,
            "extended_duration": 5400,
            "continue_interval": 300,
            "continue_warning": 0,
            "polling_interval": 15,
            "submit_logs": True,
            "new_command": True,
            "media_id": None,
            "options": {"poor_connection": False},
            "liveview_token": "abcdefghijklmnopqrstuv",
        }

        self.livestream = BlinkLiveStream(self.camera, self.livestream_response)

        self.command_status_response = {
            "status_code": 908,
            "commands": [
                {
                    "id": self.livestream.command_id,
                    "state_condition": "running",
                    "state_stage": "vs",
                }
            ],
        }

    def tearDown(self):
        """Clean up after test."""
        self.blink = None
        self.camera = None
        self.livestream = None

    def test_livestream_init(self, mock_resp):
        """Test BlinkLiveStream initialization."""
        self.assertEqual(self.livestream.camera, self.camera)
        self.assertEqual(self.livestream.command_id, 987654321)
        self.assertEqual(self.livestream.polling_interval, 15)
        self.assertEqual(self.livestream.liveview_token, "abcdefghijklmnopqrstuv")
        self.assertIsInstance(self.livestream.target, urllib.parse.ParseResult)
        self.assertEqual(self.livestream.target.hostname, "1.2.3.4")
        self.assertEqual(self.livestream.target.port, 443)
        self.assertIsNone(self.livestream.server)
        self.assertEqual(self.livestream.clients, [])
        self.assertIsNone(self.livestream.target_reader)
        self.assertIsNone(self.livestream.target_writer)

    def test_get_auth_header(self, mock_resp):
        """Test authentication header generation."""
        auth_header = self.livestream.get_auth_header()

        # Check that auth header is a bytearray
        self.assertIsInstance(auth_header, bytearray)

        # Check expected length (122 bytes according to comments in code)
        self.assertEqual(len(auth_header), 122)

        # Check magic number at start (4 bytes: 0x00, 0x00, 0x00, 0x28)
        self.assertEqual(auth_header[0:4], bytearray([0x00, 0x00, 0x00, 0x28]))

        # Check camera serial length field at position 4-7
        expected_serial_length = (16).to_bytes(4, byteorder="big")
        self.assertEqual(auth_header[4:8], expected_serial_length)

        # Check camera serial at position 8-23
        expected_serial = b"PONLMKJIHGFED\x00\x00\x00"
        self.assertEqual(auth_header[8:24], expected_serial)

        # Check client ID field at position 24-27
        expected_client_id = (123456).to_bytes(4, byteorder="big")
        self.assertEqual(auth_header[24:28], expected_client_id)

        # Check auth token length field at position 30-33
        expected_token_length = (64).to_bytes(4, byteorder="big")
        self.assertEqual(auth_header[30:34], expected_token_length)

        # Check auth token at position 34-97 (liveview_token, null-padded)
        expected_token = b"abcdefghijklmnopqrstuv" + b"\x00" * 42
        self.assertEqual(auth_header[34:98], expected_token)

        # Check connection ID length field at position 98-101
        expected_connection_id_length = (16).to_bytes(4, byteorder="big")
        self.assertEqual(auth_header[98:102], expected_connection_id_length)

        # Check connection ID at position 102-117
        expected_connection_id = b"ABCDEFGHIJKML\x00\x00\x00"
        self.assertEqual(auth_header[102:118], expected_connection_id)

        # Check static trailer at end (4 bytes: 0x00, 0x00, 0x00, 0x01)
        self.assertEqual(auth_header[-4:], bytearray([0x00, 0x00, 0x00, 0x01]))

    def test_get_auth_header_no_token_fallback(self, mock_resp):
        """Test auth header falls back to null token when missing."""
        response = dict(self.livestream_response)
        response.pop("liveview_token")
        livestream = BlinkLiveStream(self.camera, response)

        self.assertIsNone(livestream.liveview_token)
        auth_header = livestream.get_auth_header()

        self.assertEqual(len(auth_header), 122)
        self.assertEqual(auth_header[30:34], (64).to_bytes(4, byteorder="big"))
        self.assertEqual(auth_header[34:98], b"\x00" * 64)

    def test_get_auth_header_camelcase_token(self, mock_resp):
        """Test auth header accepts camelCase liveViewToken key."""
        response = dict(self.livestream_response)
        response.pop("liveview_token")
        response["liveViewToken"] = "CAMELCASETOKEN"
        livestream = BlinkLiveStream(self.camera, response)

        self.assertEqual(livestream.liveview_token, "CAMELCASETOKEN")
        auth_header = livestream.get_auth_header()

        self.assertEqual(len(auth_header), 122)
        expected_token = b"CAMELCASETOKEN" + b"\x00" * 50
        self.assertEqual(auth_header[34:98], expected_token)

    async def test_start(self, mock_resp):
        """Test starting the server."""
        with mock.patch("asyncio.start_server") as mock_start_server:
            mock_server = mock.Mock()
            mock_start_server.return_value = mock_server

            result = await self.livestream.start()

            mock_start_server.assert_called_once_with(
                self.livestream.join, "127.0.0.1", None
            )
            self.assertEqual(result, mock_server)
            self.assertEqual(self.livestream.server, mock_server)

    def test_socket_property(self, mock_resp):
        """Test socket property."""
        mock_socket = mock.Mock()
        mock_server = mock.Mock()
        mock_server.sockets = [mock_socket]
        self.livestream.server = mock_server

        self.assertEqual(self.livestream.socket, mock_socket)

    def test_url_property(self, mock_resp):
        """Test URL property."""
        mock_socket = mock.Mock()
        mock_socket.getsockname.return_value = ("127.0.0.1", 8080)
        mock_server = mock.Mock()
        mock_server.sockets = [mock_socket]
        self.livestream.server = mock_server

        expected_url = "tcp://127.0.0.1:8080"
        self.assertEqual(self.livestream.url, expected_url)

    def test_is_serving_property(self, mock_resp):
        """Test is_serving property."""
        # Test when server is None
        self.livestream.server = None
        self.assertFalse(self.livestream.is_serving)

        # Test when server exists and is serving
        mock_server = mock.Mock()
        mock_server.is_serving.return_value = True
        self.livestream.server = mock_server
        self.assertTrue(self.livestream.is_serving)

        # Test when server exists but is not serving
        mock_server.is_serving.return_value = False
        self.assertFalse(self.livestream.is_serving)

    def test_is_joinable_property(self, mock_resp):
        """Test is_joinable property."""
        # Not connected to the target yet
        self.assertTrue(self.livestream.is_joinable)

        # Connected to the target
        mock_reader = mock.Mock()
        mock_reader.at_eof.return_value = False
        mock_writer = mock.Mock()
        mock_writer.is_closing.return_value = False
        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock_writer
        self.assertTrue(self.livestream.is_joinable)

        # Target ended the connection
        mock_reader.at_eof.return_value = True
        self.assertFalse(self.livestream.is_joinable)

        # Target connection closed, e.g. by stop()
        mock_reader.at_eof.return_value = False
        mock_writer.is_closing.return_value = True
        self.assertFalse(self.livestream.is_joinable)

    def test_is_joinable_after_stop(self, mock_resp):
        """Test a stopped stream cannot be joined, even before it connected."""
        self.livestream.stop()
        self.assertFalse(self.livestream.is_joinable)

    @mock.patch("blinkpy.api.request_command_done")
    async def test_aclose_after_stop_marks_done(self, mock_done, mock_resp):
        """Test aclose still marks the command done after stop."""
        mock_done.return_value = mock.Mock()
        self.livestream.stop()
        await self.livestream.aclose()
        mock_done.assert_called_once()

    async def test_is_joinable_after_aclose(self, mock_resp):
        """Test a closed stream cannot be joined, even before it connected."""
        with mock.patch.object(self.livestream, "_mark_command_done"):
            await self.livestream.aclose()
        self.assertFalse(self.livestream.is_joinable)

    @mock.patch("asyncio.open_connection")
    @mock.patch("ssl.SSLContext")
    @mock.patch("blinkpy.api.request_command_status")
    async def test_feed_success(
        self, mock_command_status, mock_ssl_context, mock_open_connection, mock_resp
    ):
        """Test successful feed method."""
        # Mock SSL context
        mock_ssl = mock.Mock()
        mock_ssl_context.return_value = mock_ssl

        # Mock connection
        mock_reader = mock.Mock()
        mock_writer = mock.Mock()
        mock_writer.drain = mock.AsyncMock()
        mock_open_connection.return_value = (mock_reader, mock_writer)

        # Mock successful command status
        mock_command_status.return_value = self.command_status_response

        # Mock coroutines to avoid actual execution
        with (
            mock.patch.object(self.livestream, "recv", new_callable=mock.AsyncMock),
            mock.patch.object(self.livestream, "send", new_callable=mock.AsyncMock),
            mock.patch.object(self.livestream, "poll", new_callable=mock.AsyncMock),
            mock.patch.object(self.livestream, "stop") as mock_stop,
        ):
            await self.livestream.feed()

            # Verify SSL context setup
            mock_ssl_context.assert_called_once_with(ssl.PROTOCOL_TLS_CLIENT)
            self.assertFalse(mock_ssl.check_hostname)
            self.assertEqual(mock_ssl.verify_mode, ssl.CERT_NONE)

            # Verify connection was opened
            mock_open_connection.assert_called_once_with(
                self.livestream.target.hostname,
                self.livestream.target.port,
                ssl=mock_ssl,
            )

            # Verify auth header was sent
            mock_writer.write.assert_called_once()
            mock_writer.drain.assert_called_once()

            # Verify stop was called
            mock_stop.assert_called_once()

    @mock.patch("asyncio.open_connection")
    @mock.patch("ssl.SSLContext")
    @mock.patch("blinkpy.api.request_command_status")
    async def test_feed_failure(
        self, mock_command_status, mock_ssl_context, mock_open_connection, mock_resp
    ):
        """Test successful feed method."""
        # Mock SSL context
        mock_ssl = mock.Mock()
        mock_ssl_context.return_value = mock_ssl

        # Mock connection
        mock_reader = mock.Mock()
        mock_writer = mock.Mock()
        mock_writer.drain = mock.AsyncMock()
        mock_open_connection.return_value = (mock_reader, mock_writer)

        # Mock successful command status
        mock_command_status.return_value = self.command_status_response

        # Mock coroutines to avoid actual execution
        with (
            mock.patch("logging.Logger.exception") as mock_logger,
            mock.patch("asyncio.gather", new_callable=mock.AsyncMock) as mock_gather,
            mock.patch.object(self.livestream, "recv", new_callable=mock.Mock),
            mock.patch.object(self.livestream, "send", new_callable=mock.Mock),
            mock.patch.object(self.livestream, "poll", new_callable=mock.Mock),
            mock.patch.object(self.livestream, "stop") as mock_stop,
        ):
            # Simulate an exception in the gather call
            mock_gather.side_effect = Exception("Test exception")
            await self.livestream.feed()

            # Verify exception was logged
            mock_logger.assert_called_once()

            # Verify stop was called
            mock_stop.assert_called_once()

    async def test_join_client_connect_disconnect(self, mock_resp):
        """Test client joining and disconnecting."""
        mock_reader = mock.Mock()
        mock_writer = mock.Mock()

        # Mock client reading data then disconnecting
        mock_reader.readexactly = mock.AsyncMock()
        mock_reader.readexactly.side_effect = [b"test_data", b""]
        mock_writer.is_closing.return_value = False

        # Start the join coroutine
        await self.livestream.join(mock_reader, mock_writer)

        # Verify client was added and removed
        self.assertEqual(len(self.livestream.clients), 0)
        mock_writer.close.assert_called_once()

    async def test_join_connection_reset(self, mock_resp):
        """Test client connection reset during join."""
        mock_reader = mock.Mock()
        mock_writer = mock.Mock()

        # Mock connection reset error
        mock_reader.readexactly = mock.AsyncMock()
        mock_reader.readexactly.side_effect = ConnectionResetError()
        mock_writer.is_closing.return_value = False

        with mock.patch.object(self.livestream, "stop") as mock_stop:
            await self.livestream.join(mock_reader, mock_writer)

            # Verify client was removed and stop was called
            self.assertEqual(len(self.livestream.clients), 0)
            mock_writer.close.assert_called_once()
            mock_stop.assert_called_once()

    async def test_join_general_exception_logging(self, mock_resp):
        """Test general exception logging in join method."""
        mock_reader = mock.Mock()
        mock_writer = mock.Mock()

        # Mock general exception (not ConnectionResetError)
        mock_reader.readexactly = mock.AsyncMock()
        mock_reader.readexactly.side_effect = ValueError("Test join exception")
        mock_writer.is_closing.return_value = False

        with (
            mock.patch("logging.Logger.exception") as mock_logger,
            mock.patch.object(self.livestream, "stop") as mock_stop,
        ):
            await self.livestream.join(mock_reader, mock_writer)

            # Verify exception was logged
            mock_logger.assert_called_once_with("Error while handling client")

            # Verify client was removed and stop was called
            self.assertEqual(len(self.livestream.clients), 0)
            mock_writer.close.assert_called_once()
            mock_stop.assert_called_once()

    async def test_recv_valid_packet(self, mock_resp):
        """Test receiving valid video packets."""
        mock_reader = mock.Mock()
        mock_client = mock.Mock()

        # Mock valid IMMI protocol header and payload
        header_data = bytearray(
            [
                0x00,  # msgtype (video stream)
                0x00,
                0x00,
                0x00,
                0x01,  # sequence
                0x00,
                0x00,
                0x00,
                0xBC,  # payload_length (188 bytes)
            ]
        )

        # Mock payload starting with 0x47 (transport stream packet start)
        payload_data = bytearray([0x47] + [0x00] * 187)  # 188 bytes total

        mock_reader.readexactly = mock.AsyncMock()
        mock_reader.readexactly.side_effect = [
            header_data,
            payload_data,
            asyncio.IncompleteReadError(b"", 9),
        ]
        mock_reader.at_eof.side_effect = [False, False, True]
        mock_client.is_closing.return_value = False
        mock_client.write = mock.Mock()
        mock_client.drain = mock.AsyncMock()

        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock.Mock()
        self.livestream.clients = [mock_client]

        await self.livestream.recv()

        # Verify data was written to client
        mock_client.write.assert_called_with(payload_data)
        mock_client.drain.assert_called()

    async def test_recv_invalid_msgtype(self, mock_resp):
        """Test receiving packet with invalid message type."""
        mock_reader = mock.Mock()
        mock_client = mock.Mock()

        # Mock header with invalid msgtype (not 0x00)
        header_data_invalid = bytearray(
            [
                0x01,  # invalid msgtype
                0x00,
                0x00,
                0x00,
                0x01,  # sequence
                0x00,
                0x00,
                0x00,
                0xBC,  # payload_length (188 bytes)
            ]
        )

        payload_data = bytearray([0x47] + [0x00] * 187)  # 188 bytes total

        mock_reader.readexactly = mock.AsyncMock()
        mock_reader.readexactly.side_effect = [
            header_data_invalid,
            payload_data,
            asyncio.IncompleteReadError(b"", 9),
        ]
        mock_reader.at_eof.side_effect = [False, False, True]

        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock.Mock()
        self.livestream.clients = [mock_client]

        await self.livestream.recv()

        # Verify data was not written to client (invalid msgtype)
        mock_client.write.assert_not_called()

    async def test_recv_incomplete_header(self, mock_resp):
        """Test receiving packet with incomplete header."""
        mock_reader = mock.Mock()
        mock_client = mock.Mock()

        # Simulate reading incomplete header
        mock_reader.readexactly = mock.AsyncMock()
        mock_reader.readexactly.side_effect = [asyncio.IncompleteReadError(b"short", 9)]
        mock_reader.at_eof.side_effect = [False, True]

        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock.Mock()
        self.livestream.clients = [mock_client]

        # Should not raise exception, just log a warning message
        with mock.patch("logging.Logger.warning") as mock_logger:
            await self.livestream.recv()

            # Verify that a warning message was logged
            mock_logger.assert_called_once()

        # Verify no data was written to client (incomplete header)
        mock_client.write.assert_not_called()

    async def test_recv_empty_payload_skipped(self, mock_resp):
        """Test skipping packet with empty payload."""
        mock_reader = mock.Mock()
        mock_client = mock.Mock()

        # Mock valid IMMI protocol header and empty payload
        header_data_empty = bytearray(
            [
                0x00,  # msgtype (video stream)
                0x00,
                0x00,
                0x00,
                0x01,  # sequence
                0x00,
                0x00,
                0x00,
                0x00,  # payload_length (0 bytes)
            ]
        )

        # Mock valid IMMI protocol header and payload
        header_data = bytearray(
            [
                0x00,  # msgtype (video stream)
                0x00,
                0x00,
                0x00,
                0x01,  # sequence
                0x00,
                0x00,
                0x00,
                0xBC,  # payload_length (188 bytes)
            ]
        )

        mock_reader.readexactly = mock.AsyncMock()
        mock_reader.readexactly.side_effect = [
            header_data_empty,
            header_data,
            asyncio.IncompleteReadError(b"short", 188),
        ]
        mock_reader.at_eof.side_effect = [False, False, True]

        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock.Mock()
        self.livestream.clients = [mock_client]

        # Should not raise exception, just log a warning message
        with mock.patch("logging.Logger.warning") as mock_logger:
            await self.livestream.recv()

            # Verify that a warning message was logged
            mock_logger.assert_called_once()

        # Verify that the first payload read was skipped (empty payload)
        self.assertEqual(mock_reader.readexactly.call_count, 3)  # odd number of reads

        # Verify no data was written to client (incomplete header)
        mock_client.write.assert_not_called()

    async def test_recv_invalid_stream_marker(self, mock_resp):
        """Test receiving invalid video packets."""
        mock_reader = mock.Mock()
        mock_client = mock.Mock()

        # Mock valid IMMI protocol header and payload
        header_data = bytearray(
            [
                0x00,  # msgtype (video stream)
                0x00,
                0x00,
                0x00,
                0x01,  # sequence
                0x00,
                0x00,
                0x00,
                0xBC,  # payload_length (188 bytes)
            ]
        )

        # Mock payload starting with 0x42 (invalid transport stream packet start)
        payload_data = bytearray([0x42] + [0x00] * 187)  # 188 bytes total

        mock_reader.readexactly = mock.AsyncMock()
        mock_reader.readexactly.side_effect = [
            header_data,
            payload_data,
            asyncio.IncompleteReadError(b"", 9),
        ]
        mock_reader.at_eof.side_effect = [False, False, True]
        mock_client.is_closing.return_value = False
        mock_client.write = mock.Mock()
        mock_client.drain = mock.AsyncMock()

        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock.Mock()
        self.livestream.clients = [mock_client]

        await self.livestream.recv()

        # Verify no data was written to client (incomplete header)
        mock_client.write.assert_not_called()

    async def test_send_keepalive_and_latency(self, mock_resp):
        """Test sending keep-alive and latency-stats packets."""
        mock_writer = mock.Mock()

        # Stop after 2 iterations
        mock_writer.is_closing.side_effect = [False, False, True]
        mock_writer.write = mock.Mock()
        mock_writer.drain = mock.AsyncMock()

        self.livestream.target_reader = mock.Mock()
        self.livestream.target_writer = mock_writer

        with mock.patch("asyncio.sleep", new_callable=mock.AsyncMock):
            await self.livestream.send()

        # Verify multiple writes occurred (keep-alive and latency-stats)
        self.assertGreater(mock_writer.write.call_count, 1)
        self.assertGreater(mock_writer.drain.call_count, 1)

    @mock.patch("blinkpy.api.request_command_status")
    @mock.patch("blinkpy.api.request_command_done")
    async def test_poll(self, mock_command_done, mock_command_status, mock_resp):
        """Test polling command API."""
        mock_reader = mock.Mock()
        mock_reader.at_eof.side_effect = [False, True]  # Stop after 1 iteration

        mock_command_status.return_value = self.command_status_response
        mock_command_done.return_value = COMMAND_DONE

        self.livestream.target_reader = mock_reader

        with mock.patch("asyncio.sleep", new_callable=mock.AsyncMock):
            await self.livestream.poll()

        # Verify reader was read until EOF
        self.assertGreater(mock_reader.at_eof.call_count, 1)

        # Verify command status was polled
        mock_command_status.assert_called_with(
            self.camera.sync.blink, self.camera.network_id, self.livestream.command_id
        )

        # Verify command done was called
        mock_command_done.assert_called_with(
            self.camera.sync.blink, self.camera.network_id, self.livestream.command_id
        )

    def test_stop(self, mock_resp):
        """Test stopping the livestream."""
        # Mock server and connections
        mock_server = mock.Mock()
        mock_server.is_serving.return_value = True
        mock_target_writer = mock.Mock()
        mock_target_writer.is_closing.return_value = False
        mock_client1 = mock.Mock()
        mock_client1.is_closing.return_value = False
        mock_client2 = mock.Mock()
        mock_client2.is_closing.return_value = False

        self.livestream.server = mock_server
        self.livestream.target_writer = mock_target_writer
        self.livestream.clients = [mock_client1, mock_client2]

        self.livestream.stop()

        # Verify server was closed
        mock_server.close.assert_called_once()

        # Verify target writer was closed
        mock_target_writer.close.assert_called_once()

        # Verify all clients were closed
        mock_client1.close.assert_called_once()
        mock_client2.close.assert_called_once()

    def test_server_url_parsing(self, mock_resp):
        """Test client ID parsing from URL query parameters."""
        # Test with different client ID
        test_response = {
            **self.livestream_response,
            "server": "immis://1.2.3.4:443/ABCDEFGH__IMDS_1234?client_id=999888",
        }

        test_livestream = BlinkLiveStream(self.camera, test_response)
        auth_header = test_livestream.get_auth_header()

        # Check value of client ID field at position 24-28
        expected_client_id = (999888).to_bytes(4, byteorder="big")
        self.assertEqual(auth_header[24:28], expected_client_id)

        # Check value of connection ID length field at position 98-102
        expected_connection_id_length = (16).to_bytes(4, byteorder="big")
        self.assertEqual(auth_header[98:102], expected_connection_id_length)

        # Check value of connection ID at position 102-118
        expected_connection_id = b"ABCDEFGH" + b"\x00" * 8  # Ensure it is 16 bytes
        self.assertEqual(auth_header[102:118], expected_connection_id)

    async def test_recv_ssl_error(self, mock_resp):
        """Test handling SSL errors during receive."""
        mock_reader = mock.Mock()
        mock_writer = mock.Mock()

        # Mock SSL error
        ssl_error = ssl.SSLError()
        ssl_error.reason = "APPLICATION_DATA_AFTER_CLOSE_NOTIFY"
        mock_reader.readexactly = mock.AsyncMock()
        mock_reader.readexactly.side_effect = ssl_error
        mock_reader.at_eof.return_value = False

        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock_writer
        self.livestream.clients = []

        # Should not raise exception for this specific SSL error
        await self.livestream.recv()

        # Verify target writer was closed
        mock_writer.close.assert_called_once()

    async def test_recv_ssl_error_other_reason(self, mock_resp):
        """Test SSL error handling with other reasons in recv."""
        mock_reader = mock.Mock()
        mock_writer = mock.Mock()

        # Mock SSL error with different reason
        ssl_error = ssl.SSLError()
        ssl_error.reason = "SOME_OTHER_SSL_ERROR"
        mock_reader.readexactly = mock.AsyncMock()
        mock_reader.readexactly.side_effect = ssl_error
        mock_reader.at_eof.return_value = False

        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock_writer
        self.livestream.clients = []

        with mock.patch("logging.Logger.exception") as mock_logger:
            # Should not raise exception for this specific SSL error
            await self.livestream.recv()

            # Verify exception was logged for non-ignored SSL errors
            mock_logger.assert_called_once_with("SSL error while receiving data")

        # Verify target writer was closed
        mock_writer.close.assert_called_once()

    async def test_recv_exception_logging(self, mock_resp):
        """Test exception logging in recv method."""
        mock_reader = mock.Mock()
        mock_writer = mock.Mock()

        # Mock general exception
        mock_reader.readexactly = mock.AsyncMock()
        mock_reader.readexactly.side_effect = Exception("Test exception")
        mock_reader.at_eof.return_value = False

        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock_writer
        self.livestream.clients = []

        with mock.patch("logging.Logger.exception") as mock_logger:
            await self.livestream.recv()

            # Verify exception was logged
            mock_logger.assert_called_once_with("Error while receiving data")

        # Verify target writer was closed
        mock_writer.close.assert_called_once()

    async def test_recv_timeout_exception(self, mock_resp):
        """Test timeout exception handling in recv method."""
        mock_reader = mock.Mock()
        mock_writer = mock.Mock()

        # Mock asyncio timeout exception
        mock_reader.readexactly = mock.AsyncMock()
        mock_reader.readexactly.side_effect = TimeoutError()
        mock_reader.at_eof.return_value = False

        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock_writer
        self.livestream.clients = []

        with mock.patch("logging.Logger.exception") as mock_logger:
            await self.livestream.recv()

            # Verify exception was logged
            mock_logger.assert_called_once_with("Error while receiving data")

        # Verify target writer was closed
        mock_writer.close.assert_called_once()

    async def test_send_exception_logging(self, mock_resp):
        """Test exception logging in send method."""
        mock_writer = mock.Mock()

        # Mock exception during send
        mock_writer.is_closing.return_value = False
        mock_writer.write = mock.Mock()
        mock_writer.drain = mock.AsyncMock()
        mock_writer.drain.side_effect = Exception("Test send exception")

        self.livestream.target_reader = mock.Mock()
        self.livestream.target_writer = mock_writer

        with mock.patch("logging.Logger.exception") as mock_logger:
            await self.livestream.send()

            # Verify exception was logged
            mock_logger.assert_called_once_with(
                "Error while sending keep-alive or latency-stats"
            )

    async def test_send_writer_closing_exception(self, mock_resp):
        """Test exception when writer is closing during send."""
        mock_reader = mock.Mock()
        mock_writer = mock.Mock()

        # Mock exception when checking if writer is closing
        mock_writer.is_closing.side_effect = Exception("Writer check exception")

        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock_writer

        with mock.patch("logging.Logger.exception") as mock_logger:
            await self.livestream.send()

            # Verify exception was logged
            mock_logger.assert_called_once_with(
                "Error while sending keep-alive or latency-stats"
            )

    @mock.patch("blinkpy.api.request_command_status")
    async def test_poll_exception_logging(self, mock_command_status, mock_resp):
        """Test exception logging in poll method."""
        mock_reader = mock.Mock()
        mock_reader.at_eof.return_value = False

        # Mock exception in command status request
        mock_command_status.side_effect = Exception("Test poll exception")

        self.livestream.target_reader = mock_reader

        with (
            mock.patch("logging.Logger.exception") as mock_logger,
            mock.patch(
                "blinkpy.api.request_command_done", new_callable=mock.AsyncMock
            ) as mock_command_done,
        ):
            await self.livestream.poll()

            # Verify exception was logged
            mock_logger.assert_called_once_with("Error while polling command API")

            # Verify command done was called since status failed
            mock_command_done.assert_called_once()

    @mock.patch("blinkpy.api.request_command_status")
    @mock.patch("blinkpy.api.request_command_done")
    async def test_poll_command_done(
        self, mock_command_done, mock_command_status, mock_resp
    ):
        """Test exception handling in poll when command_done fails."""
        mock_reader = mock.Mock()
        mock_reader.at_eof.side_effect = [False, True]  # Exit after one iteration

        # Mock successful command status
        response = self.command_status_response.copy()
        response["commands"][0] = response["commands"][0].copy()
        response["commands"][0]["state_condition"] = "error"
        mock_command_status.return_value = response

        self.livestream.target_reader = mock_reader

        await self.livestream.poll()

        # Verify command status was polled
        mock_command_status.assert_called_with(
            self.camera.sync.blink, self.camera.network_id, self.livestream.command_id
        )

        # Verify command done was called
        mock_command_done.assert_called_with(
            self.camera.sync.blink, self.camera.network_id, self.livestream.command_id
        )

    @mock.patch("blinkpy.api.request_command_status")
    @mock.patch("blinkpy.api.request_command_done")
    async def test_poll_command_done_exception(
        self, mock_command_done, mock_command_status, mock_resp
    ):
        """Test exception handling in poll when command_done fails."""
        mock_reader = mock.Mock()
        mock_reader.at_eof.side_effect = [False, True]  # Exit after one iteration

        # Mock successful command status
        mock_command_status.return_value = self.command_status_response.copy()
        mock_command_status.return_value["status_code"] = 1337
        # Mock exception in command done
        mock_command_done.side_effect = Exception("Command done exception")

        self.livestream.target_reader = mock_reader

        with (
            mock.patch("asyncio.sleep", new_callable=mock.AsyncMock),
            self.assertRaises(Exception),
        ):
            await self.livestream.poll()

    def test_session_info_snake_case(self, mock_resp):
        """Test LiveViewSessionInfo parsing (snake_case)."""
        info = self.livestream.info
        self.assertEqual(info.server, self.livestream_response["server"])
        self.assertEqual(info.liveview_token, "abcdefghijklmnopqrstuv")
        self.assertEqual(info.command_id, 987654321)
        self.assertEqual(info.polling_interval, 15)
        self.assertEqual(info.session_duration, 300)
        self.assertEqual(info.continue_interval, 300)
        self.assertEqual(info.continue_warning, 0)
        self.assertEqual(info.extended_duration, 5400)
        self.assertFalse(info.is_multi_client)
        self.assertFalse(info.is_first_joiner)

    def test_session_info_camel_case(self, mock_resp):
        """Test LiveViewSessionInfo parsing (camelCase)."""
        response = {
            "server": "immis://1.2.3.4:443/XYZ?client_id=1",
            "liveViewToken": "TOKEN123",
            "commandId": 111,
            "pollingIntervalInSeconds": 7,
            "isMultiClientLiveViewSession": True,
            "isFirstJoiner": True,
        }
        info = LiveViewSessionInfo.from_response(response)
        self.assertEqual(info.liveview_token, "TOKEN123")
        self.assertEqual(info.command_id, 111)
        self.assertEqual(info.polling_interval, 7)
        self.assertTrue(info.is_multi_client)
        self.assertTrue(info.is_first_joiner)

    def test_session_info_defaults(self, mock_resp):
        """Test LiveViewSessionInfo with minimal response."""
        info = LiveViewSessionInfo.from_response({"server": "immis://x/"})
        self.assertIsNone(info.liveview_token)
        self.assertIsNone(info.command_id)
        self.assertEqual(info.polling_interval, 1)
        self.assertFalse(info.is_multi_client)

    def test_session_info_is_mclv(self, mock_resp):
        """Test multi-client flag is read from is_mclv."""
        response = dict(self.livestream_response, is_mclv=True)
        info = LiveViewSessionInfo.from_response(response)
        self.assertTrue(info.is_multi_client)

    async def test_context_manager_closes(self, mock_resp):
        """Test async context manager guarantees teardown."""
        with mock.patch.object(
            self.livestream, "aclose", new_callable=mock.AsyncMock
        ) as mock_aclose:
            async with self.livestream as stream:
                self.assertIs(stream, self.livestream)
            mock_aclose.assert_awaited_once()

    @mock.patch("blinkpy.api.request_command_done")
    async def test_aclose_marks_done(self, mock_done, mock_resp):
        """Test aclose closes writer and marks command done."""
        mock_done.return_value = mock.Mock()
        mock_writer = mock.Mock()
        mock_writer.is_closing.return_value = False
        self.livestream.target_writer = mock_writer
        await self.livestream.aclose()
        mock_writer.close.assert_called()
        mock_done.assert_called_once()
        # Second close is a no-op (no second command/done).
        await self.livestream.aclose()
        self.assertEqual(mock_done.call_count, 1)

    async def test_iter_mpegts_yields_payloads(self, mock_resp):
        """Test iter_mpegts yields video payloads then cleans up."""
        header = bytes([0x00, 0, 0, 0, 1, 0, 0, 0, 188])
        payload = bytes([0x47] + [0x00] * 187)
        mock_reader = mock.Mock()
        mock_reader.at_eof.side_effect = [False, True]
        mock_reader.readexactly = mock.AsyncMock(side_effect=[header, payload])
        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock.Mock()
        with (
            mock.patch.object(self.livestream, "auth", new_callable=mock.AsyncMock),
            mock.patch.object(self.livestream, "send", new_callable=mock.AsyncMock),
            mock.patch.object(self.livestream, "poll", new_callable=mock.AsyncMock),
            mock.patch.object(self.livestream, "aclose", new_callable=mock.AsyncMock),
        ):
            chunks = [chunk async for chunk in self.livestream.iter_mpegts()]
        self.assertEqual(chunks, [payload])

    async def test_iter_mpegts_skips_non_video(self, mock_resp):
        """Test iter_mpegts skips non-video and bad payloads."""
        bad_header = bytes([0x05, 0, 0, 0, 1, 0, 0, 0, 188])
        bad_payload = bytes([0x00] * 188)
        good_header = bytes([0x00, 0, 0, 0, 2, 0, 0, 0, 188])
        good_payload = bytes([0x47] + [0x01] * 187)
        mock_reader = mock.Mock()
        mock_reader.at_eof.side_effect = [False, False, True]
        mock_reader.readexactly = mock.AsyncMock(
            side_effect=[bad_header, bad_payload, good_header, good_payload]
        )
        self.livestream.target_reader = mock_reader
        self.livestream.target_writer = mock.Mock()
        with (
            mock.patch.object(self.livestream, "auth", new_callable=mock.AsyncMock),
            mock.patch.object(self.livestream, "send", new_callable=mock.AsyncMock),
            mock.patch.object(self.livestream, "poll", new_callable=mock.AsyncMock),
            mock.patch.object(self.livestream, "aclose", new_callable=mock.AsyncMock),
        ):
            chunks = [chunk async for chunk in self.livestream.iter_mpegts()]
        self.assertEqual(chunks, [good_payload])

    def _start_fake_session(self):
        """Give the livestream a real reader holding one video packet."""
        payload = bytes([0x47] + [0x00] * 187)
        reader = asyncio.StreamReader()
        reader.feed_data(bytes([0x00, 0, 0, 0, 1, 0, 0, 0, 188]) + payload)
        writer = mock.Mock()
        writer.is_closing.return_value = False
        writer.drain = mock.AsyncMock()
        self.livestream.target_reader = reader
        self.livestream.target_writer = writer
        return payload

    @mock.patch("blinkpy.api.request_command_status")
    @mock.patch("blinkpy.api.request_command_done")
    async def test_iter_mpegts_waits_for_tasks(self, mock_done, mock_status, mock_resp):
        """Test closing iter_mpegts waits for its tasks and sends done once."""
        payload = self._start_fake_session()
        mock_status.return_value = self.command_status_response
        before = asyncio.all_tasks()
        with mock.patch.object(self.livestream, "auth", new_callable=mock.AsyncMock):
            stream = self.livestream.iter_mpegts()
            self.assertEqual(await anext(stream), payload)
            await asyncio.sleep(0.01)
            self.assertEqual(len(asyncio.all_tasks() - before), 2)
            await stream.aclose()
        self.assertEqual(asyncio.all_tasks() - before, set())
        mock_done.assert_awaited_once()

    @mock.patch("blinkpy.api.request_command_status")
    @mock.patch("blinkpy.api.request_command_done")
    async def test_aclose_stops_unfinished_iteration(
        self, mock_done, mock_status, mock_resp
    ):
        """Test leaving the context stops tasks of a half-read iterator."""
        self._start_fake_session()
        mock_status.return_value = self.command_status_response
        before = asyncio.all_tasks()
        with mock.patch.object(self.livestream, "auth", new_callable=mock.AsyncMock):
            async with self.livestream as session:
                stream = session.iter_mpegts()
                await anext(stream)
                await asyncio.sleep(0.01)
            self.assertEqual(asyncio.all_tasks() - before, set())
            await stream.aclose()
        mock_done.assert_awaited_once()

    @mock.patch("blinkpy.api.request_command_done")
    async def test_aclose_retries_failed_done(self, mock_done, mock_resp):
        """Test aclose sends done again when the poller's attempt failed."""
        self.livestream.target_reader = asyncio.StreamReader()
        self.livestream.target_reader.feed_eof()
        mock_done.side_effect = [Exception("done failed"), None]
        with self.assertRaises(Exception):
            await self.livestream.poll()
        await self.livestream.aclose()
        self.assertEqual(mock_done.await_count, 2)

    def test_joined_existing_defaults_false(self, mock_resp):
        """Test fresh sessions are not joins."""
        livestream = BlinkLiveStream(self.camera, {"server": "immis://x/"})
        self.assertFalse(livestream.info.joined_existing)

    def test_joined_existing_multiclient(self, mock_resp):
        """Test multi-client sessions count as joins."""
        response = dict(self.livestream_response, is_mclv=True, first_joiner=False)
        livestream = BlinkLiveStream(self.camera, response)
        self.assertTrue(livestream.info.joined_existing)

    def test_joined_existing_first_joiner(self, mock_resp):
        """Test the first client of a multi-client session is not a join."""
        response = dict(self.livestream_response, is_mclv=True, first_joiner=True)
        livestream = BlinkLiveStream(self.camera, response)
        self.assertFalse(livestream.info.joined_existing)

    def test_joined_existing_ignores_join_available(self, mock_resp):
        """Test a new session that others can join is not a join."""
        self.assertTrue(self.livestream.info.join_available)
        self.assertFalse(self.livestream.info.joined_existing)

    def test_join_fields_parsed(self, mock_resp):
        """Test join availability fields are preserved."""
        self.assertTrue(self.livestream.info.join_available)
        self.assertEqual(self.livestream.info.join_state, "available")

    async def test_recv_handles_client_write_error(self, mock_resp):
        """Test recv isolates failing clients without dropping other clients."""
        payload = b"\x47\x00\x01\x02"
        header = (
            bytes([0x00]) + (1).to_bytes(4, "big") + len(payload).to_bytes(4, "big")
        )
        self.livestream.target_reader = asyncio.StreamReader()
        self.livestream.target_reader.feed_data(header + payload)
        self.livestream.target_reader.feed_eof()
        self.livestream.target_writer = mock.Mock()

        bad_writer = mock.Mock()
        bad_writer.is_closing.return_value = False
        bad_writer.drain = mock.AsyncMock(side_effect=ConnectionResetError)

        good_writer = mock.Mock()
        good_writer.is_closing.return_value = False
        good_writer.drain = mock.AsyncMock()

        self.livestream.clients = [bad_writer, good_writer]
        await self.livestream.recv()

        good_writer.write.assert_called_once_with(payload)
        good_writer.drain.assert_awaited_once()
        bad_writer.close.assert_called_once()
        self.assertEqual(self.livestream.clients, [good_writer])

    @mock.patch("blinkpy.api.request_command_done")
    @mock.patch("blinkpy.api.request_command_status")
    async def test_poll_continues_on_none_response(
        self, mock_status, mock_done, mock_resp
    ):
        """Test poll continues when request_command_status returns None."""
        self.livestream.target_reader = asyncio.StreamReader()
        self.livestream.polling_interval = 0

        calls = 0

        async def status_side_effect(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                return None
            self.livestream.target_reader.feed_eof()
            return self.command_status_response

        mock_status.side_effect = status_side_effect
        await self.livestream.poll()
        self.assertEqual(mock_status.await_count, 2)
        mock_done.assert_awaited_once()

    async def test_iter_mpegts_handles_ssl_and_oserror(self, mock_resp):
        """Test iter_mpegts exits cleanly on SSLError or OSError."""
        self.livestream.target_reader = mock.Mock()
        self.livestream.target_reader.at_eof.return_value = False
        self.livestream.target_writer = None
        with (
            mock.patch.object(self.livestream, "auth", new_callable=mock.AsyncMock),
            mock.patch.object(self.livestream, "send", new_callable=mock.AsyncMock),
            mock.patch.object(self.livestream, "poll", new_callable=mock.AsyncMock),
            mock.patch.object(
                self.livestream,
                "_read_packet",
                new_callable=mock.AsyncMock,
                side_effect=OSError("reset"),
            ),
            mock.patch("blinkpy.api.request_command_done", new_callable=mock.AsyncMock),
        ):
            chunks = [c async for c in self.livestream.iter_mpegts()]
        self.assertEqual(chunks, [])

    @mock.patch("blinkpy.api.request_command_done", new_callable=mock.AsyncMock)
    @mock.patch("blinkpy.api.request_command_status", new_callable=mock.AsyncMock)
    async def test_poll_and_done_skip_when_command_id_is_none(
        self, mock_status, mock_done, mock_resp
    ):
        """Test poll and _mark_command_done skip API calls when command_id is None."""
        self.livestream.command_id = None
        await self.livestream.poll()
        await self.livestream._mark_command_done()
        mock_status.assert_not_awaited()
        mock_done.assert_not_awaited()
