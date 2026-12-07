"""マイナポータルの通知を要約してDiscordへ送る。"""

import base64
import re
from email.utils import parsedate_to_datetime

from discord import Color, Embed

from service.google.gmail.handler_base import BaseHandler


MYNA_PORTAL_ADDRESS = "notice@myna.go.jp"


class MynaPortalHandler(BaseHandler):
    """マイナポータルのログイン・申請通知を解析する。"""

    def __init__(self, sender):
        super().__init__(sender)
        self.address = MYNA_PORTAL_ADDRESS

    @staticmethod
    def _extract_body(payload):
        body_data = payload.get("body", {}).get("data", "")
        if body_data:
            return base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace")
        for part in payload.get("parts", []):
            if part.get("mimeType") == "text/plain":
                text = MynaPortalHandler._extract_body(part)
                if text:
                    return text
        for part in payload.get("parts", []):
            text = MynaPortalHandler._extract_body(part)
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

    def _parse(self, subject, text):
        if subject == "マイナポータルにログインしました":
            login_date = self._match(text, r"ログイン日時：(.+?)\)")
            return {
                "title": "マイナポータルにログイン",
                "description": "マイナポータルへのログインがありました。心当たりがあるか確認してください。",
                "color": Color.orange(),
                "emoji": "🔐",
                "fields": [("ログイン日時", login_date)],
            }
        if subject == "パスポート申請についての新しい連絡が届いています。":
            return {
                "title": "マイナポータルに新しい連絡",
                "description": "パスポート申請について新しい連絡があります。マイナポータルで確認してください。",
                "color": Color.blue(),
                "emoji": "📬",
                "fields": [
                    ("手続き名", self._match(text, r"手続き名\s*\n\s*(.+)")),
                    ("申請状況", self._match(text, r"申請状況\s*\n\s*(.+)")),
                    ("更新日", self._match(text, r"更新日\s*\n\s*(.+)")),
                ],
            }
        return None

    async def handle(self, details):
        subject = details.get("subject", "")
        payload = details.get("payload", {})
        text = self._extract_body(payload).replace("\r\n", "\n").strip()
        notification = self._parse(subject, text)
        if notification is None:
            body = text[:500] + ("\n…(省略)" if len(text) > 500 else "")
            embed = Embed(
                title=subject or "(件名なし)",
                description=body or "(本文なし)",
                color=Color.blue(),
                timestamp=self._received_at(payload),
            )
            embed.set_footer(text="マイナポータル（未対応の通知）")
            await self.sender(content=f"📩 **{subject}**", embed=embed)
            return

        embed = Embed(
            title=notification["title"],
            description=notification["description"],
            color=notification["color"],
            timestamp=self._received_at(payload),
        )
        for name, value in notification["fields"]:
            if value:
                embed.add_field(name=name, value=value, inline=True)
        embed.set_footer(text="マイナポータル")
        await self.sender(content=f"{notification['emoji']} {embed.description}", embed=embed)
