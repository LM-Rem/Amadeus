import unittest
from amadeus.speech_resume import Resume


class SpeechResumeTest(unittest.TestCase):
    def test_requires_completed_response_and_same_receipt(self):
        plan = Resume()
        plan.reset(True)
        plan.add(1,"one")
        plan.pause(set())
        self.assertEqual(plan.take(),())
        plan.reset(True)
        plan.add(1,"one")
        plan.add(2,"two")
        plan.finish()
        self.assertEqual(plan.take(),())
        plan.pause({1})
        self.assertEqual(plan.take(),((2,"two"),))
        plan.pause({2})
        self.assertEqual(plan.take(),())
        plan.reset(True)
        plan.add(1,"other")
        plan.finish()
        plan.pause(None)
        self.assertEqual(plan.take(),())

