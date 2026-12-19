"""Fixed local screen evidence, no conversational or persistence route."""
import base64
import json
from threading import Event
import unittest
from unittest.mock import patch

from amadeus.core import Refused
from amadeus.local import GEMMA, Ollama
from amadeus.screenshot_qa import ask
from research.personality.model_trial import panel


class ScreenshotQuestionTests(unittest.TestCase):
    def test_only_snapshot_and_current_question_in_actual_prepared_request(self):
        model, png, stop = Ollama(GEMMA), panel(False), Event()
        def reply(body,emit,preview,cancelled):
            request=json.loads(body)
            self.assertIs(cancelled,stop)
            self.assertIsNone(preview)
            self.assertEqual(request["model"],GEMMA)
            self.assertNotIn("tools",request)
            self.assertEqual([turn["role"] for turn in request["messages"]],["system","user"])
            question=request["messages"][1]
            self.assertEqual(question, {
                "role":"user","content":"画面顶部是几？","images":[base64.b64encode(png).decode("ascii")],
            })
            emit("27です。｜是27。")
        with patch.object(model,"stream_with_preview",reply):
            self.assertEqual(ask(model,png,"  画面顶部是几？  ",stop),("27です。","是27。"))

    def test_invalid_cancelled_or_inconsistent_reply_is_not_released(self):
        model, png, stop = Ollama(GEMMA), panel(False), Event()
        with patch.object(model,"stream_with_preview") as invoke:
            with self.assertRaises(Refused):
                ask(model,b"invalid","Question",stop)
            stop.set()
            with self.assertRaises(KeyboardInterrupt):
                ask(model,png,"Question",stop)
            invoke.assert_not_called()
        stop.clear()
        with patch.object(model,"stream_with_preview",
                          side_effect=lambda _body,emit,_preview,_stop:emit("27です。｜是45。")):
            with self.assertRaises(Refused):
                ask(model,png,"Question",stop)
        def finish_after_cancel(_body,emit,_preview,_stop):
            emit("27です。｜是27。")
            _stop.set()
        with patch.object(model,"stream_with_preview",finish_after_cancel):
            with self.assertRaises(KeyboardInterrupt):
                ask(model,png,"Question",stop)
