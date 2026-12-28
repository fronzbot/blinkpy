"""Tests camera and system functions."""

from unittest import mock, IsolatedAsyncioTestCase
import time
import random
from io import BufferedIOBase
import aiofiles
from blinkpy import blinkpy
from blinkpy.sync_module import BlinkSyncModule
from blinkpy.camera import BlinkCamera
from blinkpy.helpers.util import get_time, BlinkURLHandler


class MockSyncModule(BlinkSyncModule):
    """Mock blink sync module object."""

    async def get_network_info(self):
        """Mock network info method."""
        return True


class MockCamera(BlinkCamera):
    """Mock blink camera object."""

    def __init__(self, sync):
        """Initialize mock camera."""
        super().__init__(sync)
        self.camera_id = random.randint(1, 100000)

    async def update(self, config, force_cache=False, **kwargs):
        """Mock camera update method."""


class TestBlinkFunctions(IsolatedAsyncioTestCase):
    """Test Blink and BlinkCamera functions in blinkpy."""

    def setUp(self):
        """Set up Blink module."""
        self.blink = blinkpy.Blink(session=mock.AsyncMock())
        self.blink.urls = BlinkURLHandler("test")

    def tearDown(self):
        """Clean up after test."""
        self.blink = None

    def test_merge_cameras(self):
        """Test merge camera functionality."""
        first_dict = {"foo": "bar", "test": 123}
        next_dict = {"foobar": 456, "bar": "foo"}
        self.blink.sync["foo"] = BlinkSyncModule(self.blink, "foo", 1, [])
        self.blink.sync["bar"] = BlinkSyncModule(self.blink, "bar", 2, [])
        self.blink.sync["foo"].cameras = first_dict
        self.blink.sync["bar"].cameras = next_dict
        result = self.blink.merge_cameras()
        expected = {"foo": "bar", "test": 123, "foobar": 456, "bar": "foo"}
        self.assertEqual(expected, result)

    @mock.patch("blinkpy.blinkpy.api.request_clips")
    async def test_download_video_exit(self, mock_req):
        """Test we exit method when provided bad response."""
        blink = blinkpy.Blink(session=mock.AsyncMock())
        blink.last_refresh = 0
        mock_req.return_value = {}
        formatted_date = get_time(blink.last_refresh)
        expected_log = [
            f"INFO:blinkpy.blinkpy:Retrieving videos since {formatted_date}",
            "DEBUG:blinkpy.blinkpy:Processing page 1",
            "WARNING:blinkpy.blinkpy:Unexpected video list response on page 1: keys []",
        ]
        with self.assertLogs(level="DEBUG") as dl_log:
            await blink.download_videos("/tmp")
        self.assertListEqual(dl_log.output, expected_log)

    @mock.patch("blinkpy.blinkpy.api.request_clips")
    async def test_parse_downloaded_items(self, mock_req):
        """Test ability to parse downloaded items list."""
        blink = blinkpy.Blink(session=mock.AsyncMock())
        generic_entry = {
            "created_at": "1970",
            "device_name": "foo",
            "deleted": True,
            "media": "/bar.mp4",
        }
        result = [generic_entry]
        mock_req.return_value = {"media": result}
        blink.last_refresh = 0
        formatted_date = get_time(blink.last_refresh)
        expected_log = [
            f"INFO:blinkpy.blinkpy:Retrieving videos since {formatted_date}",
            "DEBUG:blinkpy.blinkpy:Processing page 1",
            "DEBUG:blinkpy.blinkpy:foo: /bar.mp4 is marked as deleted.",
        ]
        with self.assertLogs(level="DEBUG") as dl_log:
            await blink.download_videos("/tmp", stop=2, delay=0)
        self.assertListEqual(dl_log.output, expected_log)

    @mock.patch("blinkpy.blinkpy.api.request_clips")
    async def test_parse_downloaded_throttle(self, mock_req):
        """Test ability to parse downloaded items list."""
        generic_entry = {
            "created_at": "1970",
            "device_name": "foo",
            "deleted": False,
            "media": "/bar.mp4",
        }
        result = [generic_entry]
        mock_req.return_value = {"media": result}
        self.blink.last_refresh = 0
        start = time.time()
        await self.blink.download_videos("/tmp", stop=2, delay=0, debug=True)
        now = time.time()
        delta = now - start
        self.assertTrue(delta < 0.1)

        start = time.time()
        await self.blink.download_videos("/tmp", stop=2, delay=0.1, debug=True)
        now = time.time()
        delta = now - start
        self.assertTrue(delta >= 0.1)

    @mock.patch("blinkpy.blinkpy.api.request_clips")
    async def test_get_videos_metadata(self, mock_req):
        """Test ability to fetch videos metadata."""
        generic_entry = {
            "created_at": "1970",
            "device_name": "foo",
            "deleted": True,
            "media": "/bar.mp4",
        }
        result = [generic_entry]
        mock_req.return_value = {"media": result}
        self.blink.last_refresh = 0

        results = await self.blink.get_videos_metadata(stop=2)
        self.assertListEqual(results, result)

        results = await self.blink.get_videos_metadata(
            since="2018/07/28 12:33:00", stop=2
        )
        self.assertListEqual(results, result)

        mock_req.return_value = {"media": None}
        results = await self.blink.get_videos_metadata(stop=2)
        self.assertListEqual(results, [])

    @mock.patch("blinkpy.blinkpy.api.request_clips")
    async def test_get_videos_metadata_pages(self, mock_req):
        """Test get_videos_metadata follows the pagination key."""
        clip = {"created_at": "1970", "device_name": "foo", "media": "/bar.mp4"}
        mock_req.side_effect = (
            {"media": [clip], "pagination_key": "k1"},
            {"media": [clip], "pagination_key": None},
        )
        self.blink.last_refresh = 0
        self.assertListEqual(await self.blink.get_videos_metadata(), [clip, clip])
        self.assertEqual(
            mock_req.call_args_list,
            [
                mock.call(self.blink, time=0, pagination_key=None),
                mock.call(self.blink, time=0, pagination_key="k1"),
            ],
        )

    @mock.patch("blinkpy.blinkpy.api.http_get")
    async def test_do_http_get(self, mock_req):
        """Test ability to do_http_get."""
        blink = blinkpy.Blink(session=mock.AsyncMock())
        blink.urls = BlinkURLHandler("test")
        response = await blink.do_http_get("/path/to/request")
        self.assertTrue(response is not None)
        self.assertEqual(
            mock_req.call_args.kwargs["url"], f"{blink.urls.base_url}/path/to/request"
        )

    @mock.patch("blinkpy.blinkpy.api.request_clips")
    async def test_download_videos_deleted(self, mock_req):
        """Test ability to download videos."""
        generic_entry = {
            "created_at": "1970",
            "device_name": "foo",
            "deleted": True,
            "media": "/bar.mp4",
        }
        result = [generic_entry]
        mock_req.return_value = {"media": result}
        self.blink.last_refresh = 0
        formatted_date = get_time(self.blink.last_refresh)
        expected_log = [
            f"INFO:blinkpy.blinkpy:Retrieving videos since {formatted_date}",
            "DEBUG:blinkpy.blinkpy:Processing page 1",
            "DEBUG:blinkpy.blinkpy:foo: /bar.mp4 is marked as deleted.",
        ]
        with self.assertLogs(level="DEBUG") as dl_log:
            await self.blink.download_videos("/tmp", camera="foo", stop=2, delay=0)
        self.assertListEqual(dl_log.output, expected_log)

    @mock.patch("blinkpy.blinkpy.api.request_clips")
    @mock.patch("aiofiles.ospath.isfile")
    async def test_download_videos_file(self, mock_isfile, mock_req):
        """Test ability to download videos to a file."""
        generic_entry = {
            "created_at": "1970",
            "device_name": "foo",
            "deleted": False,
            "media": "/bar.mp4",
        }
        result = [generic_entry]
        mock_req.return_value = {"media": result}
        mock_isfile.return_value = False
        self.blink.last_refresh = 0
        self.blink.auth.session.get.return_value.status = 200

        aiofiles.threadpool.wrap.register(mock.MagicMock)(
            lambda *args, **kwargs: aiofiles.threadpool.AsyncBufferedIOBase(
                *args, **kwargs
            )
        )
        mock_file = mock.MagicMock(spec=BufferedIOBase)
        with mock.patch("aiofiles.threadpool.sync_open", return_value=mock_file):
            await self.blink.download_videos("/tmp", camera="foo", stop=2, delay=0)
            assert mock_file.write.call_count == 1

    @mock.patch("blinkpy.blinkpy.api.request_clips")
    @mock.patch("aiofiles.ospath.isfile")
    async def test_download_videos_file_exists(self, mock_isfile, mock_req):
        """Test ability to download videos with file exists."""
        generic_entry = {
            "created_at": "1970",
            "device_name": "foo",
            "deleted": False,
            "media": "/bar.mp4",
        }
        result = [generic_entry]
        mock_req.return_value = {"media": result}
        mock_isfile.return_value = True

        self.blink.last_refresh = 0
        formatted_date = get_time(self.blink.last_refresh)
        expected_log = [
            f"INFO:blinkpy.blinkpy:Retrieving videos since {formatted_date}",
            "DEBUG:blinkpy.blinkpy:Processing page 1",
            "INFO:blinkpy.blinkpy:/tmp/foo-1970.mp4 already exists, skipping...",
        ]
        with self.assertLogs(level="DEBUG") as dl_log:
            await self.blink.download_videos("/tmp", camera="foo", stop=2, delay=0)
            assert expected_log[0] in dl_log.output
            assert expected_log[1] in dl_log.output
            assert expected_log[2] in dl_log.output

    @mock.patch("blinkpy.blinkpy.api.request_clips")
    async def test_parse_camera_not_in_list(self, mock_req):
        """Test ability to parse downloaded items list."""
        generic_entry = {
            "created_at": "1970",
            "device_name": "foo",
            "deleted": True,
            "media": "/bar.mp4",
        }
        result = [generic_entry]
        mock_req.return_value = {"media": result}
        self.blink.last_refresh = 0
        formatted_date = get_time(self.blink.last_refresh)
        expected_log = [
            f"INFO:blinkpy.blinkpy:Retrieving videos since {formatted_date}",
            "DEBUG:blinkpy.blinkpy:Processing page 1",
            "DEBUG:blinkpy.blinkpy:Skipping videos for foo.",
        ]
        with self.assertLogs(level="DEBUG") as dl_log:
            await self.blink.download_videos("/tmp", camera="bar", stop=2, delay=0)
        self.assertListEqual(dl_log.output, expected_log)

    @mock.patch("blinkpy.blinkpy.api.request_clips")
    async def test_parse_malformed_entry(self, mock_req):
        """Test ability to parse downloaded items in malformed list."""
        self.blink.last_refresh = 0
        formatted_date = get_time(self.blink.last_refresh)
        generic_entry = {
            "created_at": "1970",
        }
        result = [generic_entry]
        mock_req.return_value = {"media": result}
        expected_log = [
            f"INFO:blinkpy.blinkpy:Retrieving videos since {formatted_date}",
            "DEBUG:blinkpy.blinkpy:Processing page 1",
            "INFO:blinkpy.blinkpy:Missing clip information, skipping...",
        ]
        with self.assertLogs(level="DEBUG") as dl_log:
            await self.blink.download_videos("/tmp", camera="bar", stop=2, delay=0)
        self.assertListEqual(dl_log.output, expected_log)

    @mock.patch("blinkpy.blinkpy.api.request_network_update")
    @mock.patch("blinkpy.auth.Auth.query")
    async def test_refresh(self, mock_req, mock_update):
        """Test ability to refresh system."""
        mock_update.return_value = {"network": {"sync_module_error": False}}
        mock_req.return_value.json = mock.AsyncMock(return_value={})
        self.blink.last_refresh = 0
        self.blink.available = True
        self.blink.auth.account_id = 1234
        self.blink.sync["foo"] = MockSyncModule(self.blink, "foo", 1, [])
        self.blink.cameras = {"bar": MockCamera(self.blink.sync)}
        self.blink.sync["foo"].cameras = self.blink.cameras
        self.assertTrue(await self.blink.refresh())

    @mock.patch("blinkpy.blinkpy.api.request_notification_flags")
    async def test_get_status(self, mock_req):
        """Test get of notification flags."""
        mock_req.return_value = {"notifications": {"foo": True}}
        self.assertDictEqual(await self.blink.get_status(), {"foo": True})

    @mock.patch("blinkpy.blinkpy.api.request_notification_flags")
    async def test_get_status_malformed(self, mock_req):
        """Test get of notification flags with malformed or None response."""
        mock_req.return_value = {"nobueno": {"foo": False}}
        self.assertDictEqual(await self.blink.get_status(), {"nobueno": {"foo": False}})
        mock_req.return_value = None
        self.assertDictEqual(await self.blink.get_status(), {})

    @mock.patch("blinkpy.blinkpy.api.request_set_notification_flag")
    async def test_set_status(self, mock_req):
        """Test set of notification flags."""
        mock_req.return_value = True
        self.assertTrue(await self.blink.set_status())

    @mock.patch("aiofiles.ospath.isfile")
    async def test_download_videos_skip_watched(self, mock_isfile):
        """Test download_videos skips watched clips when skip_watched=True."""
        mock_isfile.return_value = False
        self.blink.last_refresh = 0
        self.blink.auth.session.get.return_value.status = 200
        clips = [
            {
                "created_at": "2024-04-24T10:00:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "watched": True,
                "media": "/watched.mp4",
            },
            {
                "created_at": "2024-04-24T10:05:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "watched": False,
                "media": "/unwatched.mp4",
            },
        ]
        aiofiles.threadpool.wrap.register(mock.MagicMock)(
            lambda *args, **kwargs: aiofiles.threadpool.AsyncBufferedIOBase(
                *args, **kwargs
            )
        )
        mock_file = mock.MagicMock(spec=BufferedIOBase)
        with (
            mock.patch.object(
                self.blink,
                "get_videos_metadata",
                new_callable=mock.AsyncMock,
                return_value=clips,
            ),
            mock.patch.object(
                self.blink, "do_http_get", new_callable=mock.AsyncMock
            ) as mock_dl,
            mock.patch("aiofiles.threadpool.sync_open", return_value=mock_file),
        ):
            mock_dl.return_value.status = 200
            mock_dl.return_value.read = mock.AsyncMock(return_value=b"video")
            await self.blink.download_videos(
                "/tmp", camera="foo", stop=2, delay=0, skip_watched=True
            )
            self.assertEqual(
                [call.args[0] for call in mock_dl.call_args_list],
                ["/unwatched.mp4"],
            )

            mock_dl.reset_mock()
            await self.blink.download_videos(
                "/tmp", camera="foo", stop=2, delay=0, skip_watched=False
            )
            self.assertEqual(
                [call.args[0] for call in mock_dl.call_args_list],
                ["/watched.mp4", "/unwatched.mp4"],
            )

    @mock.patch("aiofiles.ospath.isfile")
    async def test_download_videos_since_filters_older(self, mock_isfile):
        """Test download_videos skips clips created before since."""
        mock_isfile.return_value = False
        self.blink.last_refresh = 0
        self.blink.auth.session.get.return_value.status = 200
        clips = [
            {
                "created_at": "2022-07-14T03:59:59+00:00",
                "device_name": "foo",
                "deleted": False,
                "media": "/older.mp4",
            },
            {
                "created_at": "2022-07-14T04:00:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "media": "/exact.mp4",
            },
            {
                "created_at": "2022-07-14T05:00:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "media": "/newer.mp4",
            },
        ]
        aiofiles.threadpool.wrap.register(mock.MagicMock)(
            lambda *args, **kwargs: aiofiles.threadpool.AsyncBufferedIOBase(
                *args, **kwargs
            )
        )
        mock_file = mock.MagicMock(spec=BufferedIOBase)
        with (
            mock.patch.object(
                self.blink,
                "get_videos_metadata",
                new_callable=mock.AsyncMock,
                return_value=clips,
            ),
            mock.patch.object(
                self.blink, "do_http_get", new_callable=mock.AsyncMock
            ) as mock_dl,
            mock.patch("aiofiles.threadpool.sync_open", return_value=mock_file),
        ):
            mock_dl.return_value.status = 200
            mock_dl.return_value.read = mock.AsyncMock(return_value=b"video")
            await self.blink.download_videos(
                "/tmp",
                since="2022-07-14T04:00:00+00:00",
                camera="foo",
                stop=2,
                delay=0,
            )
            self.assertEqual(
                [call.args[0] for call in mock_dl.call_args_list],
                ["/exact.mp4", "/newer.mp4"],
            )

    async def test_accept_language_header(self):
        """Test Accept-Language option on Blink and get_videos_metadata."""
        blink_de = blinkpy.Blink(
            session=mock.AsyncMock(), accept_language="de-DE,de;q=0.9"
        )
        blink_de.auth.token = "tok"
        self.assertEqual(blink_de.auth.header["Accept-Language"], "de-DE,de;q=0.9")

        self.blink.auth.token = "tok"
        self.assertNotIn("Accept-Language", self.blink.auth.header)
        with mock.patch.object(
            self.blink.auth, "query", new_callable=mock.AsyncMock
        ) as mock_query:
            mock_query.return_value = {"media": []}
            await self.blink.get_videos_metadata(
                since="2026-12-01T00:00:00+00:00",
                accept_language="hr-HR,hr;q=0.9",
            )
            sent_headers = mock_query.call_args.kwargs["headers"]
            self.assertEqual(sent_headers["Accept-Language"], "hr-HR,hr;q=0.9")
            self.assertNotIn("Accept-Language", self.blink.auth.header)

    @mock.patch("aiofiles.ospath.isfile")
    async def test_download_videos_skips_failed_response(self, mock_isfile):
        """Test download_videos skips writing files on None or non-200 response."""
        mock_isfile.return_value = False
        self.blink.last_refresh = 0
        self.blink.auth.session.get.return_value.status = 200
        clips = [
            {
                "created_at": "2024-04-24T10:00:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "media": "/none.mp4",
            },
            {
                "created_at": "2024-04-24T10:05:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "media": "/err500.mp4",
            },
        ]
        err_resp = mock.MagicMock()
        err_resp.status = 500
        err_resp.read = mock.AsyncMock(return_value=b"error")
        with (
            mock.patch.object(
                self.blink,
                "get_videos_metadata",
                new_callable=mock.AsyncMock,
                return_value=clips,
            ),
            mock.patch.object(
                self.blink,
                "do_http_get",
                new_callable=mock.AsyncMock,
                side_effect=[None, err_resp],
            ),
            mock.patch("aiofiles.threadpool.sync_open") as mock_open,
        ):
            await self.blink.download_videos("/tmp", camera="foo", stop=2, delay=0)
            mock_open.assert_not_called()

    @mock.patch("aiofiles.ospath.isfile")
    async def test_download_videos_thumbnails_default_false(self, mock_isfile):
        """Test download_videos does not download thumbnails by default."""
        mock_isfile.return_value = False
        self.blink.last_refresh = 0
        clips = [
            {
                "created_at": "2024-04-24T10:00:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "media": "/clip1.mp4",
                "thumbnail": "/thumb1.jpg",
            }
        ]
        aiofiles.threadpool.wrap.register(mock.MagicMock)(
            lambda *args, **kwargs: aiofiles.threadpool.AsyncBufferedIOBase(
                *args, **kwargs
            )
        )
        mock_file = mock.MagicMock(spec=BufferedIOBase)
        resp = mock.MagicMock()
        resp.status = 200
        resp.read = mock.AsyncMock(return_value=b"video")
        with (
            mock.patch.object(
                self.blink,
                "get_videos_metadata",
                new_callable=mock.AsyncMock,
                return_value=clips,
            ),
            mock.patch.object(
                self.blink,
                "do_http_get",
                new_callable=mock.AsyncMock,
                return_value=resp,
            ) as mock_dl,
            mock.patch("aiofiles.threadpool.sync_open", return_value=mock_file),
        ):
            await self.blink.download_videos("/tmp", camera="foo", stop=2, delay=0)
            self.assertEqual(
                [call.args[0] for call in mock_dl.call_args_list],
                ["/clip1.mp4"],
            )
            resp.release.assert_called_once()

    @mock.patch("aiofiles.ospath.isfile")
    async def test_download_videos_thumbnails_true(self, mock_isfile):
        """Test download_videos downloads both video and thumbnail when enabled."""
        mock_isfile.return_value = False
        self.blink.last_refresh = 0
        clips = [
            {
                "created_at": "2024-04-24T10:00:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "media": "/clip1.mp4",
                "thumbnail": "/thumb1.jpg",
            }
        ]
        aiofiles.threadpool.wrap.register(mock.MagicMock)(
            lambda *args, **kwargs: aiofiles.threadpool.AsyncBufferedIOBase(
                *args, **kwargs
            )
        )
        mock_file = mock.MagicMock(spec=BufferedIOBase)
        vid_resp = mock.MagicMock(status=200)
        vid_resp.read = mock.AsyncMock(return_value=b"video")
        thumb_resp = mock.MagicMock(status=200)
        thumb_resp.read = mock.AsyncMock(return_value=b"thumb")
        with (
            mock.patch.object(
                self.blink,
                "get_videos_metadata",
                new_callable=mock.AsyncMock,
                return_value=clips,
            ),
            mock.patch.object(
                self.blink,
                "do_http_get",
                new_callable=mock.AsyncMock,
                side_effect=[vid_resp, thumb_resp],
            ) as mock_dl,
            mock.patch(
                "aiofiles.threadpool.sync_open", return_value=mock_file
            ) as mock_open,
        ):
            await self.blink.download_videos(
                "/tmp", camera="foo", stop=2, delay=0, download_thumbnails=True
            )
            self.assertEqual(
                [call.args[0] for call in mock_dl.call_args_list],
                ["/clip1.mp4", "/thumb1.jpg"],
            )
            self.assertEqual(
                [call.args[0] for call in mock_open.call_args_list],
                [
                    "/tmp/foo-2024-04-24t10-00-00-00-00.mp4",
                    "/tmp/foo-2024-04-24t10-00-00-00-00.jpg",
                ],
            )
            vid_resp.release.assert_called_once()
            thumb_resp.release.assert_called_once()

    @mock.patch("aiofiles.ospath.isfile")
    async def test_download_videos_thumbnails_when_video_exists(self, mock_isfile):
        """Test thumbnail downloads when mp4 exists, and skips when jpg also exists."""
        self.blink.last_refresh = 0
        clips = [
            {
                "created_at": "2024-04-24T10:00:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "media": "/clip1.mp4",
                "thumbnail": "/thumb1.jpg",
            }
        ]
        aiofiles.threadpool.wrap.register(mock.MagicMock)(
            lambda *args, **kwargs: aiofiles.threadpool.AsyncBufferedIOBase(
                *args, **kwargs
            )
        )
        mock_file = mock.MagicMock(spec=BufferedIOBase)
        thumb_resp = mock.MagicMock(status=200)
        thumb_resp.read = mock.AsyncMock(return_value=b"thumb")
        mock_isfile.side_effect = lambda path: path.endswith(".mp4")
        with (
            mock.patch.object(
                self.blink,
                "get_videos_metadata",
                new_callable=mock.AsyncMock,
                return_value=clips,
            ),
            mock.patch.object(
                self.blink,
                "do_http_get",
                new_callable=mock.AsyncMock,
                return_value=thumb_resp,
            ) as mock_dl,
            mock.patch(
                "aiofiles.threadpool.sync_open", return_value=mock_file
            ) as mock_open,
        ):
            await self.blink.download_videos(
                "/tmp", camera="foo", stop=2, delay=0, download_thumbnails=True
            )
            self.assertEqual(
                [call.args[0] for call in mock_dl.call_args_list],
                ["/thumb1.jpg"],
            )
            self.assertEqual(
                [call.args[0] for call in mock_open.call_args_list],
                ["/tmp/foo-2024-04-24t10-00-00-00-00.jpg"],
            )

            mock_dl.reset_mock()
            mock_open.reset_mock()
            mock_isfile.side_effect = None
            mock_isfile.return_value = True
            await self.blink.download_videos(
                "/tmp", camera="foo", stop=2, delay=0, download_thumbnails=True
            )
            mock_dl.assert_not_called()
            mock_open.assert_not_called()

    @mock.patch("aiofiles.ospath.isfile")
    async def test_download_videos_thumbnails_missing_or_failed(self, mock_isfile):
        """Test missing thumbnail key and failed thumbnail response are handled."""
        mock_isfile.return_value = False
        self.blink.last_refresh = 0
        clips = [
            {
                "created_at": "2024-04-24T10:00:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "media": "/clip1.mp4",
            },
            {
                "created_at": "2024-04-24T10:05:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "media": "/clip2.mp4",
                "thumbnail": "/thumb2.jpg",
            },
            {
                "created_at": "2024-04-24T10:10:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "media": "/clip3.mp4",
                "thumbnail": "/thumb3.jpg",
            },
        ]
        aiofiles.threadpool.wrap.register(mock.MagicMock)(
            lambda *args, **kwargs: aiofiles.threadpool.AsyncBufferedIOBase(
                *args, **kwargs
            )
        )
        mock_file = mock.MagicMock(spec=BufferedIOBase)
        vid_resp = mock.MagicMock(status=200)
        vid_resp.read = mock.AsyncMock(return_value=b"video")
        err_resp = mock.MagicMock(status=500)
        err_resp.read = mock.AsyncMock(return_value=b"error")
        with (
            mock.patch.object(
                self.blink,
                "get_videos_metadata",
                new_callable=mock.AsyncMock,
                return_value=clips,
            ),
            mock.patch.object(
                self.blink,
                "do_http_get",
                new_callable=mock.AsyncMock,
                side_effect=[vid_resp, vid_resp, None, vid_resp, err_resp],
            ) as mock_dl,
            mock.patch(
                "aiofiles.threadpool.sync_open", return_value=mock_file
            ) as mock_open,
        ):
            await self.blink.download_videos(
                "/tmp", camera="foo", stop=2, delay=0, download_thumbnails=True
            )
            self.assertEqual(
                [call.args[0] for call in mock_dl.call_args_list],
                [
                    "/clip1.mp4",
                    "/clip2.mp4",
                    "/thumb2.jpg",
                    "/clip3.mp4",
                    "/thumb3.jpg",
                ],
            )
            self.assertEqual(mock_open.call_count, 3)
            err_resp.release.assert_called_once()

    @mock.patch("aiofiles.ospath.isfile")
    async def test_download_videos_thumbnails_custom_filename_format(self, mock_isfile):
        """Test thumbnail filename derives .jpg from custom filename_format."""
        mock_isfile.return_value = False
        self.blink.last_refresh = 0
        clips = [
            {
                "created_at": "2024-04-24T10:00:00+00:00",
                "device_name": "foo",
                "deleted": False,
                "media": "/clip1.mp4",
                "thumbnail": "/thumb1.jpg",
            }
        ]
        aiofiles.threadpool.wrap.register(mock.MagicMock)(
            lambda *args, **kwargs: aiofiles.threadpool.AsyncBufferedIOBase(
                *args, **kwargs
            )
        )
        mock_file = mock.MagicMock(spec=BufferedIOBase)
        resp = mock.MagicMock(status=200)
        resp.read = mock.AsyncMock(return_value=b"data")

        def custom_fmt(created_at, camera_name, path):
            return f"{path}/custom_{camera_name}.mp4"

        with (
            mock.patch.object(
                self.blink,
                "get_videos_metadata",
                new_callable=mock.AsyncMock,
                return_value=clips,
            ),
            mock.patch.object(
                self.blink,
                "do_http_get",
                new_callable=mock.AsyncMock,
                return_value=resp,
            ),
            mock.patch(
                "aiofiles.threadpool.sync_open", return_value=mock_file
            ) as mock_open,
        ):
            await self.blink.download_videos(
                "/tmp",
                camera="foo",
                stop=2,
                delay=0,
                filename_format=custom_fmt,
                download_thumbnails=True,
            )
            self.assertEqual(
                [call.args[0] for call in mock_open.call_args_list],
                ["/tmp/custom_foo.mp4", "/tmp/custom_foo.jpg"],
            )

    @mock.patch("blinkpy.blinkpy.api.request_clips")
    async def test_get_videos_metadata_filters_by_camera(self, mock_req):
        """Test get_videos_metadata filters results when camera is specified."""
        clips = [
            {"created_at": "1970", "device_name": "cam1", "media": "/1.mp4"},
            {"created_at": "1970", "device_name": "cam2", "media": "/2.mp4"},
        ]
        mock_req.return_value = {"media": clips, "pagination_key": None}
        self.blink.last_refresh = 0
        res = await self.blink.get_videos_metadata(camera="cam1")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["device_name"], "cam1")
