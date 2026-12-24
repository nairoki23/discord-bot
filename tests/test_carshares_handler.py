import base64
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from utils.gmail_handlers.carshares import (
    CARSHARES_ADDRESS,
    MAX_NOTE_LENGTH,
    CarsharesHandler,
)


def text_payload(text, date="Fri, 18 Dec 2026 22:15:00 +0900"):
    return {
        "mimeType": "text/plain",
        "headers": [{"name": "Date", "value": date}],
        "body": {"data": base64.urlsafe_b64encode(text.encode()).decode()},
    }


BODY = """TEST0000-001　様

【ご予約内容】
予約ID: 12345678
ステーション: テスト駐車場（地下駐車場）（自転車禁止）
住所: 東京都千代田区テスト１-２-３
車名: シビック（青）
車両No: 品川300 わ 1234
予約時間: 2026/12/12(土) 16:20 〜 2026/12/12(土) 20:00 (3時間40分)
概算料金: 4840円
"""

RESERVED_WITH_NOTES_BODY = """TEST0000-001 様

【ご予約内容】
予約ID: 12345679
ステーション: テスト第３ステーション（自転車禁止）
住所: 東京都中央区テスト１-６-１７
車名: 新型ヴェゼル　ｅ：ＨＥＶ（黒）
車両No: 品川303 わ 5678
予約時間: 2026/12/18(金) 19:50 〜 2026/12/18(金) 22:20 (2時間30分)
概算料金: 2850円
　　　　　通常料金（×15）
交代運転者: 設定されていません
トラブルあんしんサポート: 申し込み済み

【エンジン始動に関する注意事項】
ハイブリッド車種のため、「Ready」ランプが点灯していればご出発可能です。

■車種ごとの操作方法はこちら
https://example.com/manuals/test-car.pdf


【ステーションの注意事項】
■駐車区画「Ａ番、Ｂ番」
■不正駐車防止の為出庫後必ずスタンドサインを車室中央に設置してください。

車両ナンバーは変更になる可能性があります。
最新情報は、ステーション到着時にアプリ・会員ページでご確認ください。
"""

RETURNED_BODY = """TEST0000-001 様

三井のカーシェアーズをご利用いただき、ありがとうございます。
クルマのご利用終了を受付ましたので、ご利用記録をご確認ください。

【ご予約内容】
予約ID: 12345679
ステーション: テスト第３ステーション（自転車禁止）
車名: 新型ヴェゼル　ｅ：ＨＥＶ（黒）
車両No: 品川303 わ 5678
予約時間: 2026/12/18(金) 19:50 〜 2026/12/18(金) 22:30 (2時間40分)

【ご利用記録】
利用時間: 2026/12/18(金) 19:43 〜 2026/12/18(金) 22:13 (2時間30分)
料金対象時間: 2026/12/18(金) 19:50 〜 2026/12/18(金) 22:20 (2時間30分)
-------------------------
利用料金: 2850円
-------------------------
(内訳)
時間料金: 2850円
(適用)通常料金（×15）
超過料金: {overtime}
距離料金: 0円
(走行距離)28km
"""

ENDING_SOON_BODY = """TEST0000-001 様

三井のカーシェアーズをご利用いただき、ありがとうございます。
あと30分で予約終了時間となります。

【ご予約内容】
予約ID: 12345679
ステーション: テスト第３ステーション（自転車禁止）
車名: 新型ヴェゼル　ｅ：ＨＥＶ（黒）
車両No: 品川303わ5678
予約時間: 2026/12/18(金) 19:50 〜 2026/12/18(金) 22:30 (0日2時間40分)

【ご注意】


予約の延長は 2026/12/20(日) 11:30 まで可能です。
延長をご希望の場合は、アプリまたはWEBから延長操作をお願いします。
"""

