"""
Test full system.

Tests the system initialization and attributes of
the main Blink system.  Tests if we properly catch
any communication related errors at startup.
"""

from unittest import mock
from unittest import IsolatedAsyncioTestCase
import time
from aiohttp import ContentTypeError
from blinkpy.blinkpy import Blink, BlinkSetupError, LoginError, TokenRefreshFailed
from blinkpy.sync_module import BlinkOwl, BlinkLotus
from blinkpy.helpers.constants import __version__
import tests.mock_responses as mresp

SPECIAL = "!@#$%^&*()_+-=[]{}|/<>?,.'"


class TestBlinkSetup(IsolatedAsyncioTestCase):
    """Test the Blink class in blinkpy."""

    def setUp(self):
        """Initialize blink test object."""
        self.blink = Blink(session=mock.AsyncMock())
        self.blink.available = True

    def tearDown(self):
        """Cleanup blink test object."""
        self.blink = None

    async def test_initialization(self):
        """Verify we can initialize blink."""
        blink = Blink()
        self.assertEqual(blink.version, __version__)

    def test_network_id_failure(self):
        """Check that with bad network data a setup error is raised."""
        self.blink.networks = None
        with self.assertRaises(BlinkSetupError):
            self.blink.setup_network_ids()

    def test_multiple_networks(self):
        """Check that we handle multiple networks appropriately."""
        self.blink.networks = {
            "0000": {"onboarded": False, "name": "foo"},
            "5678": {"onboarded": True, "name": "bar"},
            "1234": {"onboarded": False, "name": "test"},
        }
        self.blink.setup_network_ids()
        self.assertTrue("5678" in self.blink.network_ids)

    def test_multiple_onboarded_networks(self):
        """Check that we handle multiple networks appropriately."""
        self.blink.networks = {
            "0000": {"onboarded": False, "name": "foo"},
            "5678": {"onboarded": True, "name": "bar"},
            "1234": {"onboarded": True, "name": "test"},
        }
        self.blink.setup_network_ids()
        self.assertTrue("0000" not in self.blink.network_ids)
        self.assertTrue("5678" in self.blink.network_ids)
        self.assertTrue("1234" in self.blink.network_ids)

    @mock.patch("blinkpy.blinkpy.time.time")
    async def test_throttle(self, mock_time):
        """Check throttling functionality."""
        now = self.blink.refresh_rate + 1
        mock_time.return_value = now
        self.assertEqual(self.blink.last_refresh, None)
        self.assertEqual(self.blink.check_if_ok_to_update(), True)
        self.assertEqual(self.blink.last_refresh, None)
        with (
            mock.patch(
                "blinkpy.sync_module.BlinkSyncModule.refresh", return_value=True
            ),
            mock.patch("blinkpy.blinkpy.Blink.get_homescreen", return_value=True),
        ):
            await self.blink.refresh(force=True)

        self.assertEqual(self.blink.last_refresh, now)
        self.assertEqual(self.blink.check_if_ok_to_update(), False)
        self.assertEqual(self.blink.last_refresh, now)

    async def test_not_available_refresh(self):
        """Check that setup_post_verify executes on refresh when not available."""
        self.blink.available = False
        with (
            mock.patch(
                "blinkpy.sync_module.BlinkSyncModule.refresh", return_value=True
            ),
            mock.patch("blinkpy.blinkpy.Blink.get_homescreen", return_value=True),
            mock.patch("blinkpy.blinkpy.Blink.setup_post_verify", return_value=True),
        ):
            self.assertTrue(await self.blink.refresh(force=True))
            with mock.patch("time.time", return_value=time.time() + 4):
                self.assertFalse(await self.blink.refresh())

    def test_sync_case_insensitive_dict(self):
        """Check that we can access sync modules ignoring case."""
        self.blink.sync["test"] = 1234
        self.assertEqual(self.blink.sync["test"], 1234)
        self.assertEqual(self.blink.sync["TEST"], 1234)
        self.assertEqual(self.blink.sync["tEsT"], 1234)

    def test_sync_special_chars(self):
        """Check that special chars can be used as sync name."""
        self.blink.sync[SPECIAL] = 1234
        self.assertEqual(self.blink.sync[SPECIAL], 1234)

    @mock.patch("blinkpy.api.request_camera_usage")
    @mock.patch("blinkpy.api.request_homescreen")
    async def test_setup_cameras(self, mock_home, mock_req):
        """Check retrieval of camera information."""
        mock_home.return_value = {}
        mock_req.return_value = {
            "networks": [
                {
                    "network_id": 1234,
                    "cameras": [
                        {"id": 5678, "name": "foo"},
                        {"id": 5679, "name": "bar"},
                        {"id": 5779, "name": SPECIAL},
                    ],
                },
                {"network_id": 4321, "cameras": [{"id": 0000, "name": "test"}]},
            ]
        }
        result = await self.blink.setup_camera_list()
        self.assertEqual(
            result,
            {
                "1234": [
                    {"name": "foo", "id": 5678, "type": "default"},
                    {"name": "bar", "id": 5679, "type": "default"},
                    {"name": SPECIAL, "id": 5779, "type": "default"},
                ],
                "4321": [{"name": "test", "id": 0000, "type": "default"}],
            },
        )

    @mock.patch("blinkpy.api.request_camera_usage")
    async def test_setup_cameras_failure(self, mock_home):
        """Check that on failure we raise a setup error."""
        mock_home.return_value = {}
        with self.assertRaises(BlinkSetupError):
            await self.blink.setup_camera_list()
        mock_home.return_value = None
        with self.assertRaises(BlinkSetupError):
            await self.blink.setup_camera_list()

    @mock.patch("blinkpy.api.request_homescreen")
    async def test_get_homescreen_no_response(self, mock_home):
        """Check that a failed homescreen request raises a setup error."""
        mock_home.return_value = None
        with self.assertRaises(BlinkSetupError):
            await self.blink.get_homescreen()

    @mock.patch("blinkpy.api.request_homescreen")
    async def test_get_homescreen_bad_response(self, mock_home):
        """Check that a non-JSON homescreen response raises a setup error."""
        for error in (ContentTypeError, ValueError):
            mock_home.return_value = mresp.MockResponse({}, 503, raise_error=error)
            with self.assertRaises(BlinkSetupError):
                await self.blink.get_homescreen()

    @mock.patch("blinkpy.api.request_homescreen_v4")
    @mock.patch("blinkpy.api.request_homescreen")
    async def test_dunlin_filled_from_v4_homescreen(self, mock_home, mock_v4):
        """A Mini Pan-Tilt 2K+ gets status, firmware and thumbnail from v4."""
        mock_home.return_value = mresp.MockResponse(
            {
                "owls": [
                    {
                        "id": 1,
                        "network_id": 10,
                        "name": "SERIAL",
                        "type": "dunlin",
                        "status": "offline",
                        "fw_version": "",
                        "thumbnail": None,
                    },
                    {
                        "id": 2,
                        "network_id": 10,
                        "name": "Mini",
                        "type": "owl",
                        "status": "online",
                        "thumbnail": "/mini",
                    },
                ]
            },
            200,
        )
        mock_v4.return_value = mresp.MockResponse(
            {
                "owls": [
                    {
                        "id": 1,
                        "network_id": 10,
                        "name": "Pan-Tilt",
                        "ring_device_type": "dunlin_camera",
                        "status": "online",
                        "fw_version": "cam-1.6.4422",
                        "thumbnail_timestamp": 1765600000000,
                    },
                ]
            },
            200,
        )
        await self.blink.get_homescreen()
        dunlin, mini = self.blink.homescreen["owls"]
        self.assertEqual(dunlin["name"], "SERIAL")
        self.assertEqual(dunlin["status"], "online")
        self.assertEqual(dunlin["fw_version"], "cam-1.6.4422")
        self.assertEqual(dunlin["thumbnail"], 1765600000000)
        self.assertEqual(dunlin["ring_device_type"], "dunlin_camera")
        self.assertEqual(mini["thumbnail"], "/mini")

    @mock.patch("blinkpy.api.request_homescreen_v4")
    @mock.patch("blinkpy.api.request_homescreen")
    async def test_dunlin_v4_nested_device(self, mock_home, mock_v4):
        """Values nested under "device" in the v4 entry are used too."""
        mock_home.return_value = mresp.MockResponse(
            {"owls": [{"id": 1, "network_id": 10, "name": "S", "type": "dunlin"}]}, 200
        )
        mock_v4.return_value = mresp.MockResponse(
            {
                "owls": [
                    {
                        "device": {
                            "id": 1,
                            "network_id": 10,
                            "status": "online",
                            "thumbnail": "/api/v3/media/x/thumbnail.jpg?ts=5&ext=",
                        }
                    }
                ]
            },
            200,
        )
        await self.blink.get_homescreen()
        owl = self.blink.homescreen["owls"][0]
        self.assertEqual(owl["status"], "online")
        self.assertEqual(owl["thumbnail"], "/api/v3/media/x/thumbnail.jpg?ts=5&ext=")

    @mock.patch("blinkpy.api.request_homescreen_v4")
    @mock.patch("blinkpy.api.request_homescreen")
    async def test_no_v4_request_without_dunlin(self, mock_home, mock_v4):
        """Accounts without a Pan-Tilt make no extra request."""
        mock_home.return_value = mresp.MockResponse(
            {"owls": [{"id": 2, "network_id": 10, "name": "Mini", "type": "owl"}]}, 200
        )
        await self.blink.get_homescreen()
        mock_v4.assert_not_called()

    @mock.patch("blinkpy.api.request_homescreen_v4")
    @mock.patch("blinkpy.api.request_homescreen")
    async def test_dunlin_v4_failure_keeps_v3(self, mock_home, mock_v4):
        """A failed or ambiguous v4 response leaves the v3 entry alone."""
        v3 = {
            "owls": [
                {
                    "id": 1,
                    "network_id": 10,
                    "name": "S",
                    "type": "dunlin",
                    "status": "offline",
                }
            ]
        }
        for v4 in (
            None,
            mresp.MockResponse({}, 503, raise_error=ValueError),
            mresp.MockResponse(
                {
                    "owls": [
                        {"id": 1, "network_id": 10, "status": "a"},
                        {"id": 1, "network_id": 10, "status": "b"},
                    ]
                },
                200,
            ),
        ):
            mock_home.return_value = mresp.MockResponse(
                {"owls": [dict(v3["owls"][0])]}, 200
            )
            mock_v4.return_value = v4
            await self.blink.get_homescreen()
            self.assertEqual(self.blink.homescreen["owls"][0]["status"], "offline")

    def test_setup_urls(self):
        """Check setup of URLS."""
        self.blink.auth.region_id = "test"
        self.blink.setup_urls()
        self.assertEqual(self.blink.urls.subdomain, "rest-test")

    def test_setup_urls_failure(self):
        """Check that on failure we raise a setup error."""
        self.blink.auth.region_id = None
        with self.assertRaises(BlinkSetupError):
            self.blink.setup_urls()

    @mock.patch("blinkpy.api.request_networks")
    async def test_setup_networks(self, mock_networks):
        """Check setup of networks."""
        mock_networks.return_value = {"summary": "foobar"}
        await self.blink.setup_networks()
        self.assertEqual(self.blink.networks, "foobar")

    @mock.patch("blinkpy.api.request_networks")
    async def test_setup_networks_failure(self, mock_networks):
        """Check that on failure we raise a setup error."""
        mock_networks.return_value = {}
        with self.assertRaises(BlinkSetupError):
            await self.blink.setup_networks()
        mock_networks.return_value = None
        with self.assertRaises(BlinkSetupError):
            await self.blink.setup_networks()

    def test_merge_cameras(self):
        """Test merging of cameras."""
        self.blink.sync = {
            "foo": MockSync({"test": 123, "foo": "bar"}),
            "bar": MockSync({"fizz": "buzz", "bar": "foo"}),
        }
        combined = self.blink.merge_cameras()
        self.assertEqual(combined["test"], 123)
        self.assertEqual(combined["foo"], "bar")
        self.assertEqual(combined["fizz"], "buzz")
        self.assertEqual(combined["bar"], "foo")

    def test_merge_cameras_case_insensitive(self):
        """Test that merged cameras are found regardless of case."""
        self.blink.sync = {
            "foo": MockSync({"Front Door": 1}),
            "bar": MockSync({"Garage": 2}),
        }
        combined = self.blink.merge_cameras()
        self.assertEqual(combined["front door"], 1)
        self.assertEqual(combined["GARAGE"], 2)
        self.assertEqual(list(combined), ["Front Door", "Garage"])

    @mock.patch("blinkpy.blinkpy.BlinkOwl.start")
    async def test_initialize_blink_minis(self, mock_start):
        """Test blink mini initialization."""
        mock_start.return_value = True
        self.blink.homescreen = {
            "owls": [
                {
                    "enabled": False,
                    "id": 1,
                    "name": "foo",
                    "network_id": 2,
                    "onboarded": True,
                    "status": "online",
                    "thumbnail": "/foo/bar",
                    "serial": "1234",
                },
                {
                    "enabled": True,
                    "id": 3,
                    "name": "bar",
                    "network_id": 4,
                    "onboarded": True,
                    "status": "online",
                    "thumbnail": "/foo/bar",
                    "serial": "abcd",
                },
            ]
        }
        self.blink.sync = {}
        await self.blink.setup_owls()
        self.assertEqual(self.blink.sync["foo"].__class__, BlinkOwl)
        self.assertEqual(self.blink.sync["bar"].__class__, BlinkOwl)
        self.assertEqual(self.blink.sync["foo"].arm, False)
        self.assertEqual(self.blink.sync["bar"].arm, True)
        self.assertEqual(self.blink.sync["foo"].name, "foo")
        self.assertEqual(self.blink.sync["bar"].name, "bar")

    async def test_blink_mini_cameras_returned(self):
        """Test that blink mini cameras are found if attached to sync module."""
        self.blink.network_ids = ["1234"]
        self.blink.homescreen = {
            "owls": [
                {
                    "id": 1,
                    "name": "foo",
                    "network_id": 1234,
                    "onboarded": True,
                    "enabled": True,
                    "status": "online",
                    "thumbnail": "/foo/bar",
                    "serial": "abc123",
                }
            ]
        }
        result = await self.blink.setup_owls()
        self.assertEqual(self.blink.network_ids, ["1234"])
        self.assertEqual(
            result, [{"1234": {"name": "foo", "id": "1234", "type": "mini"}}]
        )

        self.blink.no_owls = True
        self.blink.network_ids = []
        await self.blink.get_homescreen()
        result = await self.blink.setup_owls()
        self.assertEqual(self.blink.network_ids, [])
        self.assertEqual(result, [])

    @mock.patch("blinkpy.api.request_camera_usage")
    async def test_blink_mini_attached_to_sync(self, mock_usage):
        """Test that blink mini cameras are properly attached to sync module."""
        self.blink.network_ids = ["1234"]
        self.blink.homescreen = {
            "owls": [
                {
                    "id": 1,
                    "name": "foo",
                    "network_id": 1234,
                    "onboarded": True,
                    "enabled": True,
                    "status": "online",
                    "thumbnail": "/foo/bar",
                    "serial": "abc123",
                }
            ]
        }
        mock_usage.return_value = {"networks": [{"cameras": [], "network_id": 1234}]}
        result = await self.blink.setup_camera_list()
        self.assertEqual(
            result, {"1234": [{"name": "foo", "id": "1234", "type": "mini"}]}
        )

    @mock.patch("blinkpy.blinkpy.BlinkLotus.start")
    async def test_initialize_blink_doorbells(self, mock_start):
        """Test blink doorbell initialization."""
        mock_start.return_value = True
        self.blink.homescreen = {
            "doorbells": [
                {
                    "enabled": False,
                    "id": 1,
                    "name": "foo",
                    "network_id": 2,
                    "onboarded": True,
                    "status": "online",
                    "thumbnail": "/foo/bar",
                    "serial": "1234",
                },
                {
                    "enabled": True,
                    "id": 3,
                    "name": "bar",
                    "network_id": 4,
                    "onboarded": True,
                    "status": "online",
                    "thumbnail": "/foo/bar",
                    "serial": "abcd",
                },
            ]
        }
        self.blink.sync = {}
        await self.blink.setup_lotus()
        self.assertEqual(self.blink.sync["foo"].__class__, BlinkLotus)
        self.assertEqual(self.blink.sync["bar"].__class__, BlinkLotus)
        self.assertEqual(self.blink.sync["foo"].arm, False)
        self.assertEqual(self.blink.sync["bar"].arm, True)
        self.assertEqual(self.blink.sync["foo"].name, "foo")
        self.assertEqual(self.blink.sync["bar"].name, "bar")

    @mock.patch("blinkpy.api.request_camera_usage")
    async def test_blink_doorbell_attached_to_sync(self, mock_usage):
        """Test that blink doorbell cameras are properly attached to sync module."""
        self.blink.network_ids = ["1234"]
        self.blink.homescreen = {
            "doorbells": [
                {
                    "id": 1,
                    "name": "foo",
                    "network_id": 1234,
                    "onboarded": True,
                    "enabled": True,
                    "status": "online",
                    "thumbnail": "/foo/bar",
                    "serial": "abc123",
                }
            ]
        }
        mock_usage.return_value = {"networks": [{"cameras": [], "network_id": 1234}]}
        result = await self.blink.setup_camera_list()
        self.assertEqual(
            result, {"1234": [{"name": "foo", "id": "1234", "type": "doorbell"}]}
        )

    @mock.patch("blinkpy.api.request_camera_usage")
    async def test_blink_multi_doorbell(self, mock_usage):
        """Test that multiple doorbells are properly attached to sync module."""
        self.blink.network_ids = ["1234"]
        self.blink.homescreen = {
            "doorbells": [
                {
                    "id": 1,
                    "name": "foo",
                    "network_id": 1234,
                    "onboarded": True,
                    "enabled": True,
                    "status": "online",
                    "thumbnail": "/foo/bar",
                    "serial": "abc123",
                },
                {
                    "id": 2,
                    "name": "bar",
                    "network_id": 1234,
                    "onboarded": True,
                    "enabled": True,
                    "status": "online",
                    "thumbnail": "/bar/foo",
                    "serial": "zxc456",
                },
            ]
        }
        expected = {
            "1234": [
                {"name": "foo", "id": "1234", "type": "doorbell"},
                {"name": "bar", "id": "1234", "type": "doorbell"},
            ]
        }
        mock_usage.return_value = {"networks": [{"cameras": [], "network_id": 1234}]}
        result = await self.blink.setup_camera_list()
        self.assertEqual(result, expected)

    @mock.patch("blinkpy.api.request_camera_usage")
    async def test_blink_multi_mini(self, mock_usage):
        """Test that multiple minis are properly attached to sync module."""
        self.blink.network_ids = ["1234"]
        self.blink.homescreen = {
            "owls": [
                {
                    "id": 1,
                    "name": "foo",
                    "network_id": 1234,
                    "onboarded": True,
                    "enabled": True,
                    "status": "online",
                    "thumbnail": "/foo/bar",
                    "serial": "abc123",
                },
                {
                    "id": 2,
                    "name": "bar",
                    "network_id": 1234,
                    "onboarded": True,
                    "enabled": True,
                    "status": "online",
                    "thumbnail": "/bar/foo",
                    "serial": "zxc456",
                },
            ]
        }
        expected = {
            "1234": [
                {"name": "foo", "id": "1234", "type": "mini"},
                {"name": "bar", "id": "1234", "type": "mini"},
            ]
        }
        mock_usage.return_value = {"networks": [{"cameras": [], "network_id": 1234}]}
        result = await self.blink.setup_camera_list()
        self.assertEqual(result, expected)

    @mock.patch("blinkpy.api.request_camera_usage")
    async def test_blink_camera_mix(self, mock_usage):
        """Test that a mix of cameras are properly attached to sync module."""
        self.blink.network_ids = ["1234"]
        self.blink.homescreen = {
            "doorbells": [
                {
                    "id": 1,
                    "name": "foo",
                    "network_id": 1234,
                    "onboarded": True,
                    "enabled": True,
                    "status": "online",
                    "thumbnail": "/foo/bar",
                    "serial": "abc123",
                },
                {
                    "id": 2,
                    "name": "bar",
                    "network_id": 1234,
                    "onboarded": True,
                    "enabled": True,
                    "status": "online",
                    "thumbnail": "/bar/foo",
                    "serial": "zxc456",
                },
            ],
            "owls": [
                {
                    "id": 3,
                    "name": "dead",
                    "network_id": 1234,
                    "onboarded": True,
                    "enabled": True,
                    "status": "online",
                    "thumbnail": "/dead/beef",
                    "serial": "qwerty",
                },
                {
                    "id": 4,
                    "name": "beef",
                    "network_id": 1234,
                    "onboarded": True,
                    "enabled": True,
                    "status": "online",
                    "thumbnail": "/beef/dead",
                    "serial": "dvorak",
                },
            ],
        }
        expected = {
            "1234": [
                {"name": "foo", "id": "1234", "type": "doorbell"},
                {"name": "bar", "id": "1234", "type": "doorbell"},
                {"name": "dead", "id": "1234", "type": "mini"},
                {"name": "beef", "id": "1234", "type": "mini"},
                {"name": "normal", "id": "1234", "type": "default"},
            ]
        }
        mock_usage.return_value = {
            "networks": [
                {"cameras": [{"name": "normal", "id": "1234"}], "network_id": 1234}
            ]
        }
        result = await self.blink.setup_camera_list()
        self.assertTrue("1234" in result)
        for element in result["1234"]:
            self.assertTrue(element in expected["1234"])

    @mock.patch("blinkpy.api.request_camera_usage")
    async def test_setup_camera_list_mini_only_on_sync_network(self, mock_usage):
        """Test setup_camera_list handles sync network with only mini cameras."""
        self.blink.network_ids = ["1234"]
        self.blink.homescreen = {
            "owls": [{"name": "mini1", "network_id": 1234, "id": 999}]
        }
        mock_usage.return_value = {"networks": []}
        result = await self.blink.setup_camera_list()
        self.assertEqual(
            result, {"1234": [{"name": "mini1", "id": "1234", "type": "mini"}]}
        )

    @mock.patch("blinkpy.blinkpy.Blink.get_homescreen")
    @mock.patch("blinkpy.auth.Auth.startup")
    @mock.patch("blinkpy.blinkpy.Blink.setup_urls")
    @mock.patch("blinkpy.blinkpy.Blink.setup_post_verify")
    async def test_blink_start(
        self,
        mock_urls,
        mock_auth_startup,
        mock_setup_post_verify,
        mock_homescreen,
    ):
        """Test blink_start function."""

        self.assertTrue(await self.blink.start())

        self.blink.auth.no_prompt = True
        self.assertTrue(await self.blink.start())

        mock_homescreen.side_effect = [LoginError, TokenRefreshFailed]
        self.assertFalse(await self.blink.start())
        self.assertFalse(await self.blink.start())

    @mock.patch("blinkpy.blinkpy.Blink.get_homescreen")
    @mock.patch("blinkpy.blinkpy.Blink.setup_post_verify", return_value=False)
    async def test_refresh_returns_false_when_setup_post_verify_fails(
        self, mock_setup_post_verify, mock_homescreen
    ):
        """Test refresh returns False when setup_post_verify fails."""
        self.blink.available = False
        self.assertFalse(await self.blink.refresh(force=True))
        mock_homescreen.assert_not_called()

    @mock.patch("blinkpy.api.request_homescreen")
    @mock.patch("blinkpy.auth.Auth.startup")
    @mock.patch("blinkpy.blinkpy.Blink.setup_urls")
    async def test_blink_start_no_homescreen(
        self, mock_urls, mock_auth_startup, mock_home
    ):
        """Check that start fails cleanly when the homescreen request fails."""
        mock_home.return_value = None
        self.assertFalse(await self.blink.start())
        self.assertFalse(self.blink.available)

    def test_setup_login_ids(self):
        """Test setup_login_ids function."""

        self.blink.auth.client_id = 1
        self.blink.auth.account_id = 2
        self.assertEqual(self.blink.client_id, 1)
        self.assertEqual(self.blink.account_id, 2)

    @mock.patch("blinkpy.blinkpy.util.json_save")
    async def test_save(self, mock_util):
        """Test save function."""
        await self.blink.save("blah")
        self.assertEqual(mock_util.call_count, 1)

    @mock.patch("blinkpy.blinkpy.util.json_save")
    async def test_save_without_password(self, mock_util):
        """Test save leaves the password out when save_password is off."""
        self.blink.auth.data["password"] = "deadbeef"
        self.blink.auth.save_password = False
        await self.blink.save("blah")
        self.assertNotIn("password", mock_util.call_args.args[0])


class MockSync:
    """Mock sync module class."""

    def __init__(self, cameras):
        """Initialize fake class."""

        self.cameras = cameras
