import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

from service.timer.timer import TimerService


class TimerServiceCancelTest(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_removes_job_without_callback_error(self):
        loop = asyncio.get_running_loop()
        errors = []
        loop.set_exception_handler(lambda _loop, context: errors.append(context))

        timer = TimerService(loop)
        job_id = timer.schedule(datetime.now() + timedelta(hours=1), lambda: None)

        self.assertTrue(timer.cancel(job_id))
        self.assertNotIn(job_id, timer.list_jobs())

        # キャンセルされた task の done callback を実行させる
        await asyncio.sleep(0)
        await asyncio.sleep(0)

        self.assertEqual(errors, [])
        self.assertIsNone(timer.get_status(job_id))

    async def test_cancel_unknown_job_returns_false(self):
        timer = TimerService(asyncio.get_running_loop())
        self.assertFalse(timer.cancel("unknown"))

    async def test_finished_job_is_removed(self):
        timer = TimerService(asyncio.get_running_loop())
        job_id = timer.schedule(datetime.now(), lambda: None)

        await asyncio.sleep(0.05)

        self.assertNotIn(job_id, timer.list_jobs())

    async def test_timezone_aware_job_uses_elapsed_time(self):
        timer = TimerService(asyncio.get_running_loop())
        now = datetime(2026, 8, 17, 12, tzinfo=timezone.utc)
        when = datetime(2026, 8, 17, 22, tzinfo=ZoneInfo("Asia/Tokyo"))
        callback = Mock(return_value=None)

        def current_time(tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

        with (
            patch("service.timer.timer.datetime", wraps=datetime) as clock,
            patch("service.timer.timer.asyncio.sleep", new_callable=AsyncMock) as sleep,
        ):
            clock.now.side_effect = current_time
            job_id = timer.schedule(when, callback)
            await timer.jobs[job_id].task

        sleep.assert_awaited_once_with(3600)
        callback.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
