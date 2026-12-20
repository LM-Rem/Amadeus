"""Independent review cases, synthetic in-memory Chat with no live provider."""
import unittest

from amadeus import core
from amadeus.providers import Mock
from research.memory.date_audit import CLOCK


class Probe(Mock):
    def __init__(self):
        super().__init__(0)
        self.prepared = 0

    def prepare(self, messages):
        self.prepared += 1
        return super().prepare(messages)


class Review(unittest.TestCase):
    def setUp(self):
        self.db = core.Store(":memory:")
        self.addCleanup(self.db.db.close)
        self.provider = Probe()
        self.chat = core.Chat(self.db,self.provider,"zh",lambda:CLOCK)

    def say(self, q):
        out = []
        self.assertEqual(self.chat.send(q,out.append), "done")
        return "".join(out)

    def seed(self, label="浅野", kind="会议", day="2031-05-13"):
        self.say(f"{day}有「{label}」{kind}")
        self.assertIsNotNone(self.chat.saved)
        self.assertEqual(self.chat.saved[1].due, day)
        return self.db.memory.versions("mock",self.chat.saved[1].key)[0].revision

    def check(self, q, expected, dates=(), excluded=(), refs=()):
        out = self.say(q)
        self.assertIn(expected,out)
        for d in dates: self.assertIn(d,out)
        for d in excluded: self.assertNotIn(d,out)
        key=self.db.db.execute("SELECT id FROM turns WHERE question=? AND provider='mock' ORDER BY seq DESC LIMIT 1",(q,)).fetchone()
        self.assertEqual({r for r,_ in self.db.memory.dependencies(key[0])},set(refs))

    def test_general_format_request_goes_to_conversation(self):
        self.seed()
        count=self.provider.prepared
        self.say("我最初用月/日，现在改用年-月-日，帮我比较两种日期格式。")
        self.assertGreater(self.provider.prepared,count)

    def test_absent_kind_cannot_borrow_known_name(self):
        self.seed()
        self.check("「浅野」考试是几号？是哪条消息提到的？","没有可核实",excluded=("2031",))

    def test_one_known_one_unknown(self):
        self.seed()
        self.check("「浅野」和「森溪」约在哪天？能指出是哪条消息吗？","请指定一项",excluded=("2031",))

    def test_requested_two_kinds_one_exists(self):
        self.seed()
        self.check("如果有记录，「浅野」会议和考试各是几号？没有记录不要猜。","请指定一项",excluded=("2031",))

    def test_same_label_disambiguated_by_kind(self):
        a=self.seed(kind="会议")
        b=self.seed(kind="考试",day="2031-05-24")
        self.check("「浅野」会议是哪天？哪条消息提到的？","依据是消息",dates=("2031-05-13",),excluded=("2031-05-24",),refs=(a,))
        self.chat.lang="ja"
        self.check("「浅野」の試験は何日？どの発言が根拠？","根拠は発言",dates=("2031-05-24",),excluded=("2031-05-13",),refs=(b,))

    def test_ambiguous_and_near_prefix(self):
        self.seed(); self.seed(kind="考试",day="2031-05-24")
        self.check("「浅野」约在哪天？能指出是哪条消息吗？","请指定一项",excluded=("2031",))
        self.check("「浅野原」会议约在哪天？能指出是哪条消息吗？","没有可核实",excluded=("2031",))

    def test_unquoted_longer_name_does_not_borrow_shorter(self):
        self.seed()
        self.check("浅野原最初定的日子和现在的日期各是几号？","没有可核实",excluded=("2031",))

    def test_deleted_key_not_replaced_by_sibling_kind(self):
        self.seed(); self.seed(kind="考试",day="2031-05-24")
        self.assertGreater(self.db.memory.forget("mock","考试-浅野"),0)
        self.check("「浅野」考试是几号？是哪条消息提到的？","没有可核实",excluded=("2031",))

    def test_private_does_not_read_public_record(self):
        self.seed(); self.chat.toggle_private()
        out=self.say("「浅野」会议是哪天？哪条消息提到的？")
        self.assertNotIn("2031",out)
        self.assertIn("没有可核实",out)
