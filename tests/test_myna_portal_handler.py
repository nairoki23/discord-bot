import base64
import unittest

from utils.gmail_handlers.myna_portal import MynaPortalHandler


def text_payload(text):
    return {"body": {"data": base64.urlsafe_b64encode(text.encode()).decode()}}


class MynaPortalHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_login_notification(self):
        sent = []

        async def sender(**kwargs):
            sent.append(kwargs)

        await MynaPortalHandler(sender).handle({
            "subject": "マイナポータルにログインしました",
            "payload": text_payload(
                "マイナポータルにログインがありました。(ログイン日時：2026年12月03日12時42分)"
            ),
        })

        self.assertEqual(sent[0]["content"], "🔐 マイナポータルへのログインがありました。心当たりがあるか確認してください。")
        self.assertEqual(sent[0]["embed"].fields[0].value, "2026年12月03日12時42分")

    async def test_passport_application_notification(self):
        sent = []

        async def sender(**kwargs):
            sent.append(kwargs)

        await MynaPortalHandler(sender).handle({
            "subject": "パスポート申請についての新しい連絡が届いています。",
            "payload": text_payload(
                "手続き名\nパスポート申請\n\n"
                "申請状況\n自治体コメント追加・メッセージ連携\n\n"
                "更新日\n11月20日"
            ),
        })

        self.assertEqual(sent[0]["embed"].title, "マイナポータルに新しい連絡")
        self.assertEqual(
            [(field.name, field.value) for field in sent[0]["embed"].fields],
            [("手続き名", "パスポート申請"), ("申請状況", "自治体コメント追加・メッセージ連携"), ("更新日", "11月20日")],
        )

    async def test_unknown_subject_is_forwarded(self):
        sent = []

        async def sender(**kwargs):
            sent.append(kwargs)

        await MynaPortalHandler(sender).handle({
            "subject": "マイナポータルのお知らせ",
            "payload": text_payload("本文"),
        })

        self.assertEqual(sent[0]["content"], "📩 **マイナポータルのお知らせ**")


if __name__ == "__main__":
    unittest.main()
