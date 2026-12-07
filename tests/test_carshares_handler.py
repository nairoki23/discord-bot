import base64
import unittest

from utils.gmail_handlers.carshares import CarsharesHandler


def text_payload(text):
    return {"body": {"data": base64.urlsafe_b64encode(text.encode()).decode()}}


BODY = """CPA20629-001　様

【ご予約内容】
予約ID: 22904626
ステーション: 新宿サブナード（地下駐車場）（自転車禁止）
住所: 東京都新宿区新宿３-１５-１２
車名: シビック（青）
車両No: 練馬300 わ 9422
予約時間: 2026/12/12(土) 16:20 〜 2026/12/12(土) 20:00 (3時間40分)
概算料金: 4840円
"""


class CarsharesHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_reservation_change_is_sent_in_car_notification_layout(self):
        sent = []

        async def sender(**kwargs):
            sent.append(kwargs)

        handler = CarsharesHandler(sender)
        await handler.handle({
            "subject": "【三井のカーシェアーズ】 クルマのご予約の変更を受付けました",
            "payload": text_payload(BODY),
        })

        message = sent[0]
        self.assertEqual(message["content"], "🔁 新宿サブナード（地下駐車場）（自転車禁止）で予約を変更しました")
        self.assertEqual(message["embed"].title, "カーシェア予約変更")
        self.assertEqual(
            [(field.name, field.value) for field in message["embed"].fields],
            [
                ("利用開始", "2026/12/12(土) 16:20（<t:1797060000:R>）"),
                ("返却予定", "2026/12/12(土) 20:00"),
                ("利用時間", "3時間40分"),
                ("ステーション", "新宿サブナード（地下駐車場）（自転車禁止）"),
                ("住所", "東京都新宿区新宿３-１５-１２"),
                ("車両", "シビック（青）（練馬300 わ 9422）"),
                ("概算料金", "4840円"),
                ("予約ID", "22904626"),
            ],
        )

    async def test_unknown_subject_is_forwarded_as_unhandled_notification(self):
        sent = []

        async def sender(**kwargs):
            sent.append(kwargs)

        handler = CarsharesHandler(sender)
        await handler.handle({
            "subject": "【三井のカーシェアーズ】お知らせ",
            "payload": text_payload("本文テキスト"),
        })

        self.assertEqual(sent[0]["content"], "📩 **【三井のカーシェアーズ】お知らせ**")
        self.assertEqual(sent[0]["embed"].footer.text, "三井のカーシェアーズ（未対応の通知）")


if __name__ == "__main__":
    unittest.main()
