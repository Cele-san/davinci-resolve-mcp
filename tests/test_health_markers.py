"""Timeline marker frames must be relative to the timeline start.

Timeline.AddMarker frameIds count from the first frame of the timeline (frame 0),
even when the timeline starts at 01:00:00:00. Timecodes and the playhead are
absolute, so they must be rebased by GetStartFrame() before AddMarker, or the
marker lands ~1 hour past the end of the timeline (stored, echoed by
GetMarkers, invisible in the UI).
"""

import unittest

import src.server as s
from tests._resolve_isolation import setUpModule, tearDownModule  # noqa: F401,E402  (no live Resolve)


class HourStartTimeline:
    """24 fps timeline that starts at 01:00:00:00 (frame 86400)."""

    def __init__(self):
        self.add_calls = []
        self.deleted = []

    def GetSetting(self, name):
        return "24" if name == "timelineFrameRate" else None

    def GetStartFrame(self):
        return 86400

    def GetCurrentTimecode(self):
        return "01:00:00:12"

    def AddMarker(self, *args):
        self.add_calls.append(args)
        return True

    def GetMarkers(self):
        return {}

    def DeleteMarkerAtFrame(self, frame):
        self.deleted.append(frame)
        return True


class TimelineMarkerRelativeFrameTests(unittest.TestCase):
    def setUp(self):
        self._orig_get_tl = s._get_tl
        self.tl = HourStartTimeline()
        s._get_tl = lambda: (None, self.tl, None)

    def tearDown(self):
        s._get_tl = self._orig_get_tl

    def test_timecode_add_is_rebased_to_timeline_start(self):
        out = s.timeline_markers("add", {"timecode": "01:00:10:00", "color": "Red", "name": "TC"})
        self.assertNotIn("error", out)
        self.assertEqual(self.tl.add_calls[-1][0], 240)

    def test_playhead_default_add_is_rebased_to_timeline_start(self):
        out = s.timeline_markers("add", {"color": "Green"})
        self.assertNotIn("error", out)
        self.assertEqual(self.tl.add_calls[-1][0], 12)

    def test_delete_at_timecode_is_rebased_to_timeline_start(self):
        s.timeline_markers("delete_at_frame", {"timecode": "01:00:10:00"})
        self.assertEqual(self.tl.deleted, [240])

    def test_raw_frame_passes_through(self):
        s.timeline_markers("add", {"frame": 240, "color": "Blue"})
        self.assertEqual(self.tl.add_calls[-1][0], 240)


if __name__ == "__main__":
    unittest.main()
