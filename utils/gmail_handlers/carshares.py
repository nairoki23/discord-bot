"""三井のカーシェアーズ（旧カレコ）の通知を車ch向けに整形して送る。"""

import base64
import re
from datetime import datetime
from email.utils import parsedate_to_datetime
from unicodedata import normalize
from zoneinfo import ZoneInfo

from discord import Color, Embed

from service.google.gmail.handler_base import BaseHandler


CARSHARES_ADDRESS = "customer_service@carshares.jp"
JST = ZoneInfo("Asia/Tokyo")
MAX_NOTE_LENGTH = 600

# 予約系（予約・変更・取消）の件名 → (種別, タイトル, 色, 絵文字)
RESERVATION_SUBJECT_KINDS = {
    "クルマのご予約を受付けました": ("予約", "カーシェア予約完了", Color.green(), "🚗"),
    "クルマのご予約の変更を受付けました": ("変更", "カーシェア予約変更", Color.blurple(), "🔁"),
    "クルマのご予約のキャンセルを受付けました": ("取消", "カーシェア予約取消", Color.red(), "❌"),
}

# 通知しない件名（「【三井のカーシェアーズ】」を除いた部分）
IGNORED_SUBJECTS = {
    "個人入会手続き用URL",
    "個人入会を受け付けました（まだ手続きは完了していません）",
    "個人入会完了のお知らせ",
    "カーシェア利用時の注意点について",
}

DAYS_BEFORE_PATTERN = re.compile(r"予約([0-9０-９]+)日前のご案内")
STATION_NOTES_END_PATTERN = re.compile(
    r"^(?:車両ナンバーは変更になる可能性があります"
    r"|■(?:年末年始のご利用|「トラブルあんしんサポート」|初めてご利用|運転初心者|予約の変更・キャンセル)"
    r"|【ご予約の注意事項】"
    r"|※本メールにお心当たりのない方)",
    re.M,
)
ENGINE_NOTES_END_PATTERN = re.compile(
    r"^(?:【[^】]+】"
    r"|車両ナンバーは変更になる可能性があります"
    r"|■(?:年末年始のご利用|「トラブルあんしんサポート」|初めてご利用|予約の変更・キャンセル))",
    re.M,
)


