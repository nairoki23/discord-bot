import base64
import unittest

from utils.gmail_handlers.iibc import IibcHandler


def text_payload(text):
    return {"body": {"data": base64.urlsafe_b64encode(text.encode()).decode()}}


class IibcHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_exam_date_notification(self):
        sent = []

        async def sender(**kwargs):
            sent.append(kwargs)

        await IibcHandler(sender).handle({
            "subject": "【試験日のお知らせ】第445回TOEIC Listening & Reading公開テスト 2026年12月06日（日） 午後",
            "payload": text_payload(
                "● 試験回数\n  445回\n\n"
                "● 試験日\n  2026年12月06日（日） 午後\n\n"
                "● 受付時間\n  14:05～14:35\n"
            ),
        })

        message = sent[0]
        self.assertEqual(message["content"], "📝 試験日が近づいています")
        self.assertEqual(message["embed"].title, "TOEIC試験日のお知らせ")
        self.assertEqual(
            [(field.name, field.value) for field in message["embed"].fields],
            [("試験回数", "445回"), ("試験日", "2026年12月06日（日） 午後"), ("受付時間", "14:05～14:35")],
        )

    async def test_application_notification(self):
        sent = []

        async def sender(**kwargs):
            sent.append(kwargs)

        await IibcHandler(sender).handle({
            "subject": "【申込受領通知】第445回TOEIC Listening & Reading公開テスト",
            "payload": text_payload(
                "試験日： 2026年 12月 6日（日） 午後\n"
                "受験地： 千葉\n"
                "オンライン番号： 10445166412\n"
                "申込番号： 106816819\n"
            ),
        })

        self.assertEqual(sent[0]["embed"].title, "TOEIC申込受付")
        self.assertEqual(sent[0]["embed"].fields[1].value, "千葉")
        self.assertEqual(sent[0]["embed"].fields[3].value, "106816819")

    async def test_confirmation_code_is_not_sent(self):
        sent = []

        async def sender(**kwargs):
            sent.append(kwargs)

        await IibcHandler(sender).handle({
            "subject": "【TOEIC Program】確認コード通知",
            "payload": text_payload("確認コード: 123456"),
        })

        self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
