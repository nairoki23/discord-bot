import unittest
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

import discord

from cogs.calendar import CalendarCog, format_events, parse_local_datetime
from service import container
from service.google.calendar import CalendarEvent, GoogleCalendarService


JST = ZoneInfo("Asia/Tokyo")


class FakeRequest:
    def __init__(self, response):
        self.response = response

    def execute(self):
        return self.response


class FakeEventsResource:
    def __init__(self):
        self.list_kwargs = []
        self.insert_kwargs = None

    def list(self, **kwargs):
        self.list_kwargs.append(kwargs)
        calendar_id = kwargs["calendarId"]
        return FakeRequest({
            "items": [
                {
                    "summary": f"朝会 ({calendar_id})",
                    "start": {"dateTime": "2026-08-17T09:00:00+09:00"},
                    "end": {"dateTime": "2026-08-17T09:30:00+09:00"},
                },
                {
                    "summary": "休暇",
                    "start": {"date": "2026-08-18"},
                    "end": {"date": "2026-08-19"},
                },
            ]
        })

    def list_next(self, request, response):
        return None

    def insert(self, **kwargs):
        self.insert_kwargs = kwargs
        return FakeRequest({
            **kwargs["body"],
            "htmlLink": "https://calendar.google.com/event/1",
        })


class FakeApi:
    def __init__(self):
        self.events_resource = FakeEventsResource()

    def events(self):
        return self.events_resource

    def calendarList(self):
        return FakeCalendarListResource()


class FakeCalendarListResource:
    def list(self, **kwargs):
        return FakeRequest({
            "items": [
                {"id": "primary", "summary": "個人"},
                {"id": "work@example.com", "summary": "仕事"},
            ]
        })

    def list_next(self, request, response):
        return None


class GoogleCalendarServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = GoogleCalendarService(lambda: object())

    def test_week_range_is_monday_through_next_monday(self):
        start, end = self.service.week_range(datetime(2026, 8, 19, 12, tzinfo=JST))
        self.assertEqual(start, datetime(2026, 8, 17, tzinfo=JST))
        self.assertEqual(end, datetime(2026, 8, 24, tzinfo=JST))

    def test_list_events_parses_timed_and_all_day_events(self):
        api = FakeApi()
        with patch("service.google.calendar.build", return_value=api):
            events = self.service.list_events(
                datetime(2026, 8, 17, tzinfo=JST),
                datetime(2026, 8, 24, tzinfo=JST),
            )
        self.assertEqual(events[0].summary, "朝会 (primary)")
        self.assertEqual(events[0].start.hour, 9)
        all_day_event = next(event for event in events if event.is_all_day)
        self.assertEqual(all_day_event.start, date(2026, 8, 18))
        self.assertEqual(events[0].calendar_name, "個人")
        self.assertEqual(
            [kwargs["calendarId"] for kwargs in api.events_resource.list_kwargs],
            ["primary", "work@example.com"],
        )

    def test_create_event_defaults_to_one_hour(self):
        api = FakeApi()
        with patch("service.google.calendar.build", return_value=api):
            event = self.service.create_event(
                "打ち合わせ",
                datetime(2026, 8, 17, 10, tzinfo=JST),
                location="会議室",
            )
        body = api.events_resource.insert_kwargs["body"]
        self.assertEqual(body["end"]["dateTime"], "2026-08-17T11:00:00+09:00")
        self.assertEqual(event.location, "会議室")
        self.assertTrue(event.html_link)

    def test_create_event_creates_all_day_event_for_dates(self):
        api = FakeApi()
        with patch("service.google.calendar.build", return_value=api):
            self.service.create_event("休暇", date(2026, 8, 17))
        body = api.events_resource.insert_kwargs["body"]
        self.assertEqual(body["start"], {"date": "2026-08-17"})
        self.assertEqual(body["end"], {"date": "2026-08-18"})

    def test_create_event_rejects_invalid_end(self):
        with self.assertRaisesRegex(ValueError, "終了日時"):
            self.service.create_event(
                "不正",
                datetime(2026, 8, 17, 10, tzinfo=JST),
                datetime(2026, 8, 17, 9, tzinfo=JST),
            )

    def test_container_returns_a_shared_calendar_service(self):
        previous_service = container._google_calendar_service
        previous_auth = container._google_auth
        try:
            container._google_calendar_service = None
            container._google_auth = None

            service = container.get_google_calendar_service()

            self.assertIs(service, container.get_google_calendar_service())
            self.assertTrue(callable(service.get_creds))
        finally:
            container._google_calendar_service = previous_service
            container._google_auth = previous_auth


