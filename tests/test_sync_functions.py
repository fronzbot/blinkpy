"""Tests camera and system functions."""

import json
from unittest import mock
from unittest import IsolatedAsyncioTestCase
from random import shuffle
import pytest
from blinkpy.blinkpy import Blink
from blinkpy.helpers.util import BlinkURLHandler
from blinkpy.sync_module import BlinkSyncModule
from blinkpy.camera import BlinkCamera, BlinkCameraMini, BlinkDoorbell


@mock.patch("blinkpy.auth.Auth.query")
class TestBlinkSyncModule(IsolatedAsyncioTestCase):
    """Test BlinkSyncModule functions in blinkpy."""

    def setUp(self):
        """Set up Blink module."""
        self.blink = Blink(motion_interval=0, session=mock.AsyncMock())
        self.blink.last_refresh = 0
        self.blink.urls = BlinkURLHandler("test")
        self.blink.sync["test"] = BlinkSyncModule(self.blink, "test", "1234", [])
        self.camera = BlinkCamera(self.blink.sync)
        self.mock_start = [
            {
                "syncmodule": {
                    "id": 1234,
                    "network_id": 5678,
                    "serial": "12345678",
                    "status": "foobar",
                }
            },
            {"event": True},
            {},
            {},
            None,
            {"devicestatus": {}},
        ]
        self.blink.sync["test"].network_info = {"network": {"armed": True}}

    def tearDown(self):
        """Clean up after test."""
        self.blink = None
        self.camera = None
        self.mock_start = None

    @pytest.mark.asyncio
    async def test_check_new_videos(self, mock_resp):
        """Test recent video response."""
        mock_resp.return_value = {
            "media": [
                {
                    "device_name": "foo",
                    "media": "/foo/bar.mp4",
                    "created_at": "1990-01-01T00:00:00+00:00",
                }
            ]
        }

        sync_module = self.blink.sync["test"]
        sync_module.cameras = {"foo": None}
        sync_module.blink.last_refresh = 0
        self.assertEqual(sync_module.motion, {})
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(
            sync_module.last_records["foo"],
            [{"clip": "/foo/bar.mp4", "time": "1990-01-01T00:00:00+00:00"}],
        )
        self.assertEqual(sync_module.motion, {"foo": True})
        self.assertIn("start_time=1970-01-01", mock_resp.call_args.kwargs["url"])
        mock_resp.return_value = {"media": []}
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": False})
        self.assertEqual(
            sync_module.last_records["foo"],
            [{"clip": "/foo/bar.mp4", "time": "1990-01-01T00:00:00+00:00"}],
        )

    @pytest.mark.asyncio
    async def test_check_new_videos_old_date(self, mock_resp):
        """Test videos return response with old date."""
        mock_resp.return_value = {
            "media": [
                {
                    "device_name": "foo",
                    "media": "/foo/bar.mp4",
                    "created_at": "1970-01-01T00:00:00+00:00",
                }
            ]
        }

        sync_module = self.blink.sync["test"]
        sync_module.cameras = {"foo": None}
        sync_module.blink.last_refresh = 1000
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": False})

    def test_is_new_cloud_video(self, mock_resp):
        """Test a clip is new if it ends after the last refresh."""
        sync_module = self.blink.sync["test"]
        sync_module.blink.last_refresh = 1000
        entry = {"created_at": "1970-01-01T00:00:00+00:00"}
        self.assertFalse(sync_module.is_new_cloud_video(entry))
        self.assertFalse(sync_module.is_new_cloud_video({**entry, "clip_length": None}))
        self.assertFalse(sync_module.is_new_cloud_video({**entry, "clip_length": 1000}))
        self.assertTrue(sync_module.is_new_cloud_video({**entry, "clip_length": 1001}))

    def test_check_new_video_time(self, mock_resp):
        """Test check_new_video_time compares with the last refresh."""
        self.blink.last_refresh = 1000
        sync_module = self.blink.sync["test"]
        self.assertFalse(sync_module.check_new_video_time("1970-01-01T00:16:40+00:00"))
        self.assertTrue(sync_module.check_new_video_time("1970-01-01T00:16:41+00:00"))

    @pytest.mark.asyncio
    async def test_check_no_motion_if_not_armed(self, mock_resp):
        """Test that motion detection is not set if module unarmed."""
        mock_resp.return_value = {
            "media": [
                {
                    "device_name": "foo",
                    "media": "/foo/bar.mp4",
                    "created_at": "1990-01-01T00:00:00+00:00",
                }
            ]
        }
        sync_module = self.blink.sync["test"]
        sync_module.cameras = {"foo": None}
        sync_module.blink.last_refresh = 1000
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": True})
        sync_module.network_info = {"network": {"armed": False}}
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": False})

    @pytest.mark.asyncio
    async def test_check_multiple_videos(self, mock_resp):
        """Test motion found even with multiple videos."""
        mock_resp.return_value = {
            "media": [
                {
                    "device_name": "foo",
                    "media": "/foo/bar.mp4",
                    "created_at": "1970-01-01T00:00:00+00:00",
                },
                {
                    "device_name": "foo",
                    "media": "/bar/foo.mp4",
                    "created_at": "1990-01-01T00:00:00+00:00",
                },
                {
                    "device_name": "foo",
                    "media": "/foobar.mp4",
                    "created_at": "1970-01-01T00:00:01+00:00",
                },
            ]
        }
        sync_module = self.blink.sync["test"]
        sync_module.cameras = {"foo": None}
        sync_module.blink.last_refresh = 1000
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": True})
        expected_result = {
            "foo": [{"clip": "/bar/foo.mp4", "time": "1990-01-01T00:00:00+00:00"}]
        }
        self.assertEqual(sync_module.last_records, expected_result)

    @pytest.mark.asyncio
    async def test_check_new_videos_late_cloud_clip(self, mock_resp):
        """Test late cloud clips in the lookback window are reported once."""
        sync_module = self.blink.sync["test"]
        sync_module.cameras = {"foo": None}
        sync_module.motion_interval = 1
        sync_module.blink.last_refresh = 1000

        # Refresh 1: clip hasn't reached the cloud yet.
        mock_resp.return_value = {"media": []}
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": False})

        # Refresh 2: clip created at 950s, length 20s (ended 970s < 1000s).
        late_clip = {
            "id": 42,
            "device_name": "foo",
            "media": "/foo/late.mp4",
            "created_at": "1970-01-01T00:15:50+00:00",
            "clip_length": 20,
        }
        mock_resp.return_value = {"media": [late_clip]}
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": True})
        self.assertEqual(
            sync_module.last_records["foo"],
            [{"clip": "/foo/late.mp4", "time": "1970-01-01T00:15:50+00:00"}],
        )

        # Refresh 3: same clip is still in lookback window, must not re-trigger motion.
        sync_module.blink.last_refresh = 1010
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": False})

    @pytest.mark.asyncio
    async def test_check_new_videos_late_cloud_clip_keeps_newest(self, mock_resp):
        """Test a late older clip counts as motion but keeps the newest record."""
        sync_module = self.blink.sync["test"]
        sync_module.cameras = {"foo": None}
        sync_module.motion_interval = 1
        sync_module.blink.last_refresh = 1000

        # Refresh 1: no clips yet.
        mock_resp.return_value = {"media": []}
        self.assertTrue(await sync_module.check_new_videos())

        # Refresh 2: newer clip created at 990s.
        newer_clip = {
            "id": 2,
            "device_name": "foo",
            "media": "/foo/newer.mp4",
            "created_at": "1970-01-01T00:16:30+00:00",
            "clip_length": 20,
        }
        mock_resp.return_value = {"media": [newer_clip]}
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": True})

        # Refresh 3: an older clip created at 960s was uploaded late.
        older_clip = {
            "id": 1,
            "device_name": "foo",
            "media": "/foo/older.mp4",
            "created_at": "1970-01-01T00:16:00+00:00",
            "clip_length": 20,
        }
        sync_module.blink.last_refresh = 1010
        mock_resp.return_value = {"media": [newer_clip, older_clip]}
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": True})
        newest = max(
            sync_module.last_records["foo"],
            key=lambda record: record["time"],
        )
        self.assertEqual(
            newest, {"clip": "/foo/newer.mp4", "time": "1970-01-01T00:16:30+00:00"}
        )
        self.assertIn(
            {"clip": "/foo/older.mp4", "time": "1970-01-01T00:16:00+00:00"},
            sync_module.last_records["foo"],
        )

    @pytest.mark.asyncio
    async def test_check_new_videos_keeps_newest_after_quiet_refresh(self, mock_resp):
        """Test a refresh without new clips keeps the newest record, not the last."""
        sync_module = self.blink.sync["test"]
        sync_module.cameras = {"foo": None}
        sync_module.motion_interval = 1
        sync_module.blink.last_refresh = 1000

        # Refresh 1: no clips yet.
        mock_resp.return_value = {"media": []}
        self.assertTrue(await sync_module.check_new_videos())

        # Refresh 2: a new clip and an older, late uploaded clip, newest first.
        newer_clip = {
            "id": 2,
            "device_name": "foo",
            "media": "/foo/newer.mp4",
            "created_at": "1970-01-01T00:16:50+00:00",
            "clip_length": 5,
        }
        older_clip = {
            "id": 1,
            "device_name": "foo",
            "media": "/foo/older.mp4",
            "created_at": "1970-01-01T00:16:00+00:00",
            "clip_length": 20,
        }
        sync_module.blink.last_refresh = 1010
        mock_resp.return_value = {"media": [newer_clip, older_clip]}
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": True})

        # Refresh 3: nothing new, the newest record must stay.
        sync_module.blink.last_refresh = 1100
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": False})
        self.assertEqual(
            sync_module.last_records["foo"],
            [{"clip": "/foo/newer.mp4", "time": "1970-01-01T00:16:50+00:00"}],
        )

    @pytest.mark.asyncio
    async def test_check_new_videos_keeps_newest_after_failed_request(self, mock_resp):
        """Test a failed clip request does not drop the newest record."""
        sync_module = self.blink.sync["test"]
        sync_module.cameras = {"foo": None}
        sync_module.motion_interval = 1
        sync_module.blink.last_refresh = 1000
        newer_clip = {
            "id": 2,
            "device_name": "foo",
            "media": "/foo/newer.mp4",
            "created_at": "1970-01-01T00:16:30+00:00",
            "clip_length": 20,
        }
        older_clip = {
            "id": 1,
            "device_name": "foo",
            "media": "/foo/older.mp4",
            "created_at": "1970-01-01T00:16:00+00:00",
            "clip_length": 20,
        }
        newer = {"clip": "/foo/newer.mp4", "time": "1970-01-01T00:16:30+00:00"}
        older = {"clip": "/foo/older.mp4", "time": "1970-01-01T00:16:00+00:00"}

        # Refresh 1: a new clip.
        mock_resp.return_value = {"media": [newer_clip]}
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.last_records["foo"], [newer])

        # Refresh 2: the request fails, the record must stay.
        mock_resp.return_value = None
        self.assertFalse(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": False})
        self.assertEqual(sync_module.last_records["foo"], [newer])

        # Refresh 3: an older clip was uploaded late, the newest record must stay.
        sync_module.blink.last_refresh = 1010
        mock_resp.return_value = {"media": [newer_clip, older_clip]}
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.last_records["foo"], [older, newer])

    @pytest.mark.asyncio
    async def test_check_new_videos_startup_does_not_fire_old_clip(self, mock_resp):
        """Test pre-startup clips in lookback window seed without firing motion."""
        sync_module = self.blink.sync["test"]
        sync_module.cameras = {"foo": None}
        sync_module.motion_interval = 1
        sync_module.blink.last_refresh = 1000

        pre_startup_clip = {
            "id": 99,
            "device_name": "foo",
            "media": "/foo/old.mp4",
            "created_at": "1970-01-01T00:15:50+00:00",
            "clip_length": 20,
        }
        mock_resp.return_value = {"media": [pre_startup_clip]}
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": False})

        # Second refresh still sees the same clip in lookback window; must stay False.
        sync_module.blink.last_refresh = 1010
        self.assertTrue(await sync_module.check_new_videos())
        self.assertEqual(sync_module.motion, {"foo": False})

    @pytest.mark.asyncio
    async def test_sync_start(self, mock_resp):
        """Test sync start function."""
        mock_resp.side_effect = self.mock_start
        await self.blink.sync["test"].start()
        self.assertEqual(self.blink.sync["test"].name, "test")
        self.assertEqual(self.blink.sync["test"].sync_id, 1234)
        self.assertEqual(self.blink.sync["test"].network_id, 5678)
        self.assertEqual(self.blink.sync["test"].serial, "12345678")
        self.assertEqual(self.blink.sync["test"].status, "foobar")

    @pytest.mark.asyncio
    async def test_sync_with_mixed_cameras(self, mock_resp):
        """Test sync module with mixed cameras attached."""
        resp_sync = {
            "syncmodule": {
                "network_id": 1234,
                "id": 1,
                "serial": 456,
                "status": "onboarded",
            }
        }
        resp_network_info = {"network": {"sync_module_error": False}}
        resp_videos = {"media": []}
        resp_empty = {}

        self.blink.sync["test"].camera_list = [
            {"name": "foo", "id": 10, "type": "default"},
            {"name": "bar", "id": 11, "type": "mini"},
            {"name": "fake", "id": 12, "type": "doorbell"},
        ]

        self.blink.homescreen = {
            "owls": [{"name": "bar", "id": 3}],
            "doorbells": [{"name": "fake", "id": 12}],
        }

        side_effect = [
            resp_sync,
            resp_network_info,
            resp_videos,
            resp_empty,
            resp_empty,
            resp_empty,
            resp_empty,
            resp_empty,
            resp_empty,
        ]

        mock_resp.side_effect = side_effect

        test_sync = self.blink.sync["test"]

        self.assertTrue(await test_sync.start())
        self.assertEqual(test_sync.cameras["foo"].__class__, BlinkCamera)
        self.assertEqual(test_sync.cameras["bar"].__class__, BlinkCameraMini)
        self.assertEqual(test_sync.cameras["fake"].__class__, BlinkDoorbell)

        # Now shuffle the cameras and see if it still works
        for i in range(0, 10):
            shuffle(test_sync.camera_list)
            mock_resp.side_effect = side_effect
            self.assertTrue(await test_sync.start())
            debug_msg = f"Iteration: {i}, {test_sync.camera_list}"
            self.assertEqual(
                test_sync.cameras["foo"].__class__, BlinkCamera, msg=debug_msg
            )
            self.assertEqual(
                test_sync.cameras["bar"].__class__, BlinkCameraMini, msg=debug_msg
            )
            self.assertEqual(
                test_sync.cameras["fake"].__class__, BlinkDoorbell, msg=debug_msg
            )

    @pytest.mark.asyncio
    async def test_init_local_storage(self, mock_resp):
        """Test initialization of local storage object."""
        json_fragment = """{
            "sync_modules": [
                {
                    "id": 123456,
                    "name": "test",
                    "local_storage_enabled": true,
                    "local_storage_compatible": true,
                    "local_storage_status": "active"
                }
            ]
        }"""
        self.blink.homescreen = json.loads(json_fragment)
        await self.blink.sync["test"]._init_local_storage(123456)
        self.assertTrue(self.blink.sync["test"].local_storage)

    @pytest.mark.asyncio
    async def test_update_local_storage_status(self, mock_resp):
        """Test local storage status is stored and exposed."""
        status = {
            "usb_storage_used": 97,
            "usb_storage_full": True,
            "sm_backup_enabled": True,
        }
        mock_resp.return_value = status
        self.blink.sync["test"]._local_storage["status"] = True
        self.blink.sync["test"].sync_id = 123456

        response = await self.blink.sync["test"].update_local_storage_status()

        self.assertEqual(response, status)
        self.assertEqual(self.blink.sync["test"].local_storage_status, status)
        self.assertEqual(self.blink.sync["test"].local_storage_used, 97)
        self.assertTrue(self.blink.sync["test"].local_storage_full)

    @pytest.mark.asyncio
    async def test_update_local_storage_status_inactive(self, mock_resp):
        """Test local storage status is skipped when storage is inactive."""
        self.blink.sync["test"]._local_storage["status"] = False

        response = await self.blink.sync["test"].update_local_storage_status()

        self.assertIsNone(response)
        mock_resp.assert_not_called()

    @pytest.mark.asyncio
    async def test_update_local_storage_status_unsupported(self, mock_resp):
        """Test an unsupported endpoint leaves status empty."""
        mock_resp.return_value = None
        self.blink.sync["test"]._local_storage["status"] = True

        response = await self.blink.sync["test"].update_local_storage_status()

        self.assertIsNone(response)
        self.assertEqual(self.blink.sync["test"].local_storage_status, {})
        self.assertIsNone(self.blink.sync["test"].local_storage_used)
        self.assertFalse(self.blink.sync["test"].local_storage_full)
