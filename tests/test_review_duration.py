import unittest

from movie_life.render import _within_video_frame


class VideoDurationTest(unittest.TestCase):
    def test_rounded_plan(self):
        self.assertTrue(_within_video_frame("21.566667", 21.58, "30/1"))
        self.assertTrue(_within_video_frame("22.133333", 22.14, "30/1"))

    def test_exact_limit_both_directions(self):
        for duration in ("9.96", "10.04"):
            self.assertTrue(_within_video_frame(duration, 10, "25/1"))
        for duration in ("9.959999", "10.040001"):
            self.assertFalse(_within_video_frame(duration, 10, "25/1"))

    def test_rate_and_invalid_data(self):
        self.assertFalse(_within_video_frame("10.033334", 10, "30/1"))
        self.assertTrue(_within_video_frame("10.033334", 10, "30000/1001"))
        for rate in (None, "0/0", 0, -1):
            self.assertFalse(_within_video_frame("10", 10, rate))
        for duration in (None, "N/A", "nan"):
            self.assertFalse(_within_video_frame(duration, 10, 30))
