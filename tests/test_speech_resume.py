import unittest
from amadeus.speech_resume import Resume


class SpeechResumeTest(unittest.TestCase):
    def test_failed_complete_retry_accumulates_only_acknowledged_blocks(self):
        plan=Resume()
        plan.reset(True)
        plan.add(1,"one")
        plan.add(2,"two")
        plan.fail({1})
        self.assertFalse(plan.can_retry())
        plan.add(3,"three")
        plan.finish()
        self.assertTrue(plan.can_retry())
        self.assertEqual(plan.take_retry({1}),((2,"two"),(3,"three")))
        self.assertFalse(plan.can_retry())
        plan.fail({2})
        self.assertEqual(plan.take_retry({2}),((3,"three"),))
        plan.fail(set())
        plan.pause(set())  # Cancel an offered retry without turning it into a pause grant.
        self.assertFalse(plan.can_retry())
        self.assertFalse(plan.paused)
        self.assertEqual(plan.remaining(),())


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

