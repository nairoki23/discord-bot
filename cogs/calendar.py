"""Discord commands and notifications backed by Google Calendar."""

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
from unicodedata import normalize
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import dotenv_values

from func.tracking.utils import nearest_datetime
from service.container import get_google_calendar_service, get_timer
from service.google.calendar import CalendarAuthenticationRequired, CalendarEvent
from utils.channels import get_channel_id
from utils.check_user import interaction_user


config = dotenv_values(".env")
TIMEZONE = ZoneInfo(config.get("GOOGLE_CALENDAR_TIMEZONE") or "Asia/Tokyo")
JST = ZoneInfo("Asia/Tokyo")
WEEKDAYS = ("月", "火", "水", "木", "金", "土", "日")
AUTH_REQUIRED = "Google Calendar は認証されていません。先に `/google_auth` を実行してください。"


_DATE_INPUT = re.compile(
    r"^(?:(?:(?P<year>\d{4})[-/])?(?:(?P<month>\d{1,2})[-/])?"
    r"(?P<day>\d{1,2})(?:\s+(?P<hour>\d{1,2}):(?P<minute>\d{2}))?"
    r"|(?P<today_hour>\d{1,2}):(?P<today_minute>\d{2}))$"
)
_NOTIFICATION_DATE = re.compile(
    r"(?P<year>\d{4})[-/年]\s*(?P<month>\d{1,2})[-/月]\s*(?P<day>\d{1,2})(?!\d)日?"
    r"(?:\s*[(（][^）)]+[）)])?(?:\s*(?P<hour>\d{1,2}):(?P<minute>\d{2})(?!\d))?"
)
_DELIVERY_DAY = re.compile(r"(\d{1,2})/(\d{1,2})(?:\s|$)")
_TICKET_CHOICE = re.compile(r"第\d+希望(?:（(?P<result>当選|落選)）)?")
_SHOWTIME = re.compile(r"開演\s*:?\s*(\d{1,2}:\d{2})|(\d{1,2}:\d{2})\s*開演")


def parse_local_datetime(value: str, *, now: datetime | None = None) -> date | datetime:
    """Parse a compact calendar input, returning ``date`` for all-day events."""
    match = _DATE_INPUT.fullmatch(value.strip().replace("T", " "))
    if not match:
        raise ValueError(
            "日時は `YYYY-MM-DD HH:MM`、`MM-DD HH:MM`、`DD HH:MM`、または `HH:MM`（今日）形式で入力してください"
        )

    current = now or datetime.now(TIMEZONE)
    if current.tzinfo is None:
        current = current.replace(tzinfo=TIMEZONE)
    else:
        current = current.astimezone(TIMEZONE)
    groups = match.groupdict()
    hour = groups["hour"] or groups["today_hour"]
    minute = groups["minute"] or groups["today_minute"]
    year_text, month_text = groups["year"], groups["month"]
    if year_text and not month_text:
        raise ValueError("年を指定する場合は月日も指定してください")
    if groups["day"] is None:
        parsed_date = current.date()
    else:
        year = int(year_text) if year_text else current.year
        month = int(month_text) if month_text else current.month
        try:
            parsed_date = date(year, month, int(groups["day"]))
        except ValueError:
            raise ValueError("日付または時刻が正しくありません") from None
    try:
        # MM-DD uses this year, unless that date has already passed.  A bare DD
        # deliberately stays in the current month, as documented by the command.
        if groups["day"] is not None and not year_text and month_text and parsed_date < current.date():
            parsed_date = parsed_date.replace(year=year + 1)
        if hour is None:
            return parsed_date
        return datetime(
            parsed_date.year,
            parsed_date.month,
            parsed_date.day,
            int(hour),
            int(minute),
            tzinfo=TIMEZONE,
        )
    except ValueError:
        raise ValueError("日付または時刻が正しくありません") from None