STARTING_SOON_BODY = """TEST0000-001 様

三井のカーシェアーズをご利用いただき、ありがとうございます。
あと３０分で予約時間となります。

【ご予約内容】
予約ID: 12345680
ステーション: テスト駐車場（地下駐車場）（自転車禁止）
住所: 東京都千代田区テスト１-２-３
車名: シビック（青）
車両No: 品川301 わ 999
予約時間: 2026/12/17(木) 11:10 〜 2026/12/17(木) 11:40 (0日0時間30分)

【ステーションの注意事項】


車両ナンバーは変更になる可能性があります。
"""

TOMORROW_BODY = """TEST0000-001 様

ご予約の日が明日となりましたのでお知らせいたします。

【ご予約内容】
予約ID: 12345680
ステーション: テスト駐車場（地下駐車場）（自転車禁止）
住所: 東京都千代田区テスト１-２-３
車名: シビック（青）
車両No: 品川301 わ 999
予約時間: 2026/12/17(木) 11:00 〜 2026/12/17(木) 11:30 (0日0時間30分)

【ステーションの注意事項】
■車番認証により入出庫できます。（パスカード不要）

車両ナンバーは変更になる可能性があります。
"""

ACCIDENT_BODY = """TEST0000-001 様

三井のカーシェアーズでございます。
以下の手順に沿ってご対応いただき、本メールへの引用返信をお願いいたします。

▼事故対応の流れ
1. 事故現場の安全確保および負傷者の救護
2. 警察への連絡
3. 相手方の「氏名」と「連絡先」を確認
4. 保険会社への連絡
5. 事故状況の写真撮影
6. 本メールへの引用返信

▼詳細
2. 警察への連絡（連絡先：110）
4. 保険会社への連絡（連絡先：0120-000-111）

サポート・センター
TEL：0120-000-222（24時間対応）
"""


class CarsharesHandlerTestCase(unittest.IsolatedAsyncioTestCase):
    async def handle(self, subject, payload):
        sent = []

        async def sender(**kwargs):
            sent.append(kwargs)

        handler = CarsharesHandler(sender)
        self.assertEqual(handler.address, CARSHARES_ADDRESS)
        await handler.handle({"subject": subject, "payload": payload})
        return sent

    async def send(self, subject, payload):
        sent = await self.handle(subject, payload)
        self.assertEqual(len(sent), 1)
        return sent[0]


