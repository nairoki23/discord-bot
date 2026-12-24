"""三井のカーシェアーズの通知を車ch向けに整形して送る。"""

import base64
import re
from datetime import datetime
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

from discord import Color, Embed

from service.google.gmail.handler_base import BaseHandler


CARSHARES_ADDRESS = "customer_service@carshares.jp"
JST = ZoneInfo("Asia/Tokyo")

SUBJECT_KINDS = {
    "クルマのご予約を受付けました": ("予約", "カーシェア予約完了", Color.green(), "🚗"),
    "クルマのご予約の変更を受付けました": ("変更", "カーシェア予約変更", Color.blurple(), "🔁"),
    "クルマのご予約のキャンセルを受付けました": ("取消", "カーシェア予約取消", Color.red(), "❌"),
}


class CarsharesHandler(BaseHandler):
    """三井のカーシェアーズの予約通知を解析する。"""

    def __init__(self, sender):
        super().__init__(sender)
        self.address = CARSHARES_ADDRESS

    @staticmethod
    def _extract_body(payload):
        body_data = payload.get("body", {}).get("data", "")
        if body_data:
            return base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace")
        for part in payload.get("parts", []):
            if part.get("mimeType") == "text/plain":
                text = CarsharesHandler._extract_body(part)
                if text:
                    return text
        for part in payload.get("parts", []):
            text = CarsharesHandler._extract_body(part)
            if text:
                return text
        return ""

    @staticmethod
    def _match(text, pattern, default=""):
        match = re.search(pattern, text)
        return match.group(1).strip() if match else default

    @staticmethod
    def _received_at(payload):
        for header in payload.get("headers", []):
            if header.get("name", "").lower() == "date":
                try:
                    return parsedate_to_datetime(header["value"])
                except (TypeError, ValueError):
                    return None
        return None

    @staticmethod
    def _with_relative(value):
        match = re.search(r"(\d{4}/\d{2}/\d{2})\([^)]*\)\s+(\d{2}:\d{2})", value)
        if not match:
            return value
        moment = datetime.strptime(
            f"{match.group(1)} {match.group(2)}", "%Y/%m/%d %H:%M"
        ).replace(tzinfo=JST)
        return f"{value}（<t:{int(moment.timestamp())}:R>）"

    def _parse(self, subject, text):
        subject_body = subject.removeprefix("【三井のカーシェアーズ】").strip()
        kind_info = SUBJECT_KINDS.get(subject_body)
        if kind_info is None:
            return None

        reservation_time = self._match(text, r"予約時間:\s*(.+)")
        time_match = re.match(
            r"(.+?)\s+〜\s+(.+?)\s+\(([^)]+)\)", reservation_time
        )
        return {
            "kind": kind_info[0],
            "title": kind_info[1],
            "color": kind_info[2],
            "emoji": kind_info[3],
            "number": self._match(text, r"予約ID:\s*(.+)"),
            "station": self._match(text, r"ステーション:\s*(.+)"),
            "address": self._match(text, r"住所:\s*(.+)"),
            "car": self._match(text, r"車名:\s*(.+)"),
            "vehicle_number": self._match(text, r"車両No:\s*(.+)"),
            "start": time_match.group(1) if time_match else reservation_time,
            "end": time_match.group(2) if time_match else "",
            "duration": time_match.group(3) if time_match else "",
            "price": self._match(text, r"概算料金:\s*(.+)"),
        }

    async def handle(self, details):
        subject = details.get("subject", "")
        text = self._extract_body(details.get("payload", {})).replace("\r\n", "\n")
        notification = self._parse(subject, text)
        received_at = self._received_at(details.get("payload", {}))
        if notification is None:
            text = text.strip() or "(本文なし)"
            if len(text) > 500:
                text = text[:500] + "\n…(省略)"
            embed = Embed(title=subject or "(件名なし)", description=text, color=Color.blue(), timestamp=received_at)
            embed.set_footer(text="三井のカーシェアーズ（未対応の通知）")
            await self.sender(content=f"📩 **{subject}**", embed=embed)
            return

        action = {"予約": "予約しました", "変更": "予約を変更しました", "取消": "予約を取り消しました"}[notification["kind"]]
        embed = Embed(
            title=notification["title"],
            description=f"{notification['station'] or '(ステーション不明)'}で{action}",
            color=notification["color"],
            timestamp=received_at,
        )
        fields = [
            ("利用開始", self._with_relative(notification["start"])),
            ("返却予定", notification["end"]),
            ("利用時間", notification["duration"]),
            ("ステーション", notification["station"]),
            ("住所", notification["address"]),
            ("車両", f"{notification['car']}（{notification['vehicle_number']}）"),
            ("概算料金", notification["price"]),
            ("予約ID", notification["number"]),
        ]
        for name, value in fields:
            if value:
                embed.add_field(name=name, value=value, inline=True)
        embed.set_footer(text="三井のカーシェアーズ")
        await self.sender(content=f"{notification['emoji']} {embed.description}", embed=embed)
