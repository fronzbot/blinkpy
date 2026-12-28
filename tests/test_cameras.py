"""
Test all camera attributes.

Tests the camera initialization and attributes of
individual BlinkCamera instantiations once the
Blink system is set up.
"""

import importlib
from unittest import mock
from unittest import IsolatedAsyncioTestCase
import pytest

import blinkpy.api
from blinkpy.blinkpy import Blink
from blinkpy.sync_module import BlinkSyncModule
from blinkpy.camera import BlinkCamera, BlinkCameraMini, BlinkDoorbell
from blinkpy.livestream import BlinkLiveStream
from blinkpy.helpers import util

import tests.mock_responses as mresp

CONFIG = {
    "name": "new",
    "id": 1234,
    "network_id": 5678,
    "serial": "12345678",
    "enabled": False,
    "battery_state": "ok",
    "temperature": 68,
    "thumbnail": 1357924680,
    "signals": {"lfr": 5, "wifi": 4, "battery": 3},
    "type": "test",
}


def mock_throttle(*args, **kwargs):
    """Mock class for Throttle decorator."""

    def decorator(func):
        return func

    return decorator


@mock.patch("blinkpy.auth.Auth.query", return_value={})
class TestBlinkCameraSetup(IsolatedAsyncioTestCase):
    """Test the Blink class in blinkpy."""

    def setUp(self):
        """Set up Blink module."""
        self.throttle_patch = mock.patch("blinkpy.api.Throttle", mock_throttle)
        self.throttle_patch.start()

        importlib.reload(blinkpy.api)

        self.blink = Blink(session=mock.AsyncMock())
        self.blink.urls = util.BlinkURLHandler("test")
        self.blink.sync["test"] = BlinkSyncModule(self.blink, "test", 1234, [])
        self.camera = BlinkCamera(self.blink.sync["test"])
        self.camera.name = "foobar"
        self.mini_camera = BlinkCameraMini(self.blink.sync["test"])
        self.doorbell = BlinkDoorbell(self.blink.sync["test"])

        self.blink.sync["test"].cameras["foobar"] = self.camera

    def tearDown(self):
        """Clean up after test."""
        self.blink = None
        self.camera = None
        self.mini_camera = None
        self.doorbell = None
        self.throttle_patch.stop()

    async def test_camera_arm_disarm(self, mock_resp):
        """Test base camera arm and disarm."""
        with mock.patch(
            "blinkpy.api.wait_for_command", new_callable=mock.AsyncMock
        ) as mock_wait:
            mock_resp.side_effect = ["arm", "disarm"]
            mock_wait.side_effect = [True, True]
            self.assertEqual(await self.camera.async_arm(True), "arm")
            self.assertEqual(await self.camera.async_arm(False), "disarm")

    async def test_mini_camera_arm_disarm(self, mock_resp):
        """Test mini camera arm and disarm."""
        with mock.patch(
            "blinkpy.api.wait_for_command", new_callable=mock.AsyncMock
        ) as mock_wait:
            mock_resp.side_effect = ["arm", "disarm"]
            mock_wait.return_value = [True, True]
            self.assertEqual(await self.mini_camera.async_arm(True), "arm")
            self.assertEqual(await self.mini_camera.async_arm(False), "disarm")

    async def test_doorbell_arm_disarm(self, mock_resp):
        """Test doorbell arm and disarm."""
        with mock.patch(
            "blinkpy.api.wait_for_command", new_callable=mock.AsyncMock
        ) as mock_wait:
            mock_resp.side_effect = ["arm", "disarm"]
            mock_wait.side_effect = [True, True]
            self.assertEqual(await self.doorbell.async_arm(True), "arm")
            self.assertEqual(await self.doorbell.async_arm(False), "disarm")

    def test_camera_online_status_online(self, mock_resp):
        """Test that online property returns True for 'online' status."""
        self.camera.status = "online"
        self.assertTrue(self.camera.online)

    def test_camera_online_status_done(self, mock_resp):
        """Test that online property returns True for 'done' status."""
        self.camera.status = "done"
        self.assertTrue(self.camera.online)

    def test_camera_online_status_offline(self, mock_resp):
        """Test that online property returns False for 'offline' status."""
        self.camera.status = "offline"
        self.assertFalse(self.camera.online)

    def test_camera_online_status_unknown(self, mock_resp):
        """Test that online property returns False for unknown status."""
        self.camera.status = "unknown_status"
        self.assertFalse(self.camera.online)

    def test_camera_online_status_none(self, mock_resp):
        """Test that online property returns False when status is None."""
        self.camera.status = None
        self.assertFalse(self.camera.online)

    def test_camera_status_set_in_update(self, mock_resp):
        """Test that status attribute is set from config in extract_config_info."""
        self.camera.status = None
        config = {"status": "online"}
        self.camera.extract_config_info(config)
        self.assertEqual(self.camera.status, "online")

    def test_battery_check_time_set_in_update(self, mock_resp):
        """Test that battery_check_time is set from config in extract_config_info."""
        self.camera.battery_check_time = None
        config = {"battery_check_time": "2024-01-01T00:00:00+00:00"}
        self.camera.extract_config_info(config)
        self.assertEqual(self.camera.battery_check_time, "2024-01-01T00:00:00+00:00")

    def test_missing_attributes(self, mock_resp):
        """Test that attributes return None if missing."""
        self.camera.temperature = None
        self.camera.serial = None
        self.camera._version = None
        attr = self.camera.attributes
        self.assertEqual(attr["serial"], None)
        self.assertEqual(attr["temperature"], None)
        self.assertEqual(attr["temperature_c"], None)
        self.assertEqual(attr["version"], None)
        self.assertEqual(self.camera.version, None)

    def test_mini_missing_attributes(self, mock_resp):
        """Test that attributes return None if missing."""
        self.mini_camera = BlinkCameraMini(self.blink.sync)
        self.blink.sync.network_id = None
        self.blink.sync.name = None
        attr = self.mini_camera.attributes
        for key in attr:
            if key == "recent_clips":
                self.assertEqual(attr[key], [])
                continue
            self.assertEqual(attr[key], None)

    def test_doorbell_missing_attributes(self, mock_resp):
        """Test that attributes return None if missing."""
        self.doorbell = BlinkDoorbell(self.blink.sync)
        self.blink.sync.network_id = None
        self.blink.sync.name = None
        attr = self.doorbell.attributes
        for key in attr:
            if key == "recent_clips":
                self.assertEqual(attr[key], [])
                continue
            self.assertEqual(attr[key], None)

    async def test_camera_stream(self, mock_resp):
        """Test that camera stream returns correct url."""
        mock_resp.return_value = {"server": "rtsps://foo.bar"}
        self.assertEqual(await self.camera.get_liveview(), "rtsps://foo.bar")
        self.assertEqual(await self.mini_camera.get_liveview(), "rtsps://foo.bar")
        self.assertEqual(await self.doorbell.get_liveview(), "rtsps://foo.bar")
        with pytest.raises(NotImplementedError):
            await self.camera.init_livestream()
        with pytest.raises(NotImplementedError):
            await self.mini_camera.init_livestream()
        with pytest.raises(NotImplementedError):
            await self.doorbell.init_livestream()

    async def test_camera_livestream(self, mock_resp):
        """Test that camera livestream returns correct object."""
        mock_resp.return_value = {
            "command_id": 1234567890,
            "join_available": True,
            "join_state": "available",
            "server": "immis://1.2.3.4:443/ABCDEFGHIJKMLNOP__IMDS_1234567812345678?client_id=123",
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
        self.assertIsInstance(await self.camera.init_livestream(), BlinkLiveStream)
        self.assertIsInstance(await self.mini_camera.init_livestream(), BlinkLiveStream)
        self.assertIsInstance(await self.doorbell.init_livestream(), BlinkLiveStream)

    async def test_camera_liveview_context_manager(self, mock_resp):
        """Test that liveview works with async with and closes on exit."""
        mock_resp.return_value = {
            "command_id": 1234567890,
            "server": "immis://1.2.3.4:443/ABC__IMDS_1?client_id=123",
        }
        with mock.patch.object(
            BlinkLiveStream, "aclose", new_callable=mock.AsyncMock
        ) as mock_aclose:
            async with self.camera.liveview() as stream:
                self.assertIsInstance(stream, BlinkLiveStream)
                mock_aclose.assert_not_awaited()
            mock_aclose.assert_awaited_once()

    async def test_different_thumb_api(self, mock_resp):
        """Test that the correct url is created with new api."""
        thumb_endpoint = "https://rest-test.immedia-semi.com/api/v3/media/accounts/9999/networks/5678/test/1234/thumbnail/thumbnail.jpg?ts=1357924680&ext="
        mock_resp.side_effect = [
            {"temp": 71},
            mresp.MockResponse({"test": 200}, 200, raw_data="test"),
        ]
        self.camera.sync.blink.auth.account_id = 9999
        await self.camera.update(CONFIG, expire_clips=False)
        self.assertEqual(self.camera.thumbnail, thumb_endpoint)

    async def test_thumb_return_none(self, mock_resp):
        """Test that a 'None" thumbnail is doesn't break system."""
        config = {
            **CONFIG,
            **{
                "thumbnail": None,
            },
        }
        mock_resp.side_effect = [
            {"temp": 71},
            "test",
        ]
        await self.camera.update(config, expire_clips=False)
        self.assertEqual(self.camera.thumbnail, None)

    async def test_new_thumb_url_returned(self, mock_resp):
        """Test that thumb handled properly if new url returned."""
        thumb_return = (
            "/api/v3/media/accounts/9999/networks/5678/"
            "test/1234/thumbnail/thumbnail.jpg?ts=1357924680&ext="
        )
        config = {
            **CONFIG,
            **{
                "thumbnail": thumb_return,
            },
        }
        mock_resp.side_effect = [
            {"temp": 71},
            mresp.MockResponse({"test": 200}, 200, raw_data="test"),
        ]
        self.camera.sync.blink.auth.account_id = 9999
        await self.camera.update(config, expire_clips=False)
        self.assertEqual(
            self.camera.thumbnail, f"https://rest-test.immedia-semi.com{thumb_return}"
        )

    async def test_failed_thumbnail_download_is_retried(self, mock_resp):
        """Test that a failed thumbnail download is retried on the next update."""
        new_config = {**CONFIG, "thumbnail": CONFIG["thumbnail"] + 60}
        mock_resp.side_effect = [
            {"temp": 71},
            mresp.MockResponse({}, 200, raw_data=b"old"),
            {"temp": 71},
            mresp.MockResponse({}, 500),
            {"temp": 71},
            mresp.MockResponse({}, 200, raw_data=b"new"),
            {"temp": 71},
        ]
        await self.camera.update(CONFIG, expire_clips=False)
        self.assertEqual(self.camera.image_from_cache, b"old")

        await self.camera.update(new_config, expire_clips=False)
        self.assertEqual(self.camera.image_from_cache, b"old")

        await self.camera.update(new_config, expire_clips=False)
        self.assertEqual(self.camera.image_from_cache, b"new")

        # Nothing left to download once the cache is up to date
        await self.camera.update(new_config, expire_clips=False)
        self.assertEqual(self.camera.image_from_cache, b"new")
        self.assertEqual(mock_resp.call_count, 7)

    async def test_thumbnail_announced_after_download(self, mock_resp):
        """Test that the new thumbnail url is not visible before its image."""
        new_config = {**CONFIG, "thumbnail": CONFIG["thumbnail"] + 60}
        mock_resp.side_effect = [
            {"temp": 71},
            mresp.MockResponse({}, 200, raw_data=b"old"),
        ]
        await self.camera.update(CONFIG, expire_clips=False)
        old_thumbnail = self.camera.thumbnail
        during_download = []

        async def read():
            during_download.append(self.camera.thumbnail)
            return b"new"

        response = mresp.MockResponse({}, 200)
        response.read = read
        mock_resp.side_effect = [{"temp": 71}, response]
        await self.camera.update(new_config, expire_clips=False)
        self.assertEqual(during_download, [old_thumbnail])
        self.assertNotEqual(self.camera.thumbnail, old_thumbnail)
        self.assertEqual(self.camera.image_from_cache, b"new")

    async def test_snap_picture_updates_cached_image(self, mock_resp):
        """Test that snapping a picture still refreshes the cached image."""
        mock_resp.side_effect = [
            {"temp": 71},
            mresp.MockResponse({}, 200, raw_data=b"old"),
        ]
        await self.camera.update(CONFIG, expire_clips=False)
        with mock.patch(
            "blinkpy.api.request_new_image", new_callable=mock.AsyncMock
        ) as mock_snap:
            mock_snap.return_value = True
            mock_resp.side_effect = [mresp.MockResponse({}, 200, raw_data=b"new")]
            self.assertTrue(await self.camera.snap_picture())
        self.assertEqual(self.camera.image_from_cache, b"new")