def format_events(events: list[CalendarEvent], *, include_date: bool = False) -> str:
    """Render events into Discord-friendly, chronologically ordered list items."""
    lines: list[str] = []
    for event in events:
        if event.is_all_day:
            event_date = event.start
            assert isinstance(event_date, date)
            prefix = "終日"
        else:
            start = event.start
            assert isinstance(start, datetime)
            event_date = start.date()
            prefix = start.strftime("%H:%M")
        date_prefix = ""
        if include_date:
            date_prefix = f"{event_date:%m/%d}({WEEKDAYS[event_date.weekday()]}) "
        calendar_suffix = f" [{event.calendar_name}]" if event.calendar_name else ""
        lines.append(f"- {date_prefix}{prefix} {event.summary}{calendar_suffix}")
    return "\n".join(lines)


def _notification_datetime(value: str, *, performance: bool = False) -> str:
    match = _NOTIFICATION_DATE.match(value)
    if not match:
        return ""
    parts = match.groupdict()
    try:
        day = date(int(parts["year"]), int(parts["month"]), int(parts["day"]))
        hour, minute = parts["hour"], parts["minute"]
        if performance:
            schedule = value[match.end("day"):]
            showtime = _SHOWTIME.search(schedule)
            if showtime:
                hour, minute = (showtime[1] or showtime[2]).split(":")
            elif "開場" in schedule:
                return day.isoformat()
        if hour is None:
            return day.isoformat()
        local = datetime(
            day.year, day.month, day.day, int(hour), int(minute), tzinfo=JST,
        )
        return local.astimezone(TIMEZONE).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return ""


@dataclass(frozen=True)
class TicketEventDraft:
    summary: str
    start: str
    detail: str
    location: str = ""
    choice: str = ""


def _ticket_event_drafts(embed: discord.Embed) -> list[TicketEventDraft]:
    provider = embed.footer.text
    if provider not in ("楽天チケット", "イープラス"):
        return []

    fields = {field.name: field.value for field in embed.fields}
    description = embed.description or ""
    if embed.title == "チケット抽選申込完了":
        label = "結果発表" if provider == "楽天チケット" else "結果確認期間"
        schedule = fields.get(label, "")
        event = description.removesuffix("に申し込みました")
        summary = f"{event}の抽選結果確認" if event else "チケット抽選結果確認"
        detail = f"{label}: {schedule}" if schedule else ""
        return [TicketEventDraft(summary, _notification_datetime(normalize("NFKC", schedule)), detail)]

    if embed.title != "抽選結果: 当選":
        return []

    event = description.removesuffix("に当選しました！") or "チケット公演"
    candidates = []
    confirmed = []
    for field in embed.fields:
        choice = _TICKET_CHOICE.fullmatch(field.name)
        if choice is None or choice["result"] == "落選":
            continue
        schedule = field.value.partition("\n")[0]
        location = fields.get("会場", "")
        if provider == "楽天チケット":
            schedule, _, venue = schedule.partition(" / ")
            location = venue or location
        start = _notification_datetime(normalize("NFKC", schedule), performance=True)
        draft = TicketEventDraft(event, start, f"公演日時: {schedule}", location, field.name)
        if choice["result"] == "当選":
            confirmed.append(draft)
        else:
            candidates.append(draft)
    return confirmed or candidates


