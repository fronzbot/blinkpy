"""Tests camera and system functions."""

import datetime
import logging
from unittest import IsolatedAsyncioTestCase
from unittest import mock
import aiofiles
from blinkpy.blinkpy import Blink
from blinkpy.helpers.util import BlinkURLHandler, to_alphanumeric
from blinkpy.sync_module import (
    BlinkSyncModule,
    BlinkOwl,
    BlinkLotus,
    LocalStorageMediaItem,
)
from blinkpy.camera import BlinkCamera
from tests.test_blink_functions import MockCamera
import tests.mock_responses as mresp
from .test_api import COMMAND_RESPONSE, COMMAND_COMPLETE

_LOGGER = logging.getLogger(__name__)
logging.basicConfig(filename="blinkpy_test.log", level=logging.DEBUG)
_LOGGER.setLevel(logging.DEBUG)


@mock.patch("blinkpy.auth.Auth.query", return_value={"status": 200})
class TestBlinkSyncModule(IsolatedAsyncioTestCase):
    """Test BlinkSyncModule functions in blinkpy."""

    def setUp(self):
        """Set up Blink module."""
        self.blink: Blink = Blink(motion_interval=0, session=mock.AsyncMock())
        self.blink.last_refresh = 0
        self.blink.urls = BlinkURLHandler("test")
        self.blink.sync["test"]: BlinkSyncModule = BlinkSyncModule(
            self.blink, "test", "1234", []
        )
        self.blink.sync["test"].network_info = {"network": {"armed": True}}
        self.camera: BlinkCamera = BlinkCamera(self.blink.sync)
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

    def tearDown(self):
        """Clean up after test."""
        self.blink = None
        self.camera = None
        self.mock_start = None

    def test_bad_status(self, mock_resp) -> None:
        """Check that we mark module unavailable on bad status."""
        self.blink.sync["test"].status = None
        self.blink.sync["test"].available = True
        self.assertFalse(self.blink.sync["test"].online)
        self.assertFalse(self.blink.sync["test"].available)

    async def test_arm(self, mock_resp) -> None:
        """Check that we arm and disarm a module."""
        self.assertTrue(await self.blink.sync["test"].async_arm(True))
        self.assertTrue(await self.blink.sync["test"].async_arm(False))

    def test_bad_arm(self, mock_resp) -> None:
        """Check that we mark module unavailable if bad arm status."""
        self.blink.sync["test"].network_info = None
        self.blink.sync["test"].available = True
        self.assertEqual(self.blink.sync["test"].arm, None)
        self.assertFalse(self.blink.sync["test"].available)
        self.blink.sync["test"].network_info = {}
        self.blink.sync["test"].available = True
        self.assertEqual(self.blink.sync["test"].arm, None)
        self.assertFalse(self.blink.sync["test"].available)

    def test_get_unique_info_valid_device(self, mock_resp) -> None:
        """Check that we get the correct info."""
        device = {
            "enabled": True,
            "name": "doorbell1",
        }
        self.blink.homescreen = {"doorbells": [device], "owls": []}
        self.assertEqual(self.blink.sync["test"].get_unique_info("doorbell1"), device)

    def test_get_unique_info_invalid_device(self, mock_resp) -> None:
        """Check what happens if the device does not exist."""
        device = {
            "enabled": True,
            "name": "doorbell1",
        }
        self.blink.homescreen = {"doorbells": [device], "owls": []}
        self.assertEqual(self.blink.sync["test"].get_unique_info("doorbell2"), None)

    def test_get_unique_info_same_name_other_network(self, mock_resp) -> None:
        """Check that a device with the same name on another network is skipped."""
        other = {"name": "Front", "id": 3, "network_id": 5678}
        device = {"name": "Front", "id": 4, "network_id": 1234}
        self.blink.homescreen = {"doorbells": [], "owls": [other]}
        self.assertIsNone(self.blink.sync["test"].get_unique_info("Front"))
        self.blink.homescreen["owls"].append(device)
        self.assertEqual(self.blink.sync["test"].get_unique_info("Front"), device)

    async def test_get_events(self, mock_resp) -> None:
        """Test get events function."""
        mock_resp.return_value = {"event": True}
        self.assertEqual(await self.blink.sync["test"].get_events(), True)

    @mock.patch(
        "blinkpy.api.request_sync_events",
        mock.AsyncMock(return_value={"BAD_event": True}),
    )
    async def test_get_events_malformed(self, mock_resp) -> None:
        """Test malformed event message."""
        self.assertFalse(await self.blink.sync["test"].get_events())

    @mock.patch("blinkpy.sync_module.BlinkSyncModule.get_events")
    async def test_get_events_fail(self, mock_get, mock_resp) -> None:
        """Test handling of failed get events function."""
        mock_resp.return_value = None
        mock_get.return_value = None
        self.assertFalse(await self.blink.sync["test"].get_events())
        mock_resp.return_value = {}
        mock_get.return_value = {}
        self.assertFalse(await self.blink.sync["test"].get_events())

    async def test_get_camera_info(self, mock_resp) -> None:
        """Test get camera info function."""
        mock_resp.return_value = {"camera": ["foobar"]}
        self.assertEqual(
            await self.blink.sync["test"].get_camera_info("1234"), "foobar"
        )
        self.assertEqual(self.blink.sync["test"].version, None)

    async def test_get_camera_info_fail(self, mock_resp) -> None:
        """Test handling of failed get camera info function."""
        mock_resp.return_value = None
        self.assertEqual(await self.blink.sync["test"].get_camera_info("1"), {})
        mock_resp.return_value = {}
        self.assertEqual(await self.blink.sync["test"].get_camera_info("1"), {})
        mock_resp.return_value = {"camera": None}
        self.assertEqual(await self.blink.sync["test"].get_camera_info("1"), {})

    async def test_get_network_info(self, mock_resp) -> None:
        """Test network retrieval."""
        mock_resp.return_value = {"network": {"sync_module_error": False}}
        self.assertTrue(await self.blink.sync["test"].get_network_info())
        mock_resp.return_value = {"network": {"sync_module_error": True}}
        self.assertFalse(await self.blink.sync["test"].get_network_info())

    async def test_get_network_info_failure(self, mock_resp) -> None:
        """Test failed network retrieval."""
        mock_resp.side_effect = (COMMAND_RESPONSE, COMMAND_COMPLETE)
        self.blink.sync["test"].available = True
        self.assertFalse(await self.blink.sync["test"].get_network_info())
        self.assertFalse(self.blink.sync["test"].available)
        self.blink.sync["test"].available = True
        mock_resp.side_effect = None
        self.assertFalse(await self.blink.sync["test"].get_network_info())
        self.assertFalse(self.blink.sync["test"].available)

    async def test_check_new_videos_startup(self, mock_resp) -> None:
        """Test that check_new_videos does not block startup."""
        sync_module = self.blink.sync["test"]
        self.blink.last_refresh = None
        self.assertFalse(await sync_module.check_new_videos())

    async def test_check_new_videos_failed(self, mock_resp) -> None:
        """Test method when response is unexpected."""
        generic_entry = {
            "device_name": "foo",
            "deleted": True,
            "media": "/bar.mp4",
        }
        result = [generic_entry]
        mock_resp.return_value = {"media": result}
        sync_module = self.blink.sync["test"]
        # I think this should be false - should the exception return False?
        self.assertTrue(await sync_module.check_new_videos())

        mock_resp.side_effect = [None, "just a string", {}]
        sync_module.cameras = {"foo": None}

        sync_module.motion["foo"] = True
        self.assertFalse(await sync_module.check_new_videos())
        self.assertFalse(sync_module.motion["foo"])

        sync_module.motion["foo"] = True
        self.assertFalse(await sync_module.check_new_videos())
        self.assertFalse(sync_module.motion["foo"])

        sync_module.motion["foo"] = True
        self.assertFalse(await sync_module.check_new_videos())
        self.assertFalse(sync_module.motion["foo"])

    async def test_unexpected_summary(self, mock_resp) -> None:
        """Test unexpected summary response."""
        self.mock_start[0] = None
        mock_resp.side_effect = self.mock_start
        self.assertFalse(await self.blink.sync["test"].start())

    async def test_summary_with_no_network_id(self, mock_resp) -> None:
        """Test handling of bad summary."""
        self.mock_start[0]["syncmodule"] = None
        mock_resp.side_effect = self.mock_start
        self.assertFalse(await self.blink.sync["test"].start())

    async def test_missing_key_startup(self, mock_resp) -> None:
        """Test for missing key at sync module startup."""
        del self.mock_start[0]["syncmodule"]["serial"]
        mock_resp.side_effect = self.mock_start
        self.assertFalse(await self.blink.sync["test"].start())

    async def test_summary_with_only_network_id(self, mock_resp) -> None:
        """Test handling of sparse summary."""
        self.mock_start[0]["syncmodule"] = {"network_id": 8675309}
        mock_resp.side_effect = self.mock_start
        await self.blink.sync["test"].start()
        self.assertEqual(self.blink.sync["test"].network_id, 8675309)

    async def test_unexpected_camera_info(self, mock_resp) -> None:
        """Test unexpected camera info response."""
        self.blink.sync["test"].cameras["foo"] = None
        self.mock_start[5] = None
        mock_resp.side_effect = self.mock_start
        await self.blink.sync["test"].start()
        self.assertEqual(self.blink.sync["test"].cameras, {"foo": None})

    async def test_missing_camera_info(self, mock_resp) -> None:
        """Test missing key from camera info response."""
        self.blink.sync["test"].cameras["foo"] = None
        self.mock_start[5] = {}
        await self.blink.sync["test"].start()
        self.assertEqual(self.blink.sync["test"].cameras, {"foo": None})

    def test_sync_attributes(self, mock_resp) -> None:
        """Test sync attributes."""
        self.assertEqual(self.blink.sync["test"].attributes["name"], "test")
        self.assertEqual(self.blink.sync["test"].attributes["network_id"], "1234")

    async def test_name_not_in_config(self, mock_resp) -> None:
        """Check that function exits when name not in camera_config."""
        test_sync = self.blink.sync["test"]
        test_sync.camera_list = [{"foo": "bar"}]
        self.assertTrue(await test_sync.update_cameras())

    async def test_camera_config_key_error(self, mock_resp) -> None:
        """Check that update returns False on KeyError."""
        test_sync = self.blink.sync["test"]
        test_sync.camera_list = [{"name": "foobar"}]
        self.assertFalse(await test_sync.update_cameras())

    @mock.patch(
        "blinkpy.sync_module.BlinkSyncModule.get_network_info",
        mock.AsyncMock(return_value=False),
    )
    async def test_refresh_network_info(self, mock_resp) -> None:
        """Test no network info on refresh."""
        self.assertFalse(await self.blink.sync["test"].refresh())

    async def test_update_local_storage_manifest(self, mock_resp) -> None:
        """Test getting the manifest from the sync module."""
        self.blink.auth.account_id = 10111213
        test_sync = self.blink.sync["test"]
        test_sync._local_storage["status"] = True
        test_sync.sync_id = 1234
        mock_resp.side_effect = [
            COMMAND_RESPONSE,
            COMMAND_COMPLETE,
            {
                "version": "1.0",
                "manifest_id": "4321",
                "clips": [
                    {
                        "id": "866333964",
                        "size": "234",
                        "camera_name": "BackDoor",
                        "created_at": "2022-12-01T21:11:50+00:00",
                    },
                    {
                        "id": "1568781420",
                        "size": "430",
                        "camera_name": "FrontDoor",
                        "created_at": "2022-12-01T21:11:22+00:00",
                    },
                    {
                        "id": "1289590916",
                        "size": "425",
                        "camera_name": "BackDoor",
                        "created_at": "2022-12-01T18:12:26+00:00",
                    },
                    {
                        "id": "1893118325",
                        "size": "186",
                        "camera_name": "FrontDoor",
                        "created_at": "2022-12-01T11:35:52+00:00",
                    },
                    {
                        "id": "2358747807",
                        "size": "452",
                        "camera_name": "Yard",
                        "created_at": "2022-12-01T11:34:55+00:00",
                    },
                ],
            },
        ]
        test_sync._names_table[to_alphanumeric("Front Door")] = "Front Door"
        test_sync._names_table[to_alphanumeric("Back Door")] = "Back Door"
        test_sync._names_table[to_alphanumeric("Yard")] = "Yard"
        await test_sync.update_local_storage_manifest()
        self.assertEqual(len(test_sync._local_storage["manifest"]), 5)
        self.assertEqual(
            test_sync._local_storage["manifest"][0].url(),
            "/api/v1/accounts/10111213/networks/1234/sync_modules/1234/local_storage/"
            + "manifest/4321/clip/request/2358747807",
        )
        self.assertEqual(
            test_sync._local_storage["manifest"][4].url(),
            "/api/v1/accounts/10111213/networks/1234/sync_modules/1234/local_storage/"
            + "manifest/4321/clip/request/866333964",
        )

    async def test_check_new_videos_with_local_storage(self, mock_resp) -> None:
        """Test checking new videos in local storage."""
        self.blink.auth.account_id = 10111213
        test_sync = self.blink.sync["test"]
        test_sync._local_storage["status"] = True
        test_sync.sync_id = 1234

        test_sync.cameras["Back Door"] = MockCamera(self.blink.sync)
        test_sync.cameras["Front_Door"] = MockCamera(self.blink.sync)
        created_at = (
            datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(seconds=60)
        ).isoformat()
        mock_resp.side_effect = [
            COMMAND_RESPONSE,
            COMMAND_COMPLETE,
            {
                "version": "1.0",
                "manifest_id": "4321",
                "clips": [
                    {
                        "id": "866333964",
                        "size": "234",
                        "camera_name": "BackDoor",
                        "created_at": f"{created_at}",
                    },
                    {
                        "id": "1568781420",
                        "size": "430",
                        "camera_name": "Front_Door",
                        "created_at": f"{created_at}",
                    },
                ],
            },
            {"media": []},
            COMMAND_RESPONSE,
            COMMAND_COMPLETE,
            COMMAND_RESPONSE,
            COMMAND_COMPLETE,
            {"media": []},
            COMMAND_RESPONSE,
            COMMAND_COMPLETE,
            COMMAND_RESPONSE,
            COMMAND_COMPLETE,
        ]

        test_sync._names_table[to_alphanumeric("Front_Door")] = "Front_Door"
        test_sync._names_table[to_alphanumeric("Back Door")] = "Back Door"
        await test_sync.update_local_storage_manifest()
        self.assertTrue(await test_sync.check_new_videos())
        self.assertTrue(await test_sync.check_new_videos())
        self.assertEqual(
            test_sync.last_records["Back Door"][0]["clip"],
            "/api/v1/accounts/10111213/networks/1234/sync_modules/1234/local_storage/"
            + "manifest/4321/clip/request/866333964",
        )
        self.assertEqual(
            test_sync.last_records["Front_Door"][0]["clip"],
            "/api/v1/accounts/10111213/networks/1234/sync_modules/1234/local_storage/"
            + "manifest/4321/clip/request/1568781420",
        )

    @mock.patch("blinkpy.sync_module.LocalStorageMediaItem.prepare_download")
    async def test_check_new_videos_local_storage_late_clip(
        self, mock_prepare, mock_resp
    ) -> None:
        """Test a clip that appears in a later manifest is not skipped."""
        test_sync = self.blink.sync["test"]
        test_sync._local_storage["status"] = True
        test_sync._local_storage["manifest_stale"] = False
        test_sync.cameras["Front_Door"] = MockCamera(self.blink.sync)
        mock_resp.return_value = {"media": []}
        now = datetime.datetime.now(datetime.timezone.utc)
        test_sync._local_storage["last_manifest_read"] = (
            now - datetime.timedelta(minutes=10)
        ).isoformat()

        def clip(item_id, minutes_ago):
            created_at = now - datetime.timedelta(minutes=minutes_ago)
            return LocalStorageMediaItem(
                item_id,
                "Front_Door",
                created_at.isoformat(),
                "100",
                "4321",
                "manifest/$manifest_id/clip/request/$clip_id",
            )

        # The first manifest only holds the clip that finished recording.
        test_sync._local_storage["manifest"].add(clip("1", 3))
        self.assertTrue(await test_sync.check_new_videos())
        self.assertEqual(
            test_sync.last_records["Front_Door"][0]["clip"],
            "manifest/4321/clip/request/1",
        )

        # A clip that started before this read finishes afterwards and only
        # shows up in the next manifest; it must still be picked up, and the
        # already processed clip must not be reported again.
        test_sync._local_storage["manifest"].add(clip("2", 1))
        self.assertTrue(await test_sync.check_new_videos())
        self.assertEqual(
            [r["clip"] for r in test_sync.last_records["Front_Door"]],
            ["manifest/4321/clip/request/2"],
        )

    @mock.patch("blinkpy.sync_module.BlinkSyncModule.poll_local_storage_manifest")
    # Need to mock out poll_local_storage_manifest due to retries timing out test
    async def test_check_no_missing_id_with_update_local_storage_manifest(
        self, mock_poll, mock_resp
    ) -> None:
        """Test checking missing ID in local storage update."""
        self.blink.auth.account_id = 10111213
        test_sync = self.blink.sync["test"]
        test_sync._local_storage["status"] = True
        test_sync.sync_id = 1234

        test_sync.cameras["Back Door"] = MockCamera(self.blink.sync)
        test_sync.cameras["Front_Door"] = MockCamera(self.blink.sync)
        mock_poll.return_value = [
            COMMAND_RESPONSE,
        ]
        test_sync._names_table[to_alphanumeric("Front_Door")] = "Front_Door"
        test_sync._names_table[to_alphanumeric("Back Door")] = "Back Door"

        self.assertIsNone(await test_sync.update_local_storage_manifest())

    async def test_check_missing_manifest_id_with_update_local_storage_manifest(
        self, mock_resp
    ) -> None:
        """Test checking missing manifest in update."""
        self.blink.auth.account_id = 10111213
        test_sync = self.blink.sync["test"]
        test_sync._local_storage["status"] = True
        test_sync.sync_id = 1234

        test_sync.cameras["Back Door"] = MockCamera(self.blink.sync)
        test_sync.cameras["Front_Door"] = MockCamera(self.blink.sync)
        created_at = (
            datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(seconds=60)
        ).isoformat()

        mock_resp.side_effect = [
            COMMAND_RESPONSE,
            COMMAND_COMPLETE,
            {
                "version": "1.0",
                "clips": [
                    {
                        "id": "866333964",
                        "size": "234",
                        "camera_name": "BackDoor",
                        "created_at": f"{created_at}",
                    },
                    {
                        "id": "1568781420",
                        "size": "430",
                        "camera_name": "Front_Door",
                        "created_at": f"{created_at}",
                    },
                ],
            },
        ]

        test_sync._names_table[to_alphanumeric("Front_Door")] = "Front_Door"
        test_sync._names_table[to_alphanumeric("Back Door")] = "Back Door"

        self.assertIsNone(await test_sync.update_local_storage_manifest())

    async def test_check_malformed_clips_with_update_local_storage_manifest(
        self, mock_resp
    ) -> None:
        """Test checking malformed clips in update."""
        self.blink.auth.account_id = 10111213
        test_sync = self.blink.sync["test"]
        test_sync._local_storage["status"] = True
        test_sync.sync_id = 1234

        test_sync.cameras["Back Door"] = MockCamera(self.blink.sync)
        test_sync.cameras["Front_Door"] = MockCamera(self.blink.sync)
        created_at = (
            datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(seconds=60)
        ).isoformat()

        mock_resp.side_effect = [
            COMMAND_RESPONSE,
            COMMAND_COMPLETE,
            {
                "version": "1.0",
                "manifest_id": "4321",
                "clips": [
                    {
                        "id": "866333964",
                        "camera_name": "BackDoor",
                        "created_at": f"{created_at}",
                    },
                    {
                        "id": "1568781420",
                        "size": "430",
                        "camera_name": "Front_Door",
                        "created_at": f"{created_at}",
                    },
                ],
            },
        ]
        test_sync._names_table[to_alphanumeric("Front_Door")] = "Front_Door"
        test_sync._names_table[to_alphanumeric("Back Door")] = "Back Door"

        self.assertIsNone(await test_sync.update_local_storage_manifest())

    async def test_check_poll_local_storage_manifest_retry(self, mock_resp) -> None:
        """Test checking poll local storage manifest retry logic."""
        self.blink.auth.account_id = 10111213
        test_sync = self.blink.sync["test"]
        test_sync._local_storage["status"] = True
        test_sync.sync_id = 1234

        test_sync.cameras["Back Door"] = MockCamera(self.blink.sync)
        test_sync.cameras["Front_Door"] = MockCamera(self.blink.sync)

        mock_resp.side_effect = [
            {"bad": "stuff"},  # bad command response, fall back to retry logic
            COMMAND_RESPONSE,
            COMMAND_COMPLETE,
        ]
        test_sync._names_table[to_alphanumeric("Front_Door")] = "Front_Door"
        test_sync._names_table[to_alphanumeric("Back Door")] = "Back Door"

        response = await test_sync.poll_local_storage_manifest(max_retries=2)
        self.assertEqual(
            response,
            COMMAND_RESPONSE,
        )

    async def test_sync_owl_init(self, mock_resp):
        """Test sync owl setup with no serial in response."""
        self.blink: Blink = Blink(motion_interval=0, session=mock.AsyncMock())
        self.blink.last_refresh = 0
        self.blink.urls = BlinkURLHandler("test")
        response_value = {"id": 489371591, "enabled": 123456, "serial": None}
        test = BlinkOwl(self.blink, "test", "1234", response=response_value)

        self.assertIsNotNone(test.serial)

        self.blink.homescreen = {"owls": {"enabled": True}}
        self.assertIsNone(await test.get_camera_info("test"))

    async def test_sync_lotus_init(self, mock_resp):
        """Test sync lotus setup with no serial in response."""
        self.blink: Blink = Blink(motion_interval=0, session=mock.AsyncMock())
        self.blink.last_refresh = 0
        self.blink.urls = BlinkURLHandler("test")
        response_value = {"id": 489371591, "enabled": 123456, "serial": None}
        test = BlinkLotus(self.blink, "test", "1234", response=response_value)

        self.assertIsNotNone(test.serial)

        self.blink.homescreen = {"doorbells": {"enabled": True}}
        self.assertIsNone(await test.get_camera_info("test"))

    async def test_local_storage_media_item(self, mock_resp):
        """Test local storage media properties."""
        blink: Blink = Blink(motion_interval=0, session=mock.AsyncMock())
        blink.last_refresh = 0
        blink.urls = BlinkURLHandler("test")
        item = LocalStorageMediaItem(
            "1234",
            "Backdoor",
            datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "432",
            " manifest_id",
            "url",
        )
        item2 = LocalStorageMediaItem(
            "1235",
            "Backdoor",
            datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "432",
            " manifest_id",
            "url",
        )
        self.assertEqual(item.id, 1234)
        self.assertEqual(item.size, "432")
        self.assertEqual(item.size_bytes, 432 * 1024)
        self.assertFalse(item == item2)

        item_int_size = LocalStorageMediaItem(
            "1236",
            "Backdoor",
            datetime.datetime.now(datetime.timezone.utc).isoformat(),
            128,
            " manifest_id",
            "url",
        )
        self.assertEqual(item_int_size.size_bytes, 128 * 1024)

        item_no_size = LocalStorageMediaItem(
            "1237",
            "Backdoor",
            datetime.datetime.now(datetime.timezone.utc).isoformat(),
            None,
            " manifest_id",
            "url",
        )
        self.assertIsNone(item_no_size.size_bytes)

        mock_resp.side_effect = [
            COMMAND_RESPONSE,
            COMMAND_COMPLETE,
        ]

        self.assertEqual(
            await item.prepare_download(blink, max_retries=1),
            COMMAND_RESPONSE,
        )

        with mock.patch("blinkpy.api.http_post", return_value=""):
            self.assertIsNone(await item2.prepare_download(blink, max_retries=0))

    async def test_poll_local_storage_manifest(self, mock_resp):
        """Test incorrect response."""
        with mock.patch("blinkpy.api.request_local_storage_manifest", return_value=""):
            self.assertIsNone(
                await self.blink.sync["test"].poll_local_storage_manifest(max_retries=0)
            )

    async def test_delete_video(self, mock_resp):
        """Test item delete."""
        blink: Blink = Blink(motion_interval=0, session=mock.AsyncMock())
        blink.last_refresh = 0
        blink.urls = BlinkURLHandler("test")
        item = LocalStorageMediaItem(
            "1234",
            "Backdoor",
            datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "432",
            " manifest_id",
            "url",
        )
        mock_resp.return_value = mresp.MockResponse({"status": 200}, 200)
        self.assertTrue(await item.delete_video(blink))

        mock_resp.return_value = mresp.MockResponse({"status": 400}, 400)
        self.assertFalse(await item.delete_video(blink, 1))

        mock_resp.return_value = None
        self.assertFalse(await item.delete_video(blink, 1))

    async def test_download_video(self, mock_resp):
        """Test item download."""
        blink: Blink = Blink(motion_interval=0, session=mock.AsyncMock())
        blink.last_refresh = 0
        blink.urls = BlinkURLHandler("test")
        item = LocalStorageMediaItem(
            "1234",
            "Backdoor",
            datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "432",
            " manifest_id",
            "url",
        )
        mock_file = mock.MagicMock()
        aiofiles.threadpool.wrap.register(mock.MagicMock)(
            lambda *args, **kwargs: aiofiles.threadpool.AsyncBufferedIOBase(
                *args, **kwargs
            )
        )
        with mock.patch("aiofiles.threadpool.sync_open", return_value=mock_file):
            mock_resp.return_value = mresp.MockResponse({"status": 200}, 200)
            self.assertTrue(await item.download_video(blink, "filename.mp4"))

            mock_resp.return_value = mresp.MockResponse({"status": 400}, 400)
            self.assertFalse(await item.download_video(blink, "filename.mp4", 1))

            mock_resp.return_value = None
            self.assertFalse(await item.download_video(blink, "filename.mp4", 1))

    @mock.patch("blinkpy.sync_module.LocalStorageMediaItem.download_video")
    @mock.patch("blinkpy.sync_module.LocalStorageMediaItem.delete_video")
    @mock.patch("blinkpy.sync_module.LocalStorageMediaItem.prepare_download")
    async def test_download_delete(self, mock_prepdl, mock_del, mock_dl, mock_resp):
        """Test download and delete."""
        blink: Blink = Blink(motion_interval=0, session=mock.AsyncMock())
        blink.last_refresh = 0
        blink.urls = BlinkURLHandler("test")
        item = LocalStorageMediaItem(
            "1234",
            "Backdoor",
            datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "432",
            " manifest_id",
            "url",
        )

        self.assertTrue(await item.download_video_delete(self.blink, "filename.mp4"))

        mock_prepdl.return_value = False
        self.assertFalse(await item.download_video_delete(self.blink, "filename.mp4"))

        mock_prepdl.return_value = mock.AsyncMock()
        mock_del.return_value = False
        self.assertFalse(await item.download_video_delete(self.blink, "filename.mp4"))

        mock_del.return_value = mock.AsyncMock()
        mock_dl.return_value = False
        self.assertFalse(await item.download_video_delete(self.blink, "filename.mp4"))

    async def test_update_cameras_resets_camera_type(self, mock_resp):
        """Test update_cameras does not leak mini/doorbell type to later cameras."""
        camera_list = [
            {"name": "mini_cam", "id": "1", "type": "mini"},
            {"name": "std_cam", "id": "2", "type": "xt2"},
        ]
        sync = BlinkSyncModule(self.blink, "test", "5678", camera_list)
        with (
            mock.patch.object(
                sync, "get_camera_info", new_callable=mock.AsyncMock, return_value={}
            ),
            mock.patch.object(sync, "get_unique_info", return_value=None),
        ):
            self.assertTrue(await sync.update_cameras())
        self.assertEqual(type(sync.cameras["mini_cam"]).__name__, "BlinkCameraMini")
        self.assertEqual(type(sync.cameras["std_cam"]).__name__, "BlinkCamera")

    async def test_refresh_retries_camera_without_startup_info(self, mock_resp):
        """Test a camera whose first info request failed is filled by a refresh."""
        sync = BlinkSyncModule(
            self.blink, "test", "5678", [{"name": "foo", "id": 10, "type": "default"}]
        )
        config = {"name": "foo", "id": 10, "network_id": 5678, "serial": "abc"}
        with (
            mock.patch(
                "blinkpy.api.request_camera_info",
                new_callable=mock.AsyncMock,
                side_effect=[None, {"camera": [config]}],
            ) as mock_info,
            mock.patch.object(sync, "get_network_info", return_value=True),
            mock.patch.object(sync, "check_new_videos"),
        ):
            self.assertTrue(await sync.update_cameras())
            self.assertIsNone(sync.cameras["foo"].serial)
            await sync.refresh()
        mock_info.assert_awaited_with(self.blink, "5678", "10")
        self.assertEqual(sync.cameras["foo"].serial, "abc")

    def test_local_storage_media_item_eq_hash_same_timestamp(self, mock_resp):
        """Test items with different IDs and identical timestamps are not equal."""
        ts = "2026-12-24T10:00:00+00:00"
        item_a = LocalStorageMediaItem("100", "Cam1", ts, 10, "m1", "url")
        item_b = LocalStorageMediaItem("101", "Cam2", ts, 10, "m1", "url")
        self.assertNotEqual(item_a, item_b)
        self.assertNotEqual(hash(item_a), hash(item_b))
        self.assertTrue(item_a < item_b)

    async def test_check_new_videos_unknown_camera_does_not_set_motion(self, mock_resp):
        """Test check_new_videos does not set motion for an unknown camera."""
        self.blink.last_refresh = 1000
        sync = self.blink.sync["test"]
        sync.network_info = {"network": {"armed": True}}
        sync._seen_cloud_clips = set()
        with mock.patch(
            "blinkpy.api.request_clips",
            new_callable=mock.AsyncMock,
            return_value={
                "media": [
                    {
                        "id": 99,
                        "device_name": "OtherSyncCam",
                        "media": "/clip.mp4",
                        "created_at": "2026-12-24T10:00:00+00:00",
                    }
                ]
            },
        ):
            await sync.check_new_videos()
        self.assertNotIn("OtherSyncCam", sync.motion)

    async def test_delete_all_local_storage_success(self, mock_resp):
        """Test delete_all_local_storage clears manifest and returns response."""
        sync = self.blink.sync["test"]
        sync.sync_id = "1234"
        sync._local_storage["status"] = True
        sync._local_storage["manifest_stale"] = False
        sync._local_storage["last_manifest_id"] = "m1"
        sync._local_storage["manifest"].add(
            LocalStorageMediaItem(
                "100", "Cam1", "2026-12-24T10:00:00+00:00", 10, "m1", "url"
            )
        )
        expected = {"id": 42, "state": "complete"}
        with mock.patch(
            "blinkpy.api.request_local_storage_delete_all",
            new_callable=mock.AsyncMock,
            return_value=expected,
        ) as mock_api:
            result = await sync.delete_all_local_storage()

        self.assertEqual(result, expected)
        mock_api.assert_awaited_once_with(self.blink, "1234", "1234")
        self.assertEqual(len(sync._local_storage["manifest"]), 0)
        self.assertTrue(sync._local_storage["manifest_stale"])
        self.assertIsNone(sync._local_storage["last_manifest_id"])

    async def test_delete_all_local_storage_inactive_and_failure(self, mock_resp):
        """Test delete_all_local_storage guards and API None failure."""
        sync = self.blink.sync["test"]
        sync.sync_id = "1234"
        with mock.patch(
            "blinkpy.api.request_local_storage_delete_all",
            new_callable=mock.AsyncMock,
        ) as mock_api:
            self.assertIsNone(await sync.delete_all_local_storage())
            mock_api.assert_not_awaited()

        sync._local_storage["status"] = True
        sync._local_storage["manifest_stale"] = False
        sync._local_storage["last_manifest_id"] = "m1"
        sync._local_storage["manifest"].add(
            LocalStorageMediaItem(
                "100", "Cam1", "2026-12-24T10:00:00+00:00", 10, "m1", "url"
            )
        )
        with mock.patch(
            "blinkpy.api.request_local_storage_delete_all",
            new_callable=mock.AsyncMock,
            return_value=None,
        ):
            self.assertIsNone(await sync.delete_all_local_storage())

        self.assertEqual(len(sync._local_storage["manifest"]), 1)
        self.assertFalse(sync._local_storage["manifest_stale"])
        self.assertEqual(sync._local_storage["last_manifest_id"], "m1")

    async def test_format_local_storage_success(self, mock_resp):
        """Test format_local_storage resets manifest/status even when unmounted."""
        sync = self.blink.sync["test"]
        sync.sync_id = "1234"
        sync._local_storage["compatible"] = True
        sync._local_storage["status"] = False
        sync._local_storage["manifest_stale"] = False
        sync._local_storage["last_manifest_id"] = "m1"
        sync._local_storage["manifest"].add(
            LocalStorageMediaItem(
                "100", "Cam1", "2026-12-24T10:00:00+00:00", 10, "m1", "url"
            )
        )
        sync._local_storage_status = {"usb_storage_used": 80}
        expected = {"id": 43, "state": "complete"}
        with mock.patch(
            "blinkpy.api.request_local_storage_format",
            new_callable=mock.AsyncMock,
            return_value=expected,
        ) as mock_api:
            result = await sync.format_local_storage()

        self.assertEqual(result, expected)
        mock_api.assert_awaited_once_with(self.blink, "1234", "1234")
        self.assertEqual(len(sync._local_storage["manifest"]), 0)
        self.assertTrue(sync._local_storage["manifest_stale"])
        self.assertIsNone(sync._local_storage["last_manifest_id"])
        self.assertEqual(sync._local_storage_status, {})

    async def test_format_local_storage_guards_and_failure(self, mock_resp):
        """Test format_local_storage guards and API None failure."""
        sync = self.blink.sync["test"]
        with mock.patch(
            "blinkpy.api.request_local_storage_format",
            new_callable=mock.AsyncMock,
        ) as mock_api:
            # Missing sync_id and compatible=False
            self.assertIsNone(await sync.format_local_storage())
            # sync_id set but compatible=False
            sync.sync_id = "1234"
            self.assertIsNone(await sync.format_local_storage())
            # compatible=True but sync_id=None
            sync.sync_id = None
            sync._local_storage["compatible"] = True
            self.assertIsNone(await sync.format_local_storage())
            mock_api.assert_not_awaited()

        sync.sync_id = "1234"
        sync._local_storage["manifest_stale"] = False
        sync._local_storage["last_manifest_id"] = "m1"
        sync._local_storage["manifest"].add(
            LocalStorageMediaItem(
                "100", "Cam1", "2026-12-24T10:00:00+00:00", 10, "m1", "url"
            )
        )
        sync._local_storage_status = {"usb_storage_used": 80}
        with mock.patch(
            "blinkpy.api.request_local_storage_format",
            new_callable=mock.AsyncMock,
            return_value=None,
        ):
            self.assertIsNone(await sync.format_local_storage())

        self.assertEqual(len(sync._local_storage["manifest"]), 1)
        self.assertFalse(sync._local_storage["manifest_stale"])
        self.assertEqual(sync._local_storage["last_manifest_id"], "m1")
        self.assertEqual(sync._local_storage_status, {"usb_storage_used": 80})

    async def test_eject_local_storage_success(self, mock_resp):
        """Test eject_local_storage marks status False and manifest stale."""
        sync = self.blink.sync["test"]
        sync.sync_id = "1234"
        sync._local_storage["status"] = True
        sync._local_storage["manifest_stale"] = False
        expected = {"id": 44, "state": "complete"}
        with mock.patch(
            "blinkpy.api.request_local_storage_eject",
            new_callable=mock.AsyncMock,
            return_value=expected,
        ) as mock_api:
            result = await sync.eject_local_storage()

        self.assertEqual(result, expected)
        mock_api.assert_awaited_once_with(self.blink, "1234", "1234")
        self.assertFalse(sync._local_storage["status"])
        self.assertTrue(sync._local_storage["manifest_stale"])

    async def test_eject_local_storage_inactive_and_failure(self, mock_resp):
        """Test eject_local_storage guards and API None failure."""
        sync = self.blink.sync["test"]
        sync.sync_id = "1234"
        with mock.patch(
            "blinkpy.api.request_local_storage_eject",
            new_callable=mock.AsyncMock,
        ) as mock_api:
            self.assertIsNone(await sync.eject_local_storage())
            mock_api.assert_not_awaited()

        sync._local_storage["status"] = True
        sync._local_storage["manifest_stale"] = False
        with mock.patch(
            "blinkpy.api.request_local_storage_eject",
            new_callable=mock.AsyncMock,
            return_value=None,
        ):
            self.assertIsNone(await sync.eject_local_storage())

        self.assertTrue(sync._local_storage["status"])
        self.assertFalse(sync._local_storage["manifest_stale"])

    async def test_mount_local_storage_success(self, mock_resp):
        """Test mount_local_storage marks status True and manifest stale."""
        sync = self.blink.sync["test"]
        sync.sync_id = "1234"
        sync._local_storage["compatible"] = True
        sync._local_storage["status"] = False
        sync._local_storage["manifest_stale"] = False
        expected = {"id": 45, "state": "complete"}
        with mock.patch(
            "blinkpy.api.request_local_storage_mount",
            new_callable=mock.AsyncMock,
            return_value=expected,
        ) as mock_api:
            result = await sync.mount_local_storage()

        self.assertEqual(result, expected)
        mock_api.assert_awaited_once_with(self.blink, "1234", "1234")
        self.assertTrue(sync._local_storage["status"])
        self.assertTrue(sync._local_storage["manifest_stale"])

    async def test_mount_local_storage_guards_and_failure(self, mock_resp):
        """Test mount_local_storage incompatible/sync_id guards and API None failure."""
        sync = self.blink.sync["test"]
        with mock.patch(
            "blinkpy.api.request_local_storage_mount",
            new_callable=mock.AsyncMock,
        ) as mock_api:
            self.assertIsNone(await sync.mount_local_storage())
            sync.sync_id = "1234"
            self.assertIsNone(await sync.mount_local_storage())
            sync.sync_id = None
            sync._local_storage["compatible"] = True
            self.assertIsNone(await sync.mount_local_storage())
            mock_api.assert_not_awaited()

        sync.sync_id = "1234"
        sync._local_storage["status"] = False
        sync._local_storage["manifest_stale"] = False
        with mock.patch(
            "blinkpy.api.request_local_storage_mount",
            new_callable=mock.AsyncMock,
            return_value=None,
        ):
            self.assertIsNone(await sync.mount_local_storage())

        self.assertFalse(sync._local_storage["status"])
        self.assertFalse(sync._local_storage["manifest_stale"])
