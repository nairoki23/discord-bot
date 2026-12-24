"""IIBC / TOEIC の通知を整形してDiscordへ送る。"""

import base64
from email.utils import parsedate_to_datetime

from discord import Color, Embed

from service.google.gmail.handler_base import BaseHandler


IIBC_ADDRESS = "net-apply@iibc-global.org"
IGNORED_SUBJECTS = {"【TOEIC申込サイト】会員登録完了のご案内", "【TOEIC Program】確認コード通知"}


class IibcHandler(BaseHandler):
    """TOEIC公開テストに関するIIBC通知を解析する。"""

    def __init__(self, sender):
        super().__init__(sender)
        self.address = IIBC_ADDRESS

    @staticmethod
    def _extract_body(payload):
        body_data = payload.get("body", {}).get("data", "")
        if body_data:
            return base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace")
        for part in payload.get("parts", []):
            if part.get("mimeType") == "text/plain":
                text = IibcHandler._extract_body(part)
                if text:
                    return text
        for part in payload.get("parts", []):
            text = IibcHandler._extract_body(part)
            if text:
                return text
        return ""

    @staticmethod
    def _match(text, pattern, default=""):
        import re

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
        if subject.startswith("【試験日のお知らせ】"):
            return {
                "title": "TOEIC試験日のお知らせ",
                "description": "試験日が近づいています",
                "color": Color.orange(),
                "emoji": "📝",
                "fields": [
                    ("試験回数", self._match(text, r"● 試験回数\s*\n\s*(.+)")),
                    ("試験日", self._match(text, r"● 試験日\s*\n\s*(.+)")),
                    ("受付時間", self._match(text, r"● 受付時間\s*\n\s*(.+)")),
                ],
            }
        if subject.startswith("【受験票発送】"):
            return {
                "title": "TOEIC受験票発送",
                "description": "受験票が発送されました",
                "color": Color.blue(),
                "emoji": "✉️",
                "fields": [
                    ("試験回数", self._match(text, r"● 試験回数\s*\n\s*(.+)")),
                    ("試験日", self._match(text, r"● 試験日\s*\n\s*(.+)")),
                    ("受付時間", self._match(text, r"● 受付時間\s*\n\s*(.+)")),
                ],
            }
        if subject.startswith("【申込受領通知】"):
            return {
                "title": "TOEIC申込受付",
                "description": "TOEIC公開テストの申込を受け付けました",
                "color": Color.green(),
                "emoji": "✅",
                "fields": [
                    ("試験日", self._match(text, r"試験日：\s*(.+)")),
                    ("受験地", self._match(text, r"受験地：\s*(.+)")),
                    ("オンライン番号", self._match(text, r"オンライン番号：\s*(.+)")),
                    ("申込番号", self._match(text, r"申込番号：\s*(.+)")),
                ],
            }
        return None

    async def handle(self, details):
        subject = details.get("subject", "")
        if subject in IGNORED_SUBJECTS:
            return

        payload = details.get("payload", {})
        text = self._extract_body(payload).replace("\r\n", "\n").strip()
        notification = self._parse(subject, text)
        if notification is None:
            text = text[:500] + ("\n…(省略)" if len(text) > 500 else "")
            embed = Embed(
                title=subject or "(件名なし)",
                description=text or "(本文なし)",
                color=Color.blue(),
                timestamp=self._received_at(payload),
            )
            embed.set_footer(text="IIBC（未対応の通知）")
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
        embed.set_footer(text="IIBC / TOEIC")
        await self.sender(content=f"{notification['emoji']} {embed.description}", embed=embed)