class NotificationEventModal(discord.ui.Modal, title="カレンダーに追加"):
    summary = discord.ui.TextInput(label="予定のタイトル", max_length=256)
    start = discord.ui.TextInput(label="開始（日付だけなら終日）", placeholder="YYYY-MM-DD HH:MM", max_length=32)
    end = discord.ui.TextInput(label="終了（任意）", placeholder="YYYY-MM-DD HH:MM", required=False, max_length=32)
    location = discord.ui.TextInput(label="場所（任意）", required=False, max_length=256)
    description = discord.ui.TextInput(label="詳細（任意）", style=discord.TextStyle.paragraph, required=False, max_length=2000)

    def __init__(self, cog: "CalendarCog", message: discord.Message, *, ticket: TicketEventDraft | None = None):
        super().__init__()
        self.cog = cog
        source = f"元の通知: {message.jump_url}"
        if ticket:
            self.summary.default = ticket.summary[:256]
            self.start.default = ticket.start
            self.location.default = ticket.location[:256]
            self.description.default = "\n".join(filter(None, (ticket.detail, source)))[:2000]
            return

        embed = next(iter(message.embeds), None)
        fields = {field.name: field.value for field in embed.fields} if embed else {}
        summary = (embed.title if embed else None) or message.clean_content
        description = source

        for label in ("利用開始", "開始", "試験日", "結果発表", "終了"):
            start = _notification_datetime(fields.get(label, ""))
            if start:
                self.start.default = start
                break
        end = fields.get("返却予定") or (fields.get("終了", "") if fields.get("開始") else "")
        self.end.default = _notification_datetime(end)
        location = fields.get("住所") or fields.get("会場") or fields.get("受験地") or fields.get("ステーション", "")
        station_link = re.fullmatch(r"\[([^\]]+)]\([^\n]+\)", location)
        self.location.default = (station_link.group(1) if station_link else location)[:256]

        delivery = fields.get("お届け予定", "")
        delivery_day = _DELIVERY_DAY.match(delivery)
        content = re.sub(r"^<@!?\d+>\s*", "", message.content)
        tracking_name = re.match(r"(.+)の(?:配達状況が更新されました。|追跡を開始しました。)", content)
        if tracking_name:
            summary = f"{tracking_name.group(1)}の受け取り"
        if delivery_day:
            month, day = map(int, delivery_day.groups())
            posted_at = message.created_at.astimezone(JST).replace(tzinfo=None)
            try:
                self.start.default = nearest_datetime(month, day, now=posted_at).date().isoformat()
            except ValueError:
                pass
            description = f"お届け予定: {delivery}\n{description}"

        self.summary.default = next(iter(summary.strip().splitlines()), "")[:256]
        self.description.default = description[:2000]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not await interaction_user(interaction):
            return
        await self.cog._submit_event(
            interaction, self.summary.value, self.start.value, self.end.value,
            self.description.value, self.location.value, ephemeral=True,
        )