class CarsharesHandlerTests(CarsharesHandlerTestCase):
    async def test_reservation_change_is_sent_in_car_notification_layout(self):
        message = await self.send(
            "【三井のカーシェアーズ】 クルマのご予約の変更を受付けました",
            text_payload(BODY),
        )

        self.assertEqual(message["content"], "🔁 テスト駐車場（地下駐車場）（自転車禁止）で予約を変更しました")
        self.assertEqual(message["embed"].title, "カーシェア予約変更")
        self.assertEqual(
            [(field.name, field.value) for field in message["embed"].fields],
            [
                ("利用開始", "2026/12/12(土) 16:20（<t:1797060000:R>）"),
                ("返却予定", "2026/12/12(土) 20:00"),
                ("利用時間", "3時間40分"),
                ("ステーション", "テスト駐車場（地下駐車場）（自転車禁止）"),
                ("住所", "東京都千代田区テスト１-２-３"),
                ("車両", "シビック（青）（品川300 わ 1234）"),
                ("概算料金", "4840円"),
                ("予約ID", "12345678"),
            ],
        )

    async def test_reservation_shows_support_engine_and_station_notes(self):
        message = await self.send(
            "【三井のカーシェアーズ】 クルマのご予約を受付けました",
            text_payload(RESERVED_WITH_NOTES_BODY),
        )

        embed = message["embed"]
        self.assertEqual(message["content"], "🚗 テスト第３ステーション（自転車禁止）で予約しました")
        fields = {field.name: field for field in embed.fields}
        self.assertEqual(fields["あんしんサポート"].value, "申し込み済み")
        self.assertFalse(fields["エンジン始動"].inline)
        self.assertIn("Ready", fields["エンジン始動"].value)
        self.assertIn("https://example.com/manuals/test-car.pdf", fields["エンジン始動"].value)
        self.assertFalse(fields["ステーション注意事項"].inline)
        self.assertIn("駐車区画「Ａ番、Ｂ番」", fields["ステーション注意事項"].value)
        self.assertNotIn("車両ナンバーは変更になる可能性があります", fields["ステーション注意事項"].value)

    async def test_unsubscribed_support_is_omitted_and_cancel_has_no_relative_time(self):
        body = RESERVED_WITH_NOTES_BODY.replace("申し込み済み", "未申し込み")
        reserved = await self.send("【三井のカーシェアーズ】 クルマのご予約を受付けました", text_payload(body))
        self.assertNotIn("あんしんサポート", {f.name for f in reserved["embed"].fields})

        canceled = await self.send(
            "【三井のカーシェアーズ】 クルマのご予約のキャンセルを受付けました",
            text_payload(body),
        )
        fields = {f.name: f.value for f in canceled["embed"].fields}
        self.assertEqual(canceled["content"], "❌ テスト第３ステーション（自転車禁止）で予約を取り消しました")
        self.assertEqual(fields["利用開始"], "2026/12/18(金) 19:50")
        self.assertNotIn("ステーション注意事項", fields)

    async def test_returned_shows_usage_record_and_omits_zero_overtime(self):
        message = await self.send(
            "【三井のカーシェアーズ】 クルマのご利用終了を確認しました",
            text_payload(RETURNED_BODY.format(overtime="0円")),
        )

        embed = message["embed"]
        self.assertEqual(message["content"], "✅ 返却しました（合計 2850円）")
        self.assertEqual(embed.title, "カーシェア返却")
        self.assertEqual(
            [(field.name, field.value) for field in embed.fields],
            [
                ("利用時間", "2026/12/18(金) 19:43 〜 22:13 (2時間30分)"),
                ("料金対象時間", "2026/12/18(金) 19:50 〜 22:20 (2時間30分)"),
                ("走行距離", "28km"),
                ("時間料金", "2850円（通常料金（×15））"),
                ("距離料金", "0円"),
                ("利用料金", "2850円"),
                ("ステーション", "テスト第３ステーション（自転車禁止）"),
                ("車両", "新型ヴェゼル　ｅ：ＨＥＶ（黒）（品川303 わ 5678）"),
                ("予約ID", "12345679"),
            ],
        )

    async def test_returned_shows_overtime_when_charged(self):
        message = await self.send(
            "【三井のカーシェアーズ】 クルマのご利用終了を確認しました",
            text_payload(RETURNED_BODY.format(overtime="500円")),
        )

        fields = {field.name: field.value for field in message["embed"].fields}
        self.assertEqual(fields["超過料金"], "500円")

    async def test_ending_soon_shows_remaining_time_and_extension_limit(self):
        message = await self.send(
            "【三井のカーシェアーズ】予約終了時刻のご案内です",
            text_payload(ENDING_SOON_BODY),
        )

        embed = message["embed"]
        self.assertEqual(message["content"], "⏰ あと30分で予約終了時間です")
        self.assertEqual(embed.title, "返却時間のお知らせ")
        # 2026/12/18 22:30 JST = 2026-12-18T13:30:00Z
        self.assertEqual(
            [(field.name, field.value) for field in embed.fields],
            [
                ("返却予定", "2026/12/18(金) 22:30（<t:1797600600:R>）"),
                ("延長可能期限", "2026/12/20(日) 11:30"),
                ("ステーション", "テスト第３ステーション（自転車禁止）"),
                ("車両", "新型ヴェゼル　ｅ：ＨＥＶ（黒）（品川303わ5678）"),
                ("予約ID", "12345679"),
            ],
        )

    async def test_starting_soon_normalizes_fullwidth_minutes_and_short_duration(self):
        message = await self.send(
            "【三井のカーシェアーズ】予約開始のご案内です",
            text_payload(STARTING_SOON_BODY),
        )

        embed = message["embed"]
        self.assertEqual(message["content"], "🔔 あと30分で予約時間です")
        self.assertEqual(embed.title, "予約時間のお知らせ")
        fields = {field.name: field.value for field in embed.fields}
        self.assertEqual(fields["利用時間"], "30分")
        self.assertNotIn("ステーション注意事項", fields)

    async def test_tomorrow_and_days_before_reminders(self):
        tomorrow = await self.send(
            "【三井のカーシェアーズ】明日のご予約についてご案内",
            text_payload(TOMORROW_BODY),
        )
        self.assertEqual(tomorrow["content"], "📅 明日はテスト駐車場（地下駐車場）（自転車禁止）の予約があります")
        self.assertEqual(tomorrow["embed"].title, "明日の予約案内")
        t_fields = {field.name: field.value for field in tomorrow["embed"].fields}
        self.assertIn("車番認証", t_fields["ステーション注意事項"])

        days_before = await self.send(
            "【三井のカーシェアーズ】予約3日前のご案内",
            text_payload(TOMORROW_BODY),
        )
        self.assertEqual(days_before["content"], "📅 3日後にテスト駐車場（地下駐車場）（自転車禁止）の予約があります")
        self.assertEqual(days_before["embed"].title, "予約3日前の案内")

    async def test_long_station_notes_are_truncated(self):
        body = TOMORROW_BODY.replace(
            "■車番認証により入出庫できます。（パスカード不要）",
            "あ" * (MAX_NOTE_LENGTH + 50),
        )
        message = await self.send("【三井のカーシェアーズ】明日のご予約についてご案内", text_payload(body))

        fields = {field.name: field.value for field in message["embed"].fields}
        self.assertTrue(fields["ステーション注意事項"].endswith("\n…(省略)"))

    async def test_accident_response_hides_member_id_and_shows_flow_and_contacts(self):
        message = await self.send(
            "【三井のカーシェアーズ】事故発生時の対応（TEST0000-001）",
            text_payload(ACCIDENT_BODY),
        )

        embed = message["embed"]
        self.assertEqual(embed.title, "事故発生時の対応案内")
        self.assertTrue(message["content"].startswith("🚨 "))
        fields = {field.name: field.value for field in embed.fields}
        self.assertIn("1. 事故現場の安全確保", fields["対応の流れ"])
        self.assertIn("6. 本メールへの引用返信", fields["対応の流れ"])
        self.assertIn("警察: 110", fields["連絡先"])
        self.assertIn("保険会社: 0120-000-111", fields["連絡先"])
        self.assertIn("サポートセンター: 0120-000-222（24時間対応）", fields["連絡先"])

        sent_text = " ".join(
            [message["content"], embed.title, embed.description]
            + [f"{f.name} {f.value}" for f in embed.fields]
        )
        self.assertNotIn("TEST0000-001", sent_text)

    async def test_ignored_enrollment_subjects_are_not_sent(self):
        for subject in (
            "【三井のカーシェアーズ】個人入会手続き用URL",
            "【三井のカーシェアーズ】個人入会を受け付けました（まだ手続きは完了していません）",
            "【三井のカーシェアーズ】個人入会完了のお知らせ",
            "【三井のカーシェアーズ】カーシェア利用時の注意点について",
        ):
            with self.subTest(subject=subject):
                self.assertEqual(await self.handle(subject, text_payload("本文")), [])

    async def test_unknown_subject_is_forwarded_as_unhandled_notification(self):
        message = await self.send(
            "【三井のカーシェアーズ】お知らせ",
            text_payload("TEST0000-001 様\n本文テキスト"),
        )

        self.assertEqual(message["content"], "📩 **【三井のカーシェアーズ】お知らせ**")
        self.assertEqual(message["embed"].description, "本文テキスト")
        self.assertEqual(message["embed"].footer.text, "三井のカーシェアーズ（未対応の通知）")
        self.assertEqual(
            message["embed"].timestamp,
            datetime(2026, 12, 18, 22, 15, tzinfo=ZoneInfo("Asia/Tokyo")),
        )


if __name__ == "__main__":
    unittest.main()
