import unittest

from movie_life.render_queue import next_job, ranked_jobs


class RenderQueueTests(unittest.TestCase):
    def setUp(self):
        self.now = 100_000
        self.long = self.job(1, self.now, short=False)
        self.short = self.job(2, self.now - 10, short=True)

    @staticmethod
    def job(task_id, queued_at, *, short, status="queued", duration_sec=45):
        return dict(task_id=task_id, queued_at=queued_at, short=short, status=status,
                    duration_sec=duration_sec)

    def test_59_59_and_exactly_60_00_with_an_older_short(self):
        self.now += 3599
        self.assertEqual(next_job([self.long, self.short], self.now, lock_free=True), self.short)
        self.now += 1
        self.assertEqual(next_job([self.long, self.short], self.now, lock_free=True), self.long)

    def test_promoted_jobs_are_fifo_even_across_quiet_hours(self):
        oldest = self.job(7, self.now - 7 * 3600, short=False)
        self.now += 3600
        self.assertEqual(ranked_jobs([self.short, self.long, oldest], self.now),
                         [oldest, self.long, self.short])

    def test_promotion_cannot_preempt_a_running_job_or_an_external_lock(self):
        self.now += 3600
        running = self.job(3, self.now - 1, short=True, status="running")
        self.assertIsNone(next_job([self.long, running], self.now, lock_free=True))
        self.assertIsNone(next_job([self.long, self.short], self.now, lock_free=False))
        running["status"] = "finished"
        self.assertEqual(next_job([self.long, running], self.now, lock_free=True), self.long)

    def test_new_short_is_ranked_against_current_clock_and_other_short_duration(self):
        newest = self.job(3, self.now + 1, short=True, duration_sec=25)
        self.assertEqual(ranked_jobs([self.long, self.short, newest], self.now + 1),
                         [newest, self.short, self.long])