class TicketPerformanceView(discord.ui.View):
    def __init__(self, cog: "CalendarCog", message: discord.Message, drafts: list[TicketEventDraft]):
        super().__init__()
        self.cog = cog
        self.message = message
        self.drafts = drafts
        self.performance.options = [
            discord.SelectOption(
                label=f"{draft.choice} {draft.start}".strip()[:100],
                value=str(index),
                description=draft.location[:100] or None,
            )
            for index, draft in enumerate(drafts)
        ]

    @discord.ui.select(placeholder="登録する公演を選択")
    async def performance(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        if not await interaction_user(interaction):
            return
        draft = self.drafts[int(select.values[0])]
        await interaction.response.send_modal(NotificationEventModal(self.cog, self.message, ticket=draft))


class CalendarCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.service = get_google_calendar_service()
        self.timer = get_timer()
        self.notification_event_menu = app_commands.ContextMenu(
            name="カレンダーに追加", callback=self._open_notification_event,
        )

    async def _open_notification_event(self, interaction: discord.Interaction, message: discord.Message) -> None:
        if not await interaction_user(interaction):
            return
        if self.bot.user is None or message.author.id != self.bot.user.id:
            await interaction.response.send_message("Botの通知メッセージを選んでください。", ephemeral=True)
            return
        embed = next(iter(message.embeds), None)
        drafts = _ticket_event_drafts(embed) if embed else []
        if len(drafts) > 1:
            await interaction.response.send_message(
                "元の通知で当選した公演を確認し、登録する公演を選んでください。",
                view=TicketPerformanceView(self, message, drafts),
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(
            NotificationEventModal(self, message, ticket=next(iter(drafts), None)),
        )

    async def _list_events(self, start: datetime, end: datetime) -> list[CalendarEvent]:
        return await asyncio.to_thread(self.service.list_events, start, end)

    async def _send_events(self, interaction, title, start, end, *, include_date: bool) -> None:
        if not self.service.is_available():
            await interaction.response.send_message(
                AUTH_REQUIRED,
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        try:
            events = await self._list_events(start, end)
        except Exception as exc:
            print(f"Google Calendar event list failed: {exc}")
            await interaction.followup.send("Google Calendar の予定を取得できませんでした。")
            return
        message = f"## {title}\n"
        message += format_events(events, include_date=include_date) if events else "予定は登録されていません"
        await interaction.followup.send(message)

    @app_commands.command(name="today", description="今日の予定")
    async def today(self, interaction: discord.Interaction):
        if not await interaction_user(interaction):
            return
        start, end = self.service.today_range()
        await self._send_events(interaction, "今日の予定", start, end, include_date=False)

    @app_commands.command(name="calendar_week", description="今週の予定")
    async def calendar_week(self, interaction: discord.Interaction):
        if not await interaction_user(interaction):
            return
        start, end = self.service.week_range()
        await self._send_events(interaction, "今週の予定", start, end, include_date=True)

    @app_commands.command(name="calendar_add", description="Google Calendar に予定を追加します")
    @app_commands.describe(summary="予定のタイトル", start="開始（YYYY-MM-DD／MM-DD／DD [HH:MM]、HH:MM は今日。時刻なしで終日）", end="終了（省略時: 時刻ありは1時間後、終日は翌日）", description="詳細（任意）", location="場所（任意）")
    async def calendar_add(self, interaction: discord.Interaction, summary: str, start: str, end: str | None = None, description: str = "", location: str = ""):
        if not await interaction_user(interaction):
            return
        if not self.service.is_available():
            await interaction.response.send_message(AUTH_REQUIRED, ephemeral=True)
            return
        await self._submit_event(interaction, summary, start, end, description, location)

    async def _submit_event(
        self, interaction: discord.Interaction, summary: str, start: str, end: str | None,
        description: str, location: str, *, ephemeral: bool = False,
    ) -> None:
        if not summary.strip():
            await interaction.response.send_message("予定のタイトルを入力してください。", ephemeral=True)
            return
        try:
            now = datetime.now(TIMEZONE)
            start_at = parse_local_datetime(start, now=now)
            end_at = parse_local_datetime(end, now=now) if end and end.strip() else None
        except ValueError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=ephemeral)
        try:
            event = await asyncio.to_thread(self.service.create_event, summary, start_at, end_at, description, location)
        except CalendarAuthenticationRequired:
            await interaction.followup.send(AUTH_REQUIRED, ephemeral=True)
            return
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        except Exception as exc:
            print(f"Google Calendar event creation failed: {exc}")
            await interaction.followup.send("予定を追加できませんでした。", ephemeral=ephemeral)
            return
        link = f"\n{event.html_link}" if event.html_link else ""
        await interaction.followup.send(
            f"予定を追加しました: {event.summary}{link}",
            ephemeral=ephemeral,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def cog_load(self):
        self.bot.tree.add_command(self.notification_event_menu)
        channel_id = get_channel_id("notification_channel_id")
        if not channel_id:
            return

        async def notify_tomorrow() -> datetime:
            try:
                start, end = self.service.tomorrow_range()
                events = await self._list_events(start, end)
                channel = await self.bot.fetch_channel(channel_id)
                message = "## 明日の予定\n"
                message += format_events(events) if events else "予定は登録されていません"
                await channel.send(message)
            except Exception as exc:
                print(f"Google Calendar tomorrow notification failed: {exc}")
            return self._next_notification_time()

        self.timer.schedule(self._next_notification_time(), cb=notify_tomorrow)

    async def cog_unload(self):
        menu = self.notification_event_menu
        self.bot.tree.remove_command(menu.name, type=menu.type)

    @staticmethod
    def _next_notification_time() -> datetime:
        now = datetime.now(TIMEZONE)
        next_run = now.replace(hour=22, minute=0, second=0, microsecond=0)
        if next_run <= now:
            next_run += timedelta(days=1)
        return next_run


async def setup(bot: commands.Bot):
    await bot.add_cog(CalendarCog(bot))
