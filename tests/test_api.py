"""Test api functions."""

from unittest import mock
from unittest import IsolatedAsyncioTestCase
from json import loads
from blinkpy import api
from blinkpy.blinkpy import Blink, util
from blinkpy.auth import Auth
from blinkpy.helpers import constants as const
import tests.mock_responses as mresp

COMMAND_RESPONSE = {"network_id": "12345", "id": "54321"}
COMMAND_COMPLETE = {"complete": True, "status_code": 908}
COMMAND_COMPLETE_BAD = {"complete": True, "status_code": 999}
COMMAND_NOT_COMPLETE = {"complete": False, "status_code": 908}
COMMAND_DONE = {"message": "Command 1234567890 set to :done", "code": 902}


@mock.patch("blinkpy.auth.Auth.query")
class TestAPI(IsolatedAsyncioTestCase):
    """Test the API class in blinkpy."""

    async def asyncSetUp(self):
        """Set up Login Handler."""
        self.blink = Blink(session=mock.AsyncMock())
        self.auth = Auth()
        self.blink.available = True
        self.blink.urls = util.BlinkURLHandler("region_id")
        self.auth.account_id = 1234
        self.auth.client_id = 5678

    def tearDown(self):
        """Clean up after test."""
        self.blink = None
        self.auth = None

    async def test_request_logout(self, mock_resp):
        """Test request_logout."""
        mock_resp.return_value = mresp.MockResponse({}, 200)
        response = await api.request_logout(self.blink)
        self.assertEqual(response.status, 200)

    async def test_request_networks(self, mock_resp):
        """Test request networks."""
        mock_resp.return_value = {"networks": "1234"}
        self.assertEqual(await api.request_networks(self.blink), {"networks": "1234"})

    async def test_request_user(self, mock_resp):
        """Test request_user."""
        mock_resp.return_value = {"user": "userid"}
        self.assertEqual(await api.request_user(self.blink), {"user": "userid"})

    async def test_request_network_status(self, mock_resp):
        """Test request network status."""
        mock_resp.return_value = {"user": "userid"}
        self.assertEqual(
            await api.request_network_status(self.blink, "network"), {"user": "userid"}
        )

    async def test_request_command_status(self, mock_resp):
        """Test command_status."""
        mock_resp.side_effect = ({"command": "done"}, COMMAND_COMPLETE)
        self.assertEqual(
            await api.request_command_status(self.blink, "network", "command"),
            {"command": "done"},
        )

    async def test_request_command_done(self, mock_resp):
        """Test command_done."""
        mock_resp.return_value = mresp.MockResponse(COMMAND_DONE, 200)
        response = await api.request_command_done(self.blink, "network", "1234567890")
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), COMMAND_DONE)

    async def test_request_new_image(self, mock_resp):
        """Test api request new image."""
        mock_resp.side_effect = (
            mresp.MockResponse(COMMAND_RESPONSE, 200),
            COMMAND_COMPLETE,
        )
        response = await api.request_new_image(self.blink, "network", "camera")
        self.assertEqual(response.status, 200)

    async def test_request_new_video(self, mock_resp):
        """Test api request new Video."""
        mock_resp.side_effect = (
            mresp.MockResponse(COMMAND_RESPONSE, 200),
            COMMAND_COMPLETE,
        )
        response = await api.request_new_video(self.blink, "network", "camera")
        self.assertEqual(response.status, 200)

    async def test_request_video_count(self, mock_resp):
        """Test api request video count."""
        mock_resp.return_value = {"count": "10"}
        self.assertEqual(await api.request_video_count(self.blink), {"count": "10"})

    async def test_request_clips_url(self, mock_resp):
        """Test request_clips posts to the v4 media URL."""
        self.blink.auth.account_id = 1234
        mock_resp.return_value = {"media": []}
        await api.request_clips(self.blink, time=0, pagination_key="k1")
        self.assertEqual(mock_resp.call_args.kwargs["reqtype"], "post")
        self.assertEqual(
            mock_resp.call_args.kwargs["url"],
            f"{self.blink.urls.base_url}/api/v4/accounts/1234"
            "/media?start_time=1970-01-01T00%3A00%3A00%2B0000&pagination_key=k1",
        )

    async def test_request_clips_strip_host(self, mock_resp):
        """Test request_clips removes the host from the video and thumbnail URLs."""
        video = "/api/v4/accounts/1/media/2/video/contents?x=1"
        thumb = "/api/v4/accounts/1/media/2/thumbnail/contents"
        mock_resp.return_value = {
            "media": [
                {"media": f"https://a.test{video}", "thumbnail": f"//a.test{thumb}"},
                {"media": "http://evil.test/x", "thumbnail": "evil.test"},
                {"media": "@evil.test/x"},
                {"media": "evil.test"},
            ]
        }
        self.assertEqual(
            (await api.request_clips(self.blink))["media"],
            [{"media": video, "thumbnail": thumb}, {"media": "/x", "thumbnail": None}],
        )

    async def test_request_clips_bad_response(self, mock_resp):
        """Test request_clips returns None for a bad response."""
        for response in (None, {}, {"media": None}, "just a string"):
            mock_resp.return_value = response
            self.assertIsNone(await api.request_clips(self.blink))

    async def test_request_clips_skip_no_video(self, mock_resp):
        """Test request_clips removes entries without a video."""
        mock_resp.return_value = {
            "media": [{"media": "/c"}, {"media": None}],
            "pagination_key": "k1",
            "page_size": 200,
        }
        self.assertEqual(
            await api.request_clips(self.blink),
            {"media": [{"media": "/c"}], "pagination_key": "k1"},
        )

    async def test_request_clips_skip_empty_page(self, mock_resp):
        """Test request_clips gets the next page if a page has no clip."""
        mock_resp.side_effect = (
            {"media": [{"media": None}], "pagination_key": "k1"},
            {"media": [{"media": "/c"}], "pagination_key": "k2"},
        )
        self.assertEqual(
            await api.request_clips(self.blink),
            {"media": [{"media": "/c"}], "pagination_key": "k2"},
        )
        self.assertEqual(mock_resp.call_count, 2)
        self.assertIn("&pagination_key=k1", mock_resp.call_args.kwargs["url"])

    async def test_request_clips_empty_last_page(self, mock_resp):
        """Test request_clips returns an empty page at the end of the list."""
        mock_resp.side_effect = (
            {"media": [{"media": None}], "pagination_key": "k1"},
            {"media": [{"media": None}]},
        )
        self.assertEqual(
            await api.request_clips(self.blink), {"media": [], "pagination_key": None}
        )
        self.assertEqual(mock_resp.call_count, 2)

    async def test_request_clips_repeated_key(self, mock_resp):
        """Test request_clips stops if the next key is the requested key."""
        mock_resp.side_effect = (
            {"media": [{"media": None}], "pagination_key": "k1"},
            {"media": [{"media": None}], "pagination_key": "k1"},
            {"media": [{"media": "/c"}]},
        )
        self.assertEqual(
            await api.request_clips(self.blink), {"media": [], "pagination_key": "k1"}
        )
        self.assertEqual(mock_resp.call_count, 2)

    async def test_request_clips_max_empty_pages(self, mock_resp):
        """Test request_clips stops after MAX_EMPTY_PAGES pages without a clip."""
        mock_resp.side_effect = [
            {"media": [], "pagination_key": f"k{i}"}
            for i in range(api.MAX_EMPTY_PAGES + 2)
        ]
        self.assertEqual(
            await api.request_clips(self.blink),
            {"media": [], "pagination_key": f"k{api.MAX_EMPTY_PAGES}"},
        )
        self.assertEqual(mock_resp.call_count, api.MAX_EMPTY_PAGES + 1)

    async def test_request_videos(self, mock_resp):
        """Test api request videos follows pages."""
        mock_resp.side_effect = (
            {"media": [{"media": "/c1"}], "pagination_key": "k1"},
            {"media": [{"media": "/c2"}], "pagination_key": None},
        )
        self.assertEqual(
            await api.request_videos(self.blink, page=2),
            {"media": [{"media": "/c2"}], "pagination_key": None},
        )
        self.assertIn("&pagination_key=k1", mock_resp.call_args.kwargs["url"])
        mock_resp.side_effect = ({"media": [{"media": "/c1"}], "pagination_key": None},)
        self.assertEqual(await api.request_videos(self.blink, page=3), {"media": []})

    async def test_request_videos_bad_response(self, mock_resp):
        """Test api request videos returns None for a bad response."""
        mock_resp.side_effect = (None,)
        self.assertIsNone(await api.request_videos(self.blink, page=3))
        first_page = {"media": [{"media": "/c"}], "pagination_key": "k1"}
        mock_resp.side_effect = (first_page, None)
        self.assertIsNone(await api.request_videos(self.blink, page=3))

    async def test_request_cameras(self, mock_resp):
        """Test api request cameras."""
        mock_resp.return_value = {"cameras": {"camera_id": 1}}
        self.assertEqual(
            await api.request_cameras(self.blink, "network"),
            {"cameras": {"camera_id": 1}},
        )

    async def test_request_camera_usage(self, mock_resp):
        """Test api request cameras."""
        mock_resp.return_value = {"cameras": "1111"}
        self.assertEqual(
            await api.request_camera_usage(self.blink), {"cameras": "1111"}
        )

    async def test_request_notification_flags(self, mock_resp):
        """Test notification flag request."""
        mock_resp.return_value = {"notifications": {"some_key": False}}
        self.assertEqual(
            await api.request_notification_flags(self.blink),
            {"notifications": {"some_key": False}},
        )

    async def test_request_set_notification_flag(self, mock_resp):
        """Test set of notification flags."""
        mock_resp.side_effect = (
            mresp.MockResponse(COMMAND_RESPONSE, 200),
            COMMAND_COMPLETE,
        )
        response = await api.request_set_notification_flag(self.blink, {})
        self.assertEqual(response.status, 200)

    async def test_request_motion_detection_enable(self, mock_resp):
        """Test  Motion detect enable."""
        mock_resp.side_effect = (
            mresp.MockResponse(COMMAND_RESPONSE, 200),
            COMMAND_COMPLETE,
        )
        response = await api.request_motion_detection_enable(
            self.blink, "network", "camera"
        )
        self.assertEqual(response.status, 200)

    async def test_request_motion_detection_disable(self, mock_resp):
        """Test  Motion detect enable."""
        mock_resp.side_effect = (
            mresp.MockResponse(COMMAND_RESPONSE, 200),
            COMMAND_COMPLETE,
        )
        response = await api.request_motion_detection_disable(
            self.blink, "network", "camera"
        )
        self.assertEqual(response.status, 200)

    async def test_request_local_storage_clip(self, mock_resp):
        """Test Motion detect enable."""
        mock_resp.side_effect = (
            mresp.MockResponse(COMMAND_RESPONSE, 200),
            COMMAND_COMPLETE,
        )
        response = await api.request_local_storage_clip(
            self.blink, "network", "sync_id", "manifest_id", "clip_id"
        )
        self.assertEqual(response.status, 200)

    async def test_request_local_storage_status(self, mock_resp):
        """Test request local storage status."""
        status = {
            "usb_storage_used": 97,
            "usb_storage_full": False,
            "sm_backup_enabled": True,
        }
        mock_resp.return_value = status
        response = await api.request_local_storage_status(
            self.blink, "network", "sync_id"
        )
        self.assertEqual(response, status)

    async def test_request_local_storage_delete_all(self, mock_resp):
        """Test deleting all local storage clips."""
        mock_resp.side_effect = (COMMAND_RESPONSE, COMMAND_COMPLETE)
        response = await api.request_local_storage_delete_all(
            self.blink, "network", "sync_id"
        )

        self.assertEqual(response, COMMAND_RESPONSE)
        self.assertEqual(mock_resp.call_args_list[0].kwargs["reqtype"], "delete")
        self.assertTrue(
            mock_resp.call_args_list[0]
            .kwargs["url"]
            .endswith("/networks/network/sync_modules/sync_id/local_storage")
        )

    async def test_request_local_storage_format(self, mock_resp):
        """Test formatting the local storage drive."""
        mock_resp.side_effect = (COMMAND_RESPONSE, COMMAND_COMPLETE)
        response = await api.request_local_storage_format(
            self.blink, "network", "sync_id"
        )

        self.assertEqual(response, COMMAND_RESPONSE)
        self.assertEqual(mock_resp.call_args_list[0].kwargs["reqtype"], "post")
        self.assertTrue(
            mock_resp.call_args_list[0]
            .kwargs["url"]
            .endswith("/sync_modules/sync_id/local_storage/format")
        )

    async def test_request_local_storage_eject(self, mock_resp):
        """Test ejecting the local storage drive."""
        mock_resp.side_effect = (COMMAND_RESPONSE, COMMAND_COMPLETE)
        response = await api.request_local_storage_eject(
            self.blink, "network", "sync_id"
        )

        self.assertEqual(response, COMMAND_RESPONSE)
        self.assertEqual(mock_resp.call_args_list[0].kwargs["reqtype"], "post")
        self.assertTrue(
            mock_resp.call_args_list[0]
            .kwargs["url"]
            .endswith("/sync_modules/sync_id/local_storage/eject")
        )

    async def test_request_local_storage_mount(self, mock_resp):
        """Test mounting the local storage drive."""
        mock_resp.side_effect = (COMMAND_RESPONSE, COMMAND_COMPLETE)
        response = await api.request_local_storage_mount(
            self.blink, "network", "sync_id"
        )

        self.assertEqual(response, COMMAND_RESPONSE)
        self.assertEqual(mock_resp.call_args_list[0].kwargs["reqtype"], "post")
        self.assertTrue(
            mock_resp.call_args_list[0]
            .kwargs["url"]
            .endswith("/sync_modules/sync_id/local_storage/mount")
        )

    async def test_request_get_config(self, mock_resp):
        """Test request get config."""
        mock_resp.return_value = {"config": "values"}
        self.assertEqual(
            await api.request_get_config(self.blink, "network", "camera_id", "owl"),
            {"config": "values"},
        )
        self.assertEqual(
            await api.request_get_config(
                self.blink, "network", "camera_id", "catalina"
            ),
            {"config": "values"},
        )

    async def test_request_update_config(self, mock_resp):
        """Test Motion detect enable."""
        mock_resp.return_value = mresp.MockResponse(COMMAND_RESPONSE, 200)
        response = await api.request_update_config(
            self.blink, "network", "camera_id", "owl"
        )
        self.assertEqual(response.status, 200)
        response = await api.request_update_config(
            self.blink, "network", "camera_id", "catalina"
        )
        self.assertEqual(response.status, 200)
        self.assertIsNone(
            await api.request_update_config(
                self.blink, "network", "camera_id", "other_camera"
            )
        )

    async def test_wait_for_command(self, mock_resp):
        """Test Motion detect enable."""
        mock_resp.side_effect = (COMMAND_NOT_COMPLETE, COMMAND_COMPLETE)
        response = await api.wait_for_command(self.blink, COMMAND_RESPONSE)
        assert response

        # mock_resp.side_effect = (COMMAND_NOT_COMPLETE, COMMAND_NOT_COMPLETE, None)
        # response = await api.wait_for_command(self.blink, COMMAND_RESPONSE)
        # self.assertFalse(response)

        mock_resp.side_effect = (COMMAND_COMPLETE_BAD, {})
        response = await api.wait_for_command(self.blink, COMMAND_RESPONSE)
        self.assertFalse(response)

        response = await api.wait_for_command(self.blink, None)
        self.assertFalse(response)

    async def test_request_camera_liveview_intent(self, mock_resp):
        """Test liveview intent override reaches the request body."""
        captured = {}

        async def fake_post(
            blink, url, is_retry=False, data=None, json=True, timeout=None
        ):
            captured["url"] = url
            captured["data"] = loads(data)
            return {"command_id": 1, "network_id": "net"}

        with mock.patch.object(api, "http_post", new=fake_post):
            with mock.patch.object(api, "wait_for_command", return_value=True):
                await api.request_camera_liveview(
                    self.blink,
                    "net",
                    "cam",
                    camera_type="mini",
                    intent="extended_liveview",
                )
        self.assertIn("/owls/cam/liveview", captured["url"])
        self.assertEqual(captured["data"]["intent"], "extended_liveview")

    async def test_request_camera_liveview_default_intent(self, mock_resp):
        """Test liveview defaults to the liveview intent."""
        captured = {}

        async def fake_post(
            blink, url, is_retry=False, data=None, json=True, timeout=None
        ):
            captured["data"] = loads(data)
            return {"command_id": 1, "network_id": "net"}

        with mock.patch.object(api, "http_post", new=fake_post):
            with mock.patch.object(api, "wait_for_command", return_value=True):
                await api.request_camera_liveview(
                    self.blink, "net", "cam", camera_type="mini"
                )
        self.assertEqual(captured["data"]["intent"], "liveview")

    async def test_http_get_forwards_timeout(self, mock_resp):
        """Test http_get passes its timeout on to Auth.query."""
        mock_resp.return_value = {}
        await api.http_get(self.blink, "https://example.com", timeout=90)
        self.assertEqual(mock_resp.call_args.kwargs["timeout"], 90)
        await api.http_get(self.blink, "https://example.com")
        self.assertEqual(mock_resp.call_args.kwargs["timeout"], const.TIMEOUT)

    async def test_http_post_forwards_timeout(self, mock_resp):
        """Test http_post passes its timeout on to Auth.query."""
        mock_resp.return_value = {}
        await api.http_post(self.blink, "https://example.com", timeout=90)
        self.assertEqual(mock_resp.call_args.kwargs["timeout"], 90)
        await api.http_post(self.blink, "https://example.com")
        self.assertEqual(mock_resp.call_args.kwargs["timeout"], const.TIMEOUT)

    async def test_media_downloads_get_media_timeout(self, mock_resp):
        """Test a clip download reaches Auth.query with TIMEOUT_MEDIA."""
        mock_resp.return_value = mresp.MockResponse({}, 200)
        await self.blink.do_http_get("/api/v3/media/clip.mp4")
        self.assertEqual(mock_resp.call_args.kwargs["timeout"], const.TIMEOUT_MEDIA)
