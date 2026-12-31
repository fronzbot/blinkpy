"""Test login handler."""

import asyncio
import time
from unittest import mock
from unittest import IsolatedAsyncioTestCase
from aiohttp import ClientConnectionError, ClientSession, ContentTypeError
from blinkpy.auth import (
    Auth,
    BlinkTwoFARequiredError,
    TokenRefreshFailed,
    BlinkBadResponse,
    NotFoundError,
    UnauthorizedError,
)
import blinkpy.helpers.constants as const
import tests.mock_responses as mresp

USERNAME = "foobar"
PASSWORD = "deadbeef"


class TestAuth(IsolatedAsyncioTestCase):
    """Test the Auth class in blinkpy."""

    async def asyncSetUp(self):
        """Set up Login Handler."""
        self.auth = Auth()

    async def asyncTearDown(self):
        """Clean up after test."""
        if (
            self.auth is not None
            and isinstance(self.auth.session, ClientSession)
            and not self.auth.session.closed
        ):
            await self.auth.session.close()
        self.auth = None

    @mock.patch("blinkpy.helpers.util.gen_uid")
    @mock.patch("blinkpy.auth.util.getpass")
    async def test_empty_init(self, getpwd, genuid):
        """Test initialization with no params."""
        auth = Auth()
        self.assertDictEqual(auth.data, {})
        getpwd.return_value = "bar"
        genuid.return_value = 1234
        with mock.patch("builtins.input", return_value="foo"):
            auth.validate_login()
        expected_data = {
            "username": "foo",
            "password": "bar",
            "uid": 1234,
            "device_id": const.DEVICE_ID,
        }
        self.assertDictEqual(auth.data, expected_data)

    @mock.patch("blinkpy.helpers.util.gen_uid")
    @mock.patch("blinkpy.auth.util.getpass")
    async def test_barebones_init(self, getpwd, genuid):
        """Test basebones initialization."""
        login_data = {"username": "foo", "password": "bar"}
        auth = Auth(login_data)
        self.assertDictEqual(auth.data, login_data)
        getpwd.return_value = "bar"
        genuid.return_value = 1234
        with mock.patch("builtins.input", return_value="foo"):
            auth.validate_login()
        expected_data = {
            "username": "foo",
            "password": "bar",
            "uid": 1234,
            "device_id": const.DEVICE_ID,
        }
        self.assertDictEqual(auth.data, expected_data)

    async def test_full_init(self):
        """Test full initialization."""
        login_data = {
            "username": "foo",
            "password": "bar",
            "token": "token",
            "host": "host",
            "region_id": "region_id",
            "client_id": "client_id",
            "account_id": "account_id",
            "uid": 1234,
            "notification_key": 4321,
            "device_id": "device_id",
        }
        auth = Auth(login_data)
        self.assertEqual(auth.token, "token")
        self.assertEqual(auth.host, "host")
        self.assertEqual(auth.region_id, "region_id")
        self.assertEqual(auth.client_id, "client_id")
        self.assertEqual(auth.account_id, "account_id")
        auth.validate_login()
        self.assertDictEqual(auth.login_attributes, login_data)

    async def test_login_attributes_without_password(self):
        """Test login_attributes leaves the password out when asked to."""
        auth = Auth(
            {"username": USERNAME, "password": PASSWORD, "refresh_token": "refresh"},
            no_prompt=True,
            save_password=False,
        )
        auth.validate_login()
        attributes = auth.login_attributes
        self.assertNotIn("password", attributes)
        self.assertEqual(attributes["username"], USERNAME)
        self.assertEqual(attributes["refresh_token"], "refresh")
        self.assertEqual(attributes["hardware_id"], auth.hardware_id)
        # The password is still held for the login flow itself.
        self.assertEqual(auth.data["password"], PASSWORD)

    async def test_login_attributes_with_password_default(self):
        """Test login_attributes keeps the password by default."""
        auth = Auth({"username": USERNAME, "password": PASSWORD}, no_prompt=True)
        self.assertEqual(auth.login_attributes["password"], PASSWORD)

    async def test_bad_response_code(self):
        """Check bad response code from server."""
        self.auth.is_errored = False
        fake_resp = mresp.MockResponse({"code": 404}, 404)
        with self.assertRaises(ClientConnectionError):
            await self.auth.validate_response(fake_resp, True)
        self.assertTrue(self.auth.is_errored)

        self.auth.is_errored = False
        fake_resp = mresp.MockResponse({"code": 101}, 401)
        with self.assertRaises(UnauthorizedError):
            await self.auth.validate_response(fake_resp, True)
        self.assertTrue(self.auth.is_errored)
        fake_resp = mresp.MockResponse({"code": 101}, 406, raise_error=ContentTypeError)
        with self.assertRaises(BlinkBadResponse):
            await self.auth.validate_response(fake_resp, True)
        self.assertTrue(self.auth.is_errored)

    async def test_good_response_code(self):
        """Check good response code from server."""
        fake_resp = mresp.MockResponse({"foo": "bar"}, 200)
        self.auth.is_errored = True
        self.assertEqual(
            await self.auth.validate_response(fake_resp, True), {"foo": "bar"}
        )
        self.assertFalse(self.auth.is_errored)

    async def test_response_not_json(self):
        """Check response when not json."""
        fake_resp = "foobar"
        self.auth.is_errored = True
        self.assertEqual(await self.auth.validate_response(fake_resp, False), "foobar")
        self.assertFalse(self.auth.is_errored)

    async def test_response_bad_json(self):
        """Check response when not json but expecting json."""
        self.auth.is_errored = False
        with self.assertRaises(BlinkBadResponse):
            await self.auth.validate_response(None, True)
        self.assertTrue(self.auth.is_errored)

    def test_header(self):
        """Test header data."""
        self.auth.token = "bar"
        expected_header = {
            # "APP-BUILD": const.APP_BUILD,
            "Authorization": "Bearer bar",
            # "User-Agent": const.DEFAULT_USER_AGENT,
            "Content-Type": "application/json",
        }
        self.assertDictEqual(self.auth.header, expected_header)

    def test_header_no_token(self):
        """Test header without token."""
        self.auth.token = None
        self.assertEqual(self.auth.header, None)

    @mock.patch("blinkpy.auth.Auth.validate_login")
    @mock.patch("blinkpy.auth.Auth._oauth_login_flow")
    async def test_auth_startup(self, mock_oauth, mock_validate):
        """Test auth startup."""
        mock_oauth.return_value = True
        await self.auth.startup()

    @mock.patch("blinkpy.auth.Auth._oauth_login_flow")
    @mock.patch("blinkpy.api.oauth_refresh_token")
    async def test_auth_startup_no_password_login(self, mock_refresh, mock_oauth):
        """Test startup raises instead of logging in when password login is off."""
        auth = Auth(
            {"refresh_token": "stale", "hardware_id": "not-a-uuid"},
            no_prompt=True,
            password_login=False,
        )
        mock_refresh.return_value = None
        with self.assertRaises(TokenRefreshFailed):
            await auth.startup()
        mock_refresh.side_effect = ClientConnectionError
        with self.assertRaises(TokenRefreshFailed):
            await auth.startup()
        mock_oauth.assert_not_called()

    @mock.patch("blinkpy.auth.Auth._oauth_login_flow")
    @mock.patch("blinkpy.api.oauth_refresh_token")
    async def test_auth_startup_no_password_login_refresh_ok(
        self, mock_refresh, mock_oauth
    ):
        """Test startup still refreshes tokens when password login is off."""
        auth = Auth(
            {
                "refresh_token": "good",
                "host": "host",
                "region_id": "region",
                "account_id": 1234,
            },
            no_prompt=True,
            password_login=False,
        )
        mock_refresh.return_value = {
            "access_token": "new-token",
            "refresh_token": "new-refresh",
            "expires_in": 3600,
        }
        await auth.startup()
        self.assertEqual(auth.token, "new-token")
        self.assertEqual(auth.refresh_token, "new-refresh")
        mock_oauth.assert_not_called()

    @mock.patch("blinkpy.auth.Auth._oauth_login_flow")
    @mock.patch("blinkpy.api.oauth_refresh_token")
    async def test_auth_startup_password_login_default(self, mock_refresh, mock_oauth):
        """Test startup still falls back to the login flow by default."""
        auth = Auth({"refresh_token": "stale"}, no_prompt=True)
        mock_refresh.return_value = None
        mock_oauth.return_value = True
        await auth.startup()
        mock_oauth.assert_called_once()

    @mock.patch("blinkpy.auth.Auth.query")
    async def test_refresh_tokens(self, mock_resp):
        """Test refresh token method."""
        mock_json = mock.AsyncMock(
            return_value={
                "access_token": "foobar",
                "expires_in": 14400,
                "refresh_token": "baz1",
                "scope": "client",
                "token_type": "Bearer",
            }
        )
        mock_resp.side_effect = [
            # first request simulates otp required
            mock.AsyncMock(status=200, json=mock_json),
            {"tier": "test", "account_id": 5678},
            mock.AsyncMock(status=400),
            mock.AsyncMock(status=200, json=mock.AsyncMock(side_effect=AttributeError)),
        ]

        self.auth.no_prompt = True
        self.assertTrue(await self.auth.refresh_tokens())
        self.assertEqual(self.auth.region_id, "test")
        self.assertEqual(self.auth.token, "foobar")
        self.assertEqual(self.auth.refresh_token, "baz1")
        self.assertEqual(self.auth.account_id, 5678)
        self.assertEqual(self.auth.user_id, None)

        with self.assertRaises(TokenRefreshFailed):
            await self.auth.refresh_tokens()

        with self.assertRaises(TokenRefreshFailed):
            await self.auth.refresh_tokens()

    @mock.patch("blinkpy.auth.Auth.query")
    async def test_refresh_token_otp_required(self, mock_resp):
        """Test refresh token method."""
        mock_resp.side_effect = [mock.AsyncMock(status=412)]

        self.auth.no_prompt = True
        with self.assertRaises(BlinkTwoFARequiredError):
            await self.auth.refresh_tokens()

    @mock.patch("blinkpy.auth.Auth.login")
    async def test_refresh_token_failed(self, mock_login):
        """Test refresh token failed."""
        mock_login.return_value = {}
        self.auth.is_errored = False
        with self.assertRaises(TokenRefreshFailed):
            await self.auth.refresh_tokens()
        self.assertTrue(self.auth.is_errored)

    async def test_non_json_body_is_not_logged(self):
        """Test a non-JSON response body stays out of the log."""
        fake_resp = mresp.MockResponse({}, 200, raise_error=ContentTypeError)
        fake_resp.text = mock.AsyncMock(return_value="<html>token=secret-value</html>")
        with self.assertLogs("blinkpy.auth", level="WARNING") as logs:
            with self.assertRaises(BlinkBadResponse):
                await self.auth.validate_response(fake_resp, True)
        output = "\n".join(logs.output)
        self.assertNotIn("secret-value", output)
        self.assertIn("status 200", output)
        self.assertIn("31 characters", output)

    @mock.patch("blinkpy.auth.Auth.login")
    async def test_malformed_login_response_is_not_logged(self, mock_login):
        """Test a malformed login response keeps its tokens out of the log."""
        # No expires_in, so extract_login_info raises KeyError.
        mock_login.return_value = {
            "access_token": "secret-access",
            "refresh_token": "secret-refresh",
        }
        with self.assertLogs("blinkpy.auth", level="ERROR") as logs:
            with self.assertRaises(TokenRefreshFailed):
                await self.auth.refresh_tokens()
        output = "\n".join(logs.output)
        self.assertNotIn("secret-access", output)
        self.assertNotIn("secret-refresh", output)
        self.assertIn("access_token", output)
        self.assertIn("refresh_token", output)

    @mock.patch("blinkpy.auth.Auth.login")
    async def test_malformed_login_response_not_a_dict(self, mock_login):
        """Test a login response that is not a dict is described by type."""
        mock_login.return_value = None
        with self.assertLogs("blinkpy.auth", level="ERROR") as logs:
            with self.assertRaises(TokenRefreshFailed):
                await self.auth.refresh_tokens()
        self.assertIn("NoneType", "\n".join(logs.output))

    async def test_need_refresh_without_refresh_token(self):
        """Test need_refresh returns False when refresh_token is None."""
        self.auth.refresh_token = None
        self.auth.expiration_date = 0
        self.assertFalse(self.auth.need_refresh())

    @mock.patch("blinkpy.auth.Auth.refresh_tokens")
    async def test_query_concurrent_refresh_uses_lock(self, mock_refresh):
        """Test concurrent queries only trigger one token refresh."""
        self.auth.session = MockSession()
        self.auth.refresh_token = "rt"
        self.auth.expiration_date = 0

        async def do_refresh(refresh=True):
            await asyncio.sleep(0.02)
            self.auth.token = "fresh_tok"
            self.auth.expiration_date = time.time() + 3600
            return True

        mock_refresh.side_effect = do_refresh
        with mock.patch.object(
            self.auth,
            "validate_response",
            new_callable=mock.AsyncMock,
            return_value="ok",
        ):
            res = await asyncio.gather(
                self.auth.query(
                    url="http://example.com", headers={"Authorization": "Bearer old"}
                ),
                self.auth.query(
                    url="http://example.com", headers={"Authorization": "Bearer old"}
                ),
            )
        self.assertEqual(res, ["ok", "ok"])
        self.assertEqual(mock_refresh.await_count, 1)

    @mock.patch("blinkpy.auth.Auth.login")
    @mock.patch("blinkpy.auth.api.oauth_refresh_token")
    async def test_refresh_tokens_oauth2(self, mock_oauth_refresh, mock_login):
        """Test refresh_tokens(refresh=True) uses OAuth v2 refresh endpoint."""
        self.auth._oauth_v2 = True
        self.auth.refresh_token = "old_refresh"
        self.auth.host = "prod.immedia-semi.com"
        self.auth.region_id = "prod"
        self.auth.account_id = 12345
        mock_oauth_refresh.return_value = {
            "access_token": "new_access",
            "refresh_token": "new_refresh",
            "expires_in": 3600,
        }
        self.assertTrue(await self.auth.refresh_tokens(refresh=True))
        mock_oauth_refresh.assert_awaited_once_with(
            self.auth, "old_refresh", self.auth.hardware_id
        )
        mock_login.assert_not_called()
        self.assertEqual(self.auth.token, "new_access")
        self.assertEqual(self.auth.refresh_token, "new_refresh")
        self.assertFalse(self.auth.is_errored)

        mock_oauth_refresh.return_value = None
        with self.assertRaises(TokenRefreshFailed):
            await self.auth.refresh_tokens(refresh=True)
        self.assertTrue(self.auth.is_errored)

    @mock.patch("blinkpy.auth.api.oauth_refresh_token")
    async def test_refresh_keeps_token_when_response_omits_it(self, mock_oauth_refresh):
        """Test the refresh token is kept if the response has no new one."""
        self.auth._oauth_v2 = True
        self.auth.refresh_token = "old_refresh"
        self.auth.host = "prod.immedia-semi.com"
        self.auth.region_id = "prod"
        self.auth.account_id = 12345
        mock_oauth_refresh.return_value = {
            "access_token": "new_access",
            "expires_in": 3600,
        }
        self.assertTrue(await self.auth.refresh_tokens(refresh=True))
        self.assertEqual(self.auth.token, "new_access")
        self.assertEqual(self.auth.refresh_token, "old_refresh")

        self.auth.expiration_date = 0
        self.assertTrue(self.auth.need_refresh())

    @mock.patch(
        "blinkpy.auth.Auth.validate_response", mock.AsyncMock(return_value="ok")
    )
    @mock.patch("blinkpy.auth.api.oauth_refresh_token")
    async def test_query_refresh_with_none_headers(self, mock_oauth_refresh):
        """Test query does not raise TypeError when headers is None on refresh."""
        await self.auth.session.close()
        self.auth.session = MockSession()
        self.auth._oauth_v2 = True
        self.auth.refresh_token = "old_refresh"
        self.auth.expiration_date = 0
        self.auth.host = "prod.immedia-semi.com"
        self.auth.region_id = "prod"
        self.auth.account_id = 12345
        mock_oauth_refresh.return_value = {
            "access_token": "new_access",
            "refresh_token": "new_refresh",
            "expires_in": 3600,
        }
        result = await self.auth.query(url="http://example.com", headers=None)
        self.assertEqual(result, "ok")
        self.assertEqual(self.auth.token, "new_access")

    @mock.patch("blinkpy.auth.api.request_logout")
    async def test_logout(self, mock_req):
        """Test logout method."""
        mock_blink = MockBlink(None)
        mock_req.return_value = True
        self.assertTrue(await self.auth.logout(mock_blink))

    @mock.patch(
        "blinkpy.auth.Auth.validate_response",
        mock.AsyncMock(side_effect=[UnauthorizedError, "foobar"]),
    )
    @mock.patch("blinkpy.auth.Auth.refresh_tokens", mock.AsyncMock(return_value=True))
    @mock.patch("blinkpy.auth.Auth.query", mock.AsyncMock(return_value="foobar"))
    async def test_query_retry(self):  # , mock_refresh, mock_validate):
        """Check handling of request retry."""
        self.auth.session = MockSession()
        self.assertEqual(await self.auth.query(url="http://example.com"), "foobar")

    @mock.patch("blinkpy.auth.Auth.validate_response")
    @mock.patch("blinkpy.auth.Auth.refresh_tokens")
    async def test_query_retry_failed(self, mock_refresh, mock_validate):
        """Check authorization failure is thrown."""
        self.auth.session = MockSession()
        mock_validate.side_effect = [
            BlinkBadResponse,
            UnauthorizedError,
        ]
        mock_refresh.return_value = True
        self.assertEqual(await self.auth.query(url="http://example.com"), None)
        with self.assertRaises(UnauthorizedError):
            await self.auth.query(url="http://example.com")

    @mock.patch("blinkpy.auth.Auth.validate_response")
    async def test_query(self, mock_validate):
        """Test query functions."""
        self.auth.session = MockSession_with_data()
        await self.auth.query("URL", "data", "headers", "get")
        await self.auth.query("URL", "data", "headers", "post")

        mock_validate.side_effect = NotFoundError("404 Not Found")
        with self.assertLogs("blinkpy.auth", level="WARNING") as log_ctx:
            self.assertIsNone(await self.auth.query("URL", "data", "headers", "get"))
        self.assertIn("404", log_ctx.output[0])
        self.assertNotIn("Connection error", log_ctx.output[0])

        mock_validate.side_effect = ClientConnectionError
        self.assertIsNone(await self.auth.query("URL", "data", "headers", "get"))

        mock_validate.side_effect = BlinkBadResponse
        self.assertIsNone(await self.auth.query("URL", "data", "headers", "post"))

        mock_validate.side_effect = UnauthorizedError
        with self.assertRaises(UnauthorizedError):
            await self.auth.query("URL", "data", "headers", "post")

    @mock.patch(
        "blinkpy.auth.Auth.validate_response", mock.AsyncMock(return_value="ok")
    )
    async def test_query_delete(self):
        """Test query sends a DELETE request for the delete request type."""
        self.auth.session = mock.AsyncMock()

        self.assertEqual(
            await self.auth.query("URL", "data", "headers", "delete"), "ok"
        )
        self.auth.session.delete.assert_awaited_once_with(
            url="URL", data="data", headers="headers", timeout=10
        )

    @mock.patch("blinkpy.auth.Auth.validate_response")
    @mock.patch("blinkpy.auth.Auth.validate_login")
    async def test_query_refresh_token_exists(
        self, mock_validate_login, mock_validate_response
    ):
        """Test query functions when refresh_token exists."""
        self.auth.session = mock.AsyncMock()
        mock_validate_response.side_effect = [
            mock.AsyncMock(status=200),
            mock.AsyncMock(status=200),
        ]
        self.auth.refresh_token = "baz1"
        self.auth.data = {"username": "foo", "password": "bar"}
        await self.auth.query("URL", "data", "headers", "get")

        self.assertEqual(mock_validate_login.call_count, 1)
        self.assertEqual(mock_validate_response.call_count, 2)
        self.auth.session.post.assert_called_with(
            url="https://api.oauth.blink.com/oauth/token",
            data="username=foo&client_id=android&scope=client&grant_type=refresh_token&refresh_token=baz1",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": const.DEFAULT_USER_AGENT,
                "hardware_id": self.auth.hardware_id,
                "2fa-code": "",
            },
            timeout=10,
        )

    @mock.patch("blinkpy.auth.Auth.validate_response")
    @mock.patch("blinkpy.auth.Auth.validate_login")
    async def test_query_auth_expired(
        self, mock_validate_login, mock_validate_response
    ):
        """Test query functions when auth token is expired."""
        self.auth.session = mock.AsyncMock()
        mock_validate_response.side_effect = [
            mock.AsyncMock(status=200),
            mock.AsyncMock(status=200),
        ]
        self.auth.expiration_date = time.time() - 100
        self.auth.data = {"username": "foo", "password": "bar"}
        self.auth.refresh_token = "baz1"

        await self.auth.query("URL", "data", "headers", "get")

        self.assertEqual(mock_validate_login.call_count, 1)
        self.assertEqual(mock_validate_response.call_count, 2)
        self.auth.session.post.assert_called_with(
            url="https://api.oauth.blink.com/oauth/token",
            data="username=foo&client_id=android&scope=client&grant_type=refresh_token&refresh_token=baz1",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": const.DEFAULT_USER_AGENT,
                "hardware_id": self.auth.hardware_id,
                "2fa-code": "",
            },
            timeout=10,
        )


class MockSession:
    """Object to mock a session."""

    async def get(self, *args, **kwargs):
        """Mock send function."""
        return None

    async def post(self, *args, **kwargs):
        """Mock send function."""
        return None


class MockSession_with_data:
    """Object to mock a session."""

    async def get(self, *args, **kwargs):
        """Mock send function."""
        response = mock.AsyncMock
        response.status = 400
        response.reason = "Some Reason"
        return response

    async def post(self, *args, **kwargs):
        """Mock send function."""
        response = mock.AsyncMock
        response.status = 400
        response.reason = "Some Reason"
        return response


class MockBlink:
    """Object to mock basic blink class."""

    def __init__(self, login_response):
        """Initialize mock blink class."""
        self.available = False
        self.login_response = login_response