class CarsharesHandler(BaseHandler):
    """三井のカーシェアーズの予約・リマインド・返却・事故対応通知を解析する。"""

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
    def _subject_body(subject):
        return subject.removeprefix("【三井のカーシェアーズ】").strip()

    @staticmethod
    def _with_relative(value):
        match = re.search(r"(\d{4}/\d{2}/\d{2})\([^)]*\)\s+(\d{2}:\d{2})", value)
        if not match:
            return value
        moment = datetime.strptime(
            f"{match.group(1)} {match.group(2)}", "%Y/%m/%d %H:%M"
        ).replace(tzinfo=JST)
        return f"{value}（<t:{int(moment.timestamp())}:R>）"

    @staticmethod
    def _format_duration(value):
        """'0日2時間40分' → '2時間40分'、'0日0時間30分' → '30分'。"""
        shortened = re.sub(r"^0日(?:0時間)?", "", value.strip())
        return shortened or value.strip()

    @staticmethod
    def _shorten_period(value):
        """同じ日付の終了日を省いて短くする。"""
        match = re.match(
            r"^(\d{4}/\d{2}/\d{2}\([^)]*\))\s+(\d{2}:\d{2})\s+〜\s+"
            r"(\d{4}/\d{2}/\d{2}\([^)]*\))\s+(\d{2}:\d{2})(.*)$",
            value.strip(),
        )
        if match and match.group(1) == match.group(3):
            return f"{match.group(1)} {match.group(2)} 〜 {match.group(4)}{match.group(5)}"
        return value.strip()

    @staticmethod
    def _format_vehicle(car, vehicle_number):
        if car and vehicle_number:
            return f"{car}（{vehicle_number}）"
        return car or vehicle_number

    @staticmethod
    def _truncate(text, limit=MAX_NOTE_LENGTH):
        if len(text) > limit:
            return text[:limit] + "\n…(省略)"
        return text

    @staticmethod
    def _extract_section(text, heading, end_pattern):
        """見出し直後から終了パターン手前までのテキストを整形して返す。"""
        match = re.search(rf"^{re.escape(heading)}\s*\n(.*)", text, re.M | re.S)
        if not match:
            return ""
        body = match.group(1)
        end_match = end_pattern.search(body)
        if end_match:
            body = body[:end_match.start()]
        lines = [line.rstrip() for line in body.strip().splitlines()]
        cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
        return cleaned

    @staticmethod
    def _add_fields(embed, fields, *, inline=True):
        for name, value in fields:
            if value:
                embed.add_field(name=name, value=value, inline=inline)

    def _parse_reservation_common(self, text):
        reservation_time = self._match(text, r"予約時間:\s*(.+)")
        time_match = re.match(
            r"(.+?)\s+〜\s+(.+?)\s+\(([^)]+)\)", reservation_time
        )
        return {
            "number": self._match(text, r"予約ID:\s*(.+)"),
            "station": self._match(text, r"ステーション:\s*(.+)"),
            "address": self._match(text, r"住所:\s*(.+)"),
            "car": self._match(text, r"車名:\s*(.+)"),
            "vehicle_number": self._match(text, r"車両No:\s*(.+)"),
            "start": time_match.group(1) if time_match else reservation_time,
            "end": time_match.group(2) if time_match else "",
            "duration": self._format_duration(time_match.group(3)) if time_match else "",
            "price": self._match(text, r"概算料金:\s*(.+)"),
            "support": self._match(text, r"トラブルあんしんサポート:\s*(.+)"),
            "engine_notes": self._extract_section(
                text, "【エンジン始動に関する注意事項】", ENGINE_NOTES_END_PATTERN
            ),
            "station_notes": self._extract_section(
                text, "【ステーションの注意事項】", STATION_NOTES_END_PATTERN
            ),
        }

    def _parse(self, subject, text):
        subject_body = self._subject_body(subject)

        if subject_body in RESERVATION_SUBJECT_KINDS:
            kind, title, color, emoji = RESERVATION_SUBJECT_KINDS[subject_body]
            data = self._parse_reservation_common(text)
            data.update({"kind": kind, "title": title, "color": color, "emoji": emoji})
            return data

        if subject_body == "クルマのご利用終了を確認しました":
            data = self._parse_reservation_common(text)
            data.update({
                "kind": "返却",
                "used": self._shorten_period(self._match(text, r"利用時間:\s*(.+)")),
                "billed_time": self._shorten_period(self._match(text, r"料金対象時間:\s*(.+)")),
                "total": self._match(text, r"利用料金:\s*(.+)"),
                "time_fee": self._match(text, r"時間料金:\s*(.+)"),
                "applied_plan": self._match(text, r"\(適用\)(.+)"),
                "overtime_fee": self._match(text, r"超過料金:\s*(.+)"),
                "distance_fee": self._match(text, r"距離料金:\s*(.+)"),
                "distance": self._match(text, r"\(走行距離\)(.+)"),
            })
            return data

        if subject_body == "予約終了時刻のご案内です":
            data = self._parse_reservation_common(text)
            minutes = self._match(text, r"あと([0-9０-９]+分)で予約終了時間")
            data.update({
                "kind": "終了前",
                "minutes_left": normalize("NFKC", minutes) if minutes else "",
                "extendable_until": self._match(text, r"予約の延長は\s*(.+?)\s*まで可能です"),
            })
            return data

        if subject_body == "予約開始のご案内です":
            data = self._parse_reservation_common(text)
            minutes = self._match(text, r"あと([0-9０-９]+分)で予約時間")
            data.update({
                "kind": "開始前",
                "minutes_until_start": normalize("NFKC", minutes) if minutes else "",
            })
            return data

        if subject_body == "明日のご予約についてご案内":
            data = self._parse_reservation_common(text)
            data.update({"kind": "明日"})
            return data

        days_match = DAYS_BEFORE_PATTERN.fullmatch(subject_body)
        if days_match:
            data = self._parse_reservation_common(text)
            data.update({"kind": "数日前", "days_before": normalize("NFKC", days_match.group(1))})
            return data

        if subject_body.startswith("事故発生時の対応"):
            flow = self._extract_section(text, "▼事故対応の流れ", re.compile(r"^▼", re.M))
            police = self._match(text, r"警察への連絡（連絡先[：:]([^）]+)）")
            insurance = self._match(text, r"保険会社への連絡（連絡先[：:]([^）]+)）")
            support = self._match(text, r"サポート・センター\s*\n\s*TEL[：:](.+)")
            contacts = []
            if police:
                contacts.append(f"警察: {police}")
            if insurance:
                contacts.append(f"保険会社: {insurance}")
            if support:
                contacts.append(f"サポートセンター: {support}")
            return {
                "kind": "事故対応",
                "flow": flow,
                "contacts": "\n".join(contacts),
            }

        return None

    def _build(self, n):
        kind = n["kind"]
        station = n.get("station") or "(ステーション不明)"
        vehicle = self._format_vehicle(n.get("car", ""), n.get("vehicle_number", ""))

        if kind in ("予約", "変更", "取消"):
            action = {"予約": "予約しました", "変更": "予約を変更しました", "取消": "予約を取り消しました"}[kind]
            active = kind != "取消"
            start = self._with_relative(n["start"]) if active else n["start"]
            support = n["support"] if active and n["support"] and n["support"] != "未申し込み" else ""
            embed = Embed(
                title=n["title"],
                description=f"{station}で{action}",
                color=n["color"],
            )
            self._add_fields(embed, [
                ("利用開始", start),
                ("返却予定", n["end"]),
                ("利用時間", n["duration"]),
                ("ステーション", n["station"]),
                ("住所", n["address"]),
                ("車両", vehicle),
                ("概算料金", n["price"]),
                ("あんしんサポート", support),
                ("予約ID", n["number"]),
            ])
            if active:
                self._add_fields(embed, [
                    ("エンジン始動", self._truncate(n["engine_notes"])),
                    ("ステーション注意事項", self._truncate(n["station_notes"])),
                ], inline=False)
            return n["emoji"], embed

        if kind == "返却":
            description = f"返却しました（合計 {n['total']}）" if n["total"] else "返却しました"
            overtime = n["overtime_fee"] if n["overtime_fee"] and not n["overtime_fee"].startswith("0円") else ""
            time_fee = f"{n['time_fee']}（{n['applied_plan']}）" if n["time_fee"] and n["applied_plan"] else n["time_fee"]
            embed = Embed(title="カーシェア返却", description=description, color=Color.teal())
            self._add_fields(embed, [
                ("利用時間", n["used"]),
                ("料金対象時間", n["billed_time"]),
                ("走行距離", n["distance"]),
                ("時間料金", time_fee),
                ("超過料金", overtime),
                ("距離料金", n["distance_fee"]),
                ("利用料金", n["total"]),
                ("ステーション", n["station"]),
                ("車両", vehicle),
                ("予約ID", n["number"]),
            ])
            return "✅", embed

        if kind == "終了前":
            description = (
                f"あと{n['minutes_left']}で予約終了時間です"
                if n["minutes_left"]
                else "まもなく予約終了時間です"
            )
            embed = Embed(title="返却時間のお知らせ", description=description, color=Color.orange())
            self._add_fields(embed, [
                ("返却予定", self._with_relative(n["end"]) or "不明"),
                ("延長可能期限", n["extendable_until"]),
                ("ステーション", n["station"]),
                ("車両", vehicle),
                ("予約ID", n["number"]),
            ])
            return "⏰", embed

        if kind == "開始前":
            description = (
                f"あと{n['minutes_until_start']}で予約時間です"
                if n["minutes_until_start"]
                else "まもなく予約時間です"
            )
            embed = Embed(title="予約時間のお知らせ", description=description, color=Color.blue())
            self._add_fields(embed, [
                ("利用開始", self._with_relative(n["start"]) or "不明"),
                ("返却予定", n["end"]),
                ("利用時間", n["duration"]),
                ("ステーション", n["station"]),
                ("住所", n["address"]),
                ("車両", vehicle),
                ("予約ID", n["number"]),
            ])
            self._add_fields(embed, [
                ("ステーション注意事項", self._truncate(n["station_notes"])),
            ], inline=False)
            return "🔔", embed

        if kind in ("明日", "数日前"):
            if kind == "明日":
                title = "明日の予約案内"
                description = f"明日は{station}の予約があります"
            else:
                days = n["days_before"]
                title = f"予約{days}日前の案内"
                description = f"{days}日後に{station}の予約があります"
            embed = Embed(title=title, description=description, color=Color.blue())
            self._add_fields(embed, [
                ("利用開始", self._with_relative(n["start"]) or "不明"),
                ("返却予定", n["end"]),
                ("利用時間", n["duration"]),
                ("ステーション", n["station"]),
                ("住所", n["address"]),
                ("車両", vehicle),
                ("予約ID", n["number"]),
            ])
            self._add_fields(embed, [
                ("ステーション注意事項", self._truncate(n["station_notes"])),
            ], inline=False)
            return "📅", embed

        embed = Embed(
            title="事故発生時の対応案内",
            description="事故対応の手順と連絡先がメールで届いています。手順に沿って対応し、メールへ引用返信してください",
            color=Color.red(),
        )
        self._add_fields(embed, [
            ("対応の流れ", self._truncate(n["flow"])),
            ("連絡先", n["contacts"]),
        ], inline=False)
        return "🚨", embed

    async def handle(self, details):
        subject = details.get("subject", "")
        if self._subject_body(subject) in IGNORED_SUBJECTS:
            return
        payload = details.get("payload", {})
        text = self._extract_body(payload).replace("\r\n", "\n")
        received_at = self._received_at(payload)
        notification = self._parse(subject, text)
        if notification is None:
            lines = [line for line in text.strip().splitlines() if not line.strip().endswith("様")]
            body = "\n".join(lines).strip() or "(本文なし)"
            if len(body) > 500:
                body = body[:500] + "\n…(省略)"
            embed = Embed(
                title=subject or "(件名なし)",
                description=body,
                color=Color.blue(),
                timestamp=received_at,
            )
            embed.set_footer(text="三井のカーシェアーズ（未対応の通知）")
            await self.sender(content=f"📩 **{subject}**", embed=embed)
            return

        emoji, embed = self._build(notification)
        embed.timestamp = received_at
        embed.set_footer(text="三井のカーシェアーズ")
        await self.sender(content=f"{emoji} {embed.description}", embed=embed)
