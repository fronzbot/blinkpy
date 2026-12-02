"""Tests how get_videos_metadata reports a bad video list reply."""

from unittest import mock, IsolatedAsyncioTestCase
from blinkpy import blinkpy

# get_videos_metadata() asks api.request_videos for each page (request_clips once the
# v4 clip list lands); patch whichever one this version calls.
LIST_CALL = (
    "request_clips" if hasattr(blinkpy.api, "request_clips") else "request_videos"
)


class TestVideoListReply(IsolatedAsyncioTestCase):
    """An error reply or no reply is a warning; an empty list is not."""

    def setUp(self):
        """Set up a Blink instance."""
        self.blink = blinkpy.Blink(session=mock.AsyncMock())
        self.blink.last_refresh = 0

    async def fetch(self, reply, level):
        """Return (videos, log lines) for one reply to the first page."""
        with mock.patch.object(blinkpy.api, LIST_CALL, return_value=reply):
            with self.assertLogs(level=level) as logs:
                videos = await self.blink.get_videos_metadata(stop=2)
        return videos, logs.output

    async def test_empty_list_is_no_videos(self):
        """An empty media list still logs the INFO line and nothing louder."""
        videos, logs = await self.fetch({"media": []}, "INFO")
        self.assertListEqual(videos, [])
        self.assertIn("INFO:blinkpy.blinkpy:No videos found on page 1. Exiting.", logs)
        self.assertFalse([line for line in logs if line.startswith("WARNING")])

    async def test_error_reply_is_a_warning(self):
        """An error reply logs its message and code."""
        videos, logs = await self.fetch(
            {"message": "Media not found", "code": 700}, "WARNING"
        )
        self.assertListEqual(videos, [])
        self.assertListEqual(
            logs,
            [
                "WARNING:blinkpy.blinkpy:Unexpected video list response on page 1: "
                "{'message': 'Media not found', 'code': 700}"
            ],
        )

    async def test_changed_format_is_a_warning(self):
        """A reply without a media list logs its keys."""
        _, logs = await self.fetch({"clips": []}, "WARNING")
        self.assertListEqual(
            logs,
            [
                "WARNING:blinkpy.blinkpy:Unexpected video list response on page 1: "
                "keys ['clips']"
            ],
        )

    async def test_no_reply_is_a_warning(self):
        """No reply (a 404 or a connection error) says so."""
        videos, logs = await self.fetch(None, "WARNING")
        self.assertListEqual(videos, [])
        self.assertListEqual(
            logs, ["WARNING:blinkpy.blinkpy:No video list response on page 1."]
        )