class CalendarCogHelperTests(unittest.TestCase):
    def test_parse_local_datetime_uses_configured_timezone(self):
        parsed = parse_local_datetime("2026-08-17 22:00")
        self.assertEqual(parsed.isoformat(), "2026-08-17T22:00:00+09:00")

    def test_parse_local_datetime_without_time_is_all_day(self):
        parsed = parse_local_datetime("2026-08-17")
        self.assertEqual(parsed, date(2026, 8, 17))

    def test_parse_local_datetime_uses_current_year_for_month_and_day(self):
        parsed = parse_local_datetime("09-13", now=datetime(2026, 9, 12, tzinfo=JST))
        self.assertEqual(parsed, date(2026, 9, 13))

    def test_parse_local_datetime_moves_past_month_and_day_to_next_year(self):
        parsed = parse_local_datetime("09-11", now=datetime(2026, 9, 12, tzinfo=JST))
        self.assertEqual(parsed, date(2027, 9, 11))

    def test_parse_local_datetime_uses_current_month_for_day_only(self):
        parsed = parse_local_datetime("15 09:00", now=datetime(2026, 9, 12, tzinfo=JST))
        self.assertEqual(parsed, datetime(2026, 9, 15, 9, tzinfo=JST))

    def test_parse_local_datetime_uses_today_when_day_is_omitted(self):
        parsed = parse_local_datetime("09:00", now=datetime(2026, 9, 12, 8, tzinfo=JST))
        self.assertEqual(parsed, datetime(2026, 9, 12, 9, tzinfo=JST))

    def test_format_events_supports_all_day_event(self):
        event = CalendarEvent("休暇", date(2026, 8, 17), date(2026, 8, 18))
        self.assertEqual(format_events([event], include_date=True), "- 08/17(月) 終日 休暇")


class CalendarNotificationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.channel = SimpleNamespace(send=AsyncMock())
        self.bot = SimpleNamespace(fetch_channel=AsyncMock(return_value=self.channel), tree=Mock())
        self.service = GoogleCalendarService(lambda: None)
        timer = Mock()
        with (
            patch("cogs.calendar.get_channel_id", return_value=123),
            patch("cogs.calendar.get_google_calendar_service", return_value=self.service),
            patch("cogs.calendar.get_timer", return_value=timer),
        ):
            cog = CalendarCog(self.bot)
            await cog.cog_load()
        self.notify = timer.schedule.call_args.kwargs["cb"]

        worker = SimpleNamespace(to_thread=AsyncMock(side_effect=lambda call, *args: call(*args)))
        worker_patch = patch("cogs.calendar.asyncio", worker)
        worker_patch.start()
        self.addCleanup(worker_patch.stop)

    async def test_missing_credentials_skips_notification_and_reschedules(self):
        with (
            patch("cogs.calendar.TIMEZONE", JST),
            patch("cogs.calendar.datetime", wraps=datetime) as clock,
            patch("cogs.calendar.print", create=True) as log,
        ):
            clock.now.return_value = datetime(2026, 8, 17, 22, tzinfo=JST)
            next_run = await self.notify()

        self.bot.fetch_channel.assert_not_awaited()
        self.channel.send.assert_not_awaited()
        log.assert_called_once()
        self.assertEqual(next_run, datetime(2026, 8, 18, 22, tzinfo=JST))

    async def test_empty_calendar_still_sends_notification(self):
        self.service.get_creds = lambda: object()
        with patch.object(self.service, "list_events", return_value=[]):
            await self.notify()

        self.channel.send.assert_awaited_once_with("## 明日の予定\n予定は登録されていません")

    def test_next_notification_is_at_22_in_configured_timezone(self):
        with (
            patch("cogs.calendar.TIMEZONE", JST),
            patch("cogs.calendar.datetime", wraps=datetime) as clock,
        ):
            clock.now.return_value = datetime(2026, 8, 17, 21, 59, tzinfo=JST)
            next_run = CalendarCog._next_notification_time()

        self.assertEqual(next_run, datetime(2026, 8, 17, 13, tzinfo=timezone.utc))


class NotificationEventMenuTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = SimpleNamespace(user=SimpleNamespace(id=7), tree=Mock())
        self.service = GoogleCalendarService(lambda: object())
        with (
            patch("cogs.calendar.get_google_calendar_service", return_value=self.service),
            patch("cogs.calendar.get_timer"),
        ):
            self.cog = CalendarCog(self.bot)
        self.interaction = SimpleNamespace(
            response=SimpleNamespace(send_message=AsyncMock(), send_modal=AsyncMock(), defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
            user=SimpleNamespace(id=42),
        )
        self.message = SimpleNamespace(
            author=self.bot.user, embeds=[], content="", clean_content="",
            jump_url="https://discord.com/channels/1/2/3",
            created_at=datetime(2026, 12, 31, 10, tzinfo=JST),
        )

    async def test_context_menu_registers_without_notification_channel(self):
        with patch("cogs.calendar.get_channel_id", return_value=None):
            await self.cog.cog_load()
        menu = self.cog.notification_event_menu
        self.assertEqual(menu.type, discord.AppCommandType.message)
        self.bot.tree.add_command.assert_called_once_with(menu)
        await self.cog.cog_unload()
        self.bot.tree.remove_command.assert_called_once_with(menu.name, type=menu.type)

    async def test_reservation_notification_can_be_added_to_calendar(self):
        embed = discord.Embed(title="カーシェア予約完了")
        embed.add_field(name="利用開始", value="2026/12/12(土) 16:20（<t:1797058800:R>）")
        embed.add_field(name="返却予定", value="2026/12/12(土) 20:00")
        embed.add_field(name="ステーション", value="[駅前](https://example.com/station)")
        self.message.embeds.append(embed)
        event = CalendarEvent("カーシェア予約完了", date(2026, 12, 12), date(2026, 12, 13))

        def run_inline(call, *args):
            return call(*args)

        with (
            patch("cogs.calendar.TIMEZONE", JST),
            patch("utils.check_user.users", [42]),
            patch("cogs.calendar.asyncio", SimpleNamespace(to_thread=AsyncMock(side_effect=run_inline))),
            patch.object(self.service, "create_event", return_value=event) as create_event,
        ):
            await self.cog.notification_event_menu.callback(self.interaction, self.message)
            modal = self.interaction.response.send_modal.call_args.args[0]
            for field in modal.children:
                field._refresh_state(self.interaction, {"value": field.default or ""})
            await modal.on_submit(self.interaction)

        self.interaction.response.defer.assert_awaited_once_with(ephemeral=True)
        create_event.assert_called_once_with(
            "カーシェア予約完了",
            datetime(2026, 12, 12, 16, 20, tzinfo=JST),
            datetime(2026, 12, 12, 20, tzinfo=JST),
            f"元の通知: {self.message.jump_url}",
            "駅前",
        )
        self.assertTrue(self.interaction.followup.send.call_args.kwargs["ephemeral"])

    async def test_tracking_deadline_becomes_an_all_day_draft(self):
        embed = discord.Embed(title="配達中")
        embed.add_field(name="お届け予定", value="1/2 16:00まで")
        self.message.embeds.append(embed)
        self.message.content = "<@42> 本の配達状況が更新されました。"
        with patch("utils.check_user.users", [42]):
            await self.cog.notification_event_menu.callback(self.interaction, self.message)

        modal = self.interaction.response.send_modal.call_args.args[0]
        self.assertEqual(modal.summary.default, "本の受け取り")
        self.assertEqual(modal.start.default, "2027-01-02")
        self.assertEqual(modal.end.default, "")
        self.assertIn("1/2 16:00まで", modal.description.default)

    async def test_ticket_application_prefills_the_result_check_date(self):
        examples = (
            ("楽天チケット", "結果発表", "2026年10月16日(金) 昼以降", "2026-10-16"),
            ("イープラス", "結果確認期間", "2026/08/29(土) 13:00 〜 2026/08/30(日) 18:00", "2026-08-29 13:00"),
        )
        for provider, field, schedule, expected in examples:
            with self.subTest(provider=provider):
                embed = discord.Embed(title="チケット抽選申込完了", description="テスト公演に申し込みました")
                embed.set_footer(text=provider)
                embed.add_field(name=field, value=schedule)
                embed.add_field(name="第1希望", value="2027/02/28(日) 16:00開場 17:00開演")
                self.message.embeds = [embed]
                with patch("utils.check_user.users", [42]), patch("cogs.calendar.TIMEZONE", JST):
                    await self.cog.notification_event_menu.callback(self.interaction, self.message)

                modal = self.interaction.response.send_modal.call_args.args[0]
                self.assertEqual(modal.summary.default, "テスト公演の抽選結果確認")
                self.assertEqual(modal.start.default, expected)
                self.assertFalse(modal.end.default)
                self.assertIn(schedule, modal.description.default)

    async def test_eplus_win_prefills_curtain_time_of_the_winning_choice(self):
        embed = discord.Embed(title="抽選結果: 当選", description="テスト公演に当選しました！")
        embed.set_footer(text="イープラス")
        embed.add_field(name="会場", value="テストアリーナ")
        embed.add_field(name="第1希望（落選）", value="2027/02/27(土) 15:00開場 16:00開演")
        embed.add_field(name="第2希望（当選）", value="2027/02/28(日) 16:00開場 17:00開演\nS指定")
        self.message.embeds.append(embed)
        with patch("utils.check_user.users", [42]), patch("cogs.calendar.TIMEZONE", JST):
            await self.cog.notification_event_menu.callback(self.interaction, self.message)

        modal = self.interaction.response.send_modal.call_args.args[0]
        self.assertEqual(modal.summary.default, "テスト公演")
        self.assertEqual(modal.start.default, "2027-02-28 17:00")
        self.assertEqual(modal.location.default, "テストアリーナ")
        self.assertIn("16:00開場", modal.description.default)
        self.assertIn(self.message.jump_url, modal.description.default)

    async def test_rakuten_win_with_two_choices_opens_the_selected_performance(self):
        embed = discord.Embed(title="抽選結果: 当選", description="テスト公演に当選しました！")
        embed.set_footer(text="楽天チケット")
        embed.add_field(name="第1希望", value="2026年12月11日(金) 19:00 / テストホール\nS席")
        embed.add_field(name="第2希望", value="2026年12月12日(土) 18:00 / 別ホール\nアリーナ席")
        self.message.embeds.append(embed)
        with patch("utils.check_user.users", [42]), patch("cogs.calendar.TIMEZONE", JST):
            await self.cog.notification_event_menu.callback(self.interaction, self.message)
            self.interaction.response.send_modal.assert_not_awaited()
            view = self.interaction.response.send_message.call_args.kwargs["view"]
            self.assertTrue(self.interaction.response.send_message.call_args.kwargs["ephemeral"])
            self.assertEqual(len(view.performance.options), 2)
            view.performance._refresh_state(self.interaction, {"values": ["1"]})
            await view.performance.callback(self.interaction)

        modal = self.interaction.response.send_modal.call_args.args[0]
        self.assertEqual(modal.start.default, "2026-12-12 18:00")
        self.assertEqual(modal.location.default, "別ホール")

    async def test_losing_ticket_has_no_performance_date_prefilled(self):
        embed = discord.Embed(title="抽選結果: 落選", description="テスト公演は落選でした")
        embed.set_footer(text="楽天チケット")
        embed.add_field(name="第1希望", value="2026年12月11日(金) 19:00 / テストホール")
        self.message.embeds.append(embed)
        with patch("utils.check_user.users", [42]):
            await self.cog.notification_event_menu.callback(self.interaction, self.message)

        modal = self.interaction.response.send_modal.call_args.args[0]
        self.assertFalse(modal.start.default)

    async def test_notification_without_a_date_opens_a_blank_start_field(self):
        self.message.embeds.append(discord.Embed(title="お知らせ"))
        with patch("utils.check_user.users", [42]):
            await self.cog.notification_event_menu.callback(self.interaction, self.message)

        modal = self.interaction.response.send_modal.call_args.args[0]
        self.assertEqual(modal.summary.default, "お知らせ")
        self.assertFalse(modal.start.default)

    async def test_unauthorized_user_cannot_open_or_submit_modal(self):
        self.message.embeds.append(discord.Embed(title="お知らせ"))
        with patch("utils.check_user.users", []):
            await self.cog.notification_event_menu.callback(self.interaction, self.message)
        self.interaction.response.send_modal.assert_not_awaited()

        with patch("utils.check_user.users", [42]):
            await self.cog.notification_event_menu.callback(self.interaction, self.message)
        modal = self.interaction.response.send_modal.call_args.args[0]
        with patch("utils.check_user.users", []):
            await modal.on_submit(self.interaction)
        self.interaction.response.defer.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
