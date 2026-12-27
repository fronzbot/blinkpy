"""Test various api functions."""

import json
import os
import tempfile
import unittest
from unittest import mock, IsolatedAsyncioTestCase
import time
from datetime import datetime, timezone
import aiofiles
from io import BufferedIOBase
from blinkpy.helpers.util import (
    json_load,
    json_save,
    Throttle,
    time_to_seconds,
    gen_uid,
    get_time,
    merge_dicts,
    backoff_seconds,
    BlinkException,
    CaseInsensitiveDict,
)
from blinkpy.helpers import constants as const


class TestUtil(IsolatedAsyncioTestCase):
    """Test the helpers/util module."""

    def setUp(self):
        """Initialize the blink module."""

    def tearDown(self):
        """Tear down blink module."""

    async def test_throttle(self):
        """Test the throttle decorator."""
        calls = []

        @Throttle(seconds=5)
        async def test_throttle(force=False):
            calls.append(1)

        now = int(time.time())

        # First call should fire
        await test_throttle()
        self.assertEqual(1, len(calls))

        # Call again, still should fire with delay
        await test_throttle()
        self.assertEqual(2, len(calls))
        assert int(time.time()) - now >= 5

        # Call with force
        await test_throttle(force=True)
        self.assertEqual(3, len(calls))

        # Call without throttle, fire with delay
        now = int(time.time())

        await test_throttle()
        self.assertEqual(4, len(calls))
        assert int(time.time()) - now >= 5

    async def test_throttle_per_instance(self):
        """Test that throttle is done once per instance of class."""

        class Tester:
            """A tester class for throttling."""

            async def test(self):
                """Test the throttle."""
                return True

        tester = Tester()
        throttled = Throttle(seconds=1)(tester.test)
        now = int(time.time())
        self.assertEqual(await throttled(), True)
        self.assertEqual(await throttled(), True)
        assert int(time.time()) - now >= 1

    async def test_throttle_multiple_objects(self):
        """Test that function is throttled even if called by multiple objects."""

        @Throttle(seconds=5)
        async def test_throttle_method():
            return True

        class Tester:
            """A tester class for throttling."""

            def test(self):
                """Test function for throttle."""
                return test_throttle_method()

        tester1 = Tester()
        tester2 = Tester()
        now = int(time.time())
        self.assertEqual(await tester1.test(), True)
        self.assertEqual(await tester2.test(), True)
        assert int(time.time()) - now >= 5

    async def test_throttle_on_two_methods(self):
        """Test that throttle works for multiple methods."""

        class Tester:
            """A tester class for throttling."""

            @Throttle(seconds=3)
            async def test1(self):
                """Test function for throttle."""
                return True

            @Throttle(seconds=5)
            async def test2(self):
                """Test function for throttle."""
                return True

        tester = Tester()
        now = int(time.time())

        self.assertEqual(await tester.test1(), True)
        self.assertEqual(await tester.test2(), True)
        self.assertEqual(await tester.test1(), True)
        assert int(time.time()) - now >= 3
        self.assertEqual(await tester.test2(), True)
        assert int(time.time()) - now >= 5

    def test_time_to_seconds(self):
        """Test time to seconds conversion."""
        correct_time = "1970-01-01T00:00:05+00:00"
        wrong_time = "1/1/1970 00:00:03"
        self.assertEqual(time_to_seconds(correct_time), 5)
        self.assertEqual(time_to_seconds("1970-01-01T01:00:05+01:00"), 5)
        self.assertFalse(time_to_seconds(wrong_time))
        self.assertFalse(time_to_seconds(None))

    async def test_throttle_updates_last_call_to_scheduled_time(self):
        """Test throttled call sets last_call to now + wait_time."""
        throttle = Throttle(seconds=5)

        @throttle
        async def noop():
            return True

        with (
            mock.patch("blinkpy.helpers.util.time.time", return_value=100),
            mock.patch(
                "blinkpy.helpers.util.sleep", new_callable=mock.AsyncMock
            ) as msleep,
        ):
            await noop()
            self.assertEqual(throttle.last_call, 100)
            await noop()
            msleep.assert_awaited_once_with(5)
            self.assertEqual(throttle.last_call, 105)

    async def test_json_save(self):
        """Check that the file is saved."""
        mock_file = mock.MagicMock()
        aiofiles.threadpool.wrap.register(mock.MagicMock)(
            lambda *args, **kwargs: aiofiles.threadpool.AsyncBufferedIOBase(
                *args, **kwargs
            )
        )
        with mock.patch(
            "aiofiles.threadpool.sync_open", return_value=mock_file
        ) as mock_open:
            await json_save('{"test":1,"test2":2}', "face.file")
            mock_open.assert_called_once()

    @unittest.skipIf(os.name == "nt", "POSIX file permissions")
    async def test_json_save_is_private(self):
        """Check that saved credentials are readable by the owner only."""
        old_umask = os.umask(0o022)
        try:
            with tempfile.TemporaryDirectory() as folder:
                new_file = os.path.join(folder, "creds.json")
                await json_save({"password": "deadbeef"}, new_file)
                self.assertEqual(os.stat(new_file).st_mode & 0o777, 0o600)

                old_file = os.path.join(folder, "old.json")
                with open(old_file, "w", encoding="utf-8") as handle:
                    handle.write("{}")
                os.chmod(old_file, 0o644)
                await json_save({"password": "deadbeef"}, old_file)
                self.assertEqual(os.stat(old_file).st_mode & 0o777, 0o600)
                with open(old_file, encoding="utf-8") as handle:
                    self.assertEqual(json.load(handle), {"password": "deadbeef"})
        finally:
            os.umask(old_umask)

    async def test_json_load_data(self):
        """Check that bad file is handled."""
        filename = "fake.file"
        aiofiles.threadpool.wrap.register(mock.MagicMock)(
            lambda *args, **kwargs: aiofiles.threadpool.AsyncBufferedIOBase(
                *args, **kwargs
            )
        )
        self.assertEqual(await json_load(filename), None)

        mock_file = mock.MagicMock(spec=BufferedIOBase)
        mock_file.name = filename
        mock_file.read.return_value = '{"some data":"more"}'
        with mock.patch("aiofiles.threadpool.sync_open", return_value=mock_file):
            self.assertNotEqual(await json_load(filename), None)

    async def test_json_load_bad_data(self):
        """Check that bad file is handled."""
        self.assertEqual(await json_load("fake.file"), None)
        filename = "fake.file"
        aiofiles.threadpool.wrap.register(mock.MagicMock)(
            lambda *args, **kwargs: aiofiles.threadpool.AsyncBufferedIOBase(
                *args, **kwargs
            )
        )
        self.assertEqual(await json_load(filename), None)

        mock_file = mock.MagicMock(spec=BufferedIOBase)
        mock_file.name = filename
        mock_file.read.return_value = ""
        with mock.patch("aiofiles.threadpool.sync_open", return_value=mock_file):
            self.assertEqual(await json_load("fake.file"), None)

    def test_gen_uid(self):
        """Test gen_uid formatting."""
        val1 = gen_uid(8)
        val2 = gen_uid(8, uid_format=True)

        self.assertEqual(len(val1), 16)

        self.assertTrue(val2.startswith("BlinkCamera_"))
        val2_cut = val2.split("_")
        val2_split = val2_cut[1].split("-")
        self.assertEqual(len(val2_split[0]), 8)
        self.assertEqual(len(val2_split[1]), 4)
        self.assertEqual(len(val2_split[2]), 4)
        self.assertEqual(len(val2_split[3]), 4)
        self.assertEqual(len(val2_split[4]), 12)

    def test_get_time(self):
        """Test the get time util."""
        self.assertEqual(
            get_time(),
            datetime.now(timezone.utc).strftime(const.TIMESTAMP_FORMAT),
        )

    def test_get_time_is_utc(self):
        """Test that get_time reports UTC fields with a UTC offset."""
        epoch = 1700000000
        self.assertEqual(get_time(epoch), "2023-11-14T22:13:20+0000")
        self.assertEqual(time_to_seconds(get_time(epoch)), epoch)

    def test_merge_dicts(self):
        """Test for duplicates message in merge dicts."""
        dict_A = {"key1": "value1", "key2": "value2"}
        dict_B = {"key1": "value1"}

        expected_log = [
            "WARNING:blinkpy.helpers.util:Duplicates found during merge: ['key1']. "
            "Renaming is recommended."
        ]

        with self.assertLogs(level="DEBUG") as merge_log:
            merge_dicts(dict_A, dict_B)
        self.assertListEqual(merge_log.output, expected_log)

    def test_backoff_seconds(self):
        """Test the backoff seconds function."""
        self.assertNotEqual(backoff_seconds(), None)

    def test_blink_exception(self):
        """Test the Blink Exception class."""
        test_exception = BlinkException([1, "No good"])
        self.assertEqual(test_exception.errid, 1)
        self.assertEqual(test_exception.message, "No good")

    def test_case_insensitive_dict(self):
        """Test CaseInsensitiveDict behavior."""
        cid = CaseInsensitiveDict({"Content-Type": "application/json"}, X_Custom=1)
        self.assertEqual(cid["content-type"], "application/json")
        self.assertEqual(cid["X_CUSTOM"], 1)
        self.assertIn("CONTENT-TYPE", cid)
        self.assertEqual(len(cid), 2)
        self.assertEqual(list(cid), ["Content-Type", "X_Custom"])

        cid["content-type"] = "text/plain"
        self.assertEqual(cid["Content-Type"], "text/plain")
        self.assertEqual(list(cid), ["content-type", "X_Custom"])
        self.assertEqual(
            dict(cid.lower_items()),
            {"content-type": "text/plain", "x_custom": 1},
        )

        copied = cid.copy()
        self.assertEqual(copied, cid)
        self.assertEqual(copied, {"CONTENT-TYPE": "text/plain", "x_custom": 1})
        self.assertNotEqual(copied, "not-a-mapping")

        del copied["x_custom"]
        self.assertNotIn("X_Custom", copied)
        self.assertIn("X_Custom", cid)
        self.assertEqual(repr(copied), "{'content-type': 'text/plain'}")
