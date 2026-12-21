"""Verify #48 offline: privacy after activity reclaim, then lost receipt with privacy reclaim.
Run python -m research.clients.pocket_unified_gate. Uses only a fresh dedicated emulator.
Add --first-story for withdrawal recovery, or --voice-owner for the separate Q33 path.
"""
import argparse,hashlib,json,re,shutil,socket,sqlite3,struct,subprocess,time
from contextlib import closing
from datetime import date,datetime,timedelta
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Condition, Event
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from amadeus import work_inbox
from amadeus.archive import read_file
from amadeus.core import BEIJING,Chat,Store,cli_store
from amadeus.phone import Bridge,Link
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session
from research.clients.p9_private_selection_smoke import SDK,run_linkclean

ROOT=Path(__file__).resolve().parents[2]
HERE=ROOT/'build'/'pocket-private-candidate'
APP='org.amadeus.pocket.privatenext'
ACT=APP+'/org.amadeus.pocket.PocketActivity'
APK=HERE/'Amadeus-Pocket-Private-Recovery-x86_64.apk'
PROBE_PORT='tcp:38194'
SIGNER='93b078c019711991ee0e93882dd76a34c7bcb60306c2ffec8eef34f0a3cec7aa'
PINNED={
    'arm64-v8a': ('ARM64','46f6b3a089be22af7b602fe35d5600444b3a36cd307192a161fa17a4c7fae39f'),
    'x86_64': ('x86_64','d25f931081d6fe0f14e8628777ffe13def5a12cba5c3eba2e97ba62dcd334967')}
DRAFT='PRIVATE-NOT-SENT-RECREATE'
QUESTION='What is 2 plus 3?'
GATES=('联机对话与朗读','连接电脑记忆','改期草稿','导出手机对话')
PROOF={}
ORIGINAL="明天有面试"
CONTROL="经历「灯塔」：完成了蓝色航标的合成验收"


def local_hour(day, hour=15):
    return int(datetime(day.year,day.month,day.day,hour,tzinfo=BEIJING).timestamp())


def recover_story(path, old_at, new_at, log):
    displaced=path.with_suffix(".before-recovery.sqlite")
    assert path.is_file() and not displaced.exists()
    path.rename(displaced)
    with cli_store(path,recover=True) as store:
        store.timeline.build()
        token,checksum,count=store.archive.head()
        assert count>0 and store.archive.verify()==count
        with closing(Store(":memory:").db) as snapshot:
            read_file(snapshot,store.archive.root/(token+".ama"),token,checksum)
            assert {q for q, in snapshot.execute("SELECT question FROM turns")}=={ORIGINAL,CONTROL}
        assert [q for q, in store.db.execute("SELECT question FROM visible_context WHERE provider='mock'")]==[CONTROL]
        assert not store.timeline.find("mock","面试")
        assert not store.memory.agenda("mock",old_at) and not store.memory.agenda("mock",new_at)
        assert not work_inbox.inspect(store,"mock",new_at).enabled
        # A disabled by-default surface cannot prove deletion. Explicitly
        # enable it and check both dates again.
        work_inbox.set_enabled(store,"mock",True)
        for now in old_at,new_at:
            view=work_inbox.inspect(store,"mock",now)
            assert view.enabled and not view.has_item and "静默时段" not in view.reason
    PROOF["firstStory"].update({"preWithdrawalSnapshotHeldOriginal":True,"recoveryReplayedDeltas":count,
        "removedSourcesAbsentAfterRecovery":True,"unrelatedControlRetained":True})
    log("Recovered into an empty path from the pre-edit Windows DPAPI snapshot and later deltas; withdrawn agenda/source absent, unrelated control retained.")


def pocket_controls(device, package=APP):
    def ui():
        name='/data/local/tmp/full-pocket-private.xml'
        device('shell','uiautomator','dump',name,timeout=25)
        return [n.attrib for n in ET.fromstring(device('shell','cat',name)).iter('node') if n.get('package')==package]

    def wait(f,why,seconds=38):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            try:
                result=f()
                if result: return result
            except (AssertionError,ET.ParseError):
                pass
            time.sleep(.35)
        raise AssertionError(why)

    def see(goal,why,secs=38):
        def next_screen():
            page=ui()
            return page if goal(page) else None
        return wait(next_screen,why,secs)

    def all_text(nodes): return '\n'.join(n.get('text','') for n in nodes)

    def visible(nodes,label,enabled=True):
        return [n for n in nodes if n.get('text')==label and (n.get('enabled')=='true')==enabled]

    def point(n):
        x,y,r,b=map(int,re.findall(r'\d+',n['bounds']))
        device('shell','input','tap',str((x+r)//2),str((y+b)//2))

    def tap(label,nodes=None):
        if nodes is None: nodes=see(lambda a:visible(a,label),'missing enabled '+label)
        rows=visible(nodes,label)
        assert len(rows)==1,label
        point(rows[0])

    def enter(command,expected):
        page=see(lambda ns:any(n.get('class')=='android.widget.EditText' and n.get('enabled')=='true' for n in ns),
                 'input unavailable')
        point(next(n for n in page if n.get('class')=='android.widget.EditText' and n.get('enabled')=='true'))
        device('shell','input','text',command)
        if 'mInputShown=true' in device('shell','dumpsys','input_method'):
            device('shell','input','keyevent','KEYCODE_BACK')
        see(lambda p:any(n.get('class')=='android.widget.EditText' and n.get('text')==expected for n in p),
            'draft missing from input')

    return wait,see,all_text,visible,point,tap,enter


def scenario(device,log,root,*,story_clock=None):
    assert not device('reverse','--list').strip()
    assert "default" not in device("shell","ip","route","show")
    assert not device('shell','pm','list','packages','org.amadeus.pocket').strip()
    assert 'Success' in device('install',str(APK),timeout=150)
    assert device('shell','pm','list','packages','org.amadeus.pocket').strip()=='package:'+APP
    state=device('shell','dumpsys','package',APP)
    assert 'versionCode=2' in state and 'versionName=0.2-private-recovery-next' in state

    wait,see,all_text,visible,point,tap,enter=pocket_controls(device)

    def start(fresh):
        s=device('shell','am','start','-W','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER',
            '-f','0x10008000' if fresh else '0x10200000','-n',ACT)
        assert 'Status: ok' in s

    def pid():
        try: s=device('shell','pidof',APP).strip()
        except AssertionError: return ''
        return s if re.fullmatch('[0-9]+',s) else ''

    def task():
        shown=device('shell','dumpsys','activity','activities')
        ids=set()
        for line in shown.splitlines():
            if APP+'/' in line and 'ActivityRecord{' in line:
                m=re.search(r'\bt(\d+)[}\s]',line)
                if m: ids.add(int(m[1]))
        return ids.pop() if len(ids)==1 else None

    def identity():
        # Android's activity server record belongs to the task, not the Linux PID.
        # Keep tokens only, never dump full system state or visible content to logs.
        raw=device('shell','dumpsys','activity','activities')
        pairs=set()
        for line in raw.splitlines():
            if ACT not in line: continue
            m=re.search(r'ActivityRecord[{]([A-Fa-f0-9]+) [^}]*? t([0-9]+)[}\s]',line)
            if m: pairs.add(m.groups())
        return pairs.pop() if len(pairs)==1 else None

    def labels(page):
        # Only named controls/booleans from this synthetic package, no raw text.
        return {'private':bool(visible(page,'返回普通')),'ordinary':bool(visible(page,'私密')),
                'draftActionEnabled':bool(visible(page,'改期草稿')),'packageNodeCount':len(page)}

    def reply_present(page):
        texts=[n.get('text','') for n in page if n.get('class')=='android.widget.TextView']
        if not any(QUESTION in t for t in texts) or 'Amadeus' not in texts: return False
        pos=texts.index('Amadeus')
        return pos+1<len(texts) and bool(texts[pos+1].strip()) and len(visible(page,'发送'))==1

    def private_view(page):
        assert len(visible(page,'返回普通'))==1 and '私密 · ' in all_text(page)
        assert all(len(visible(page,gate,False))==1 for gate in GATES)
        assert not any(QUESTION in n.get('text','') for n in page)

    start(True)
    pre_pid=wait(pid,'starting full candidate did not yield PID')
    pre_tid=wait(task,'starting full candidate did not yield a unique task ID')
    start_screen=see(lambda p:len(visible(p,'发送'))==1 and '今天想聊点什么' in all_text(p),
        'built-in local model did not become ready',125)
    assert all(len(visible(start_screen,x))==1 for x in ('联机对话与朗读','连接电脑记忆','改期草稿'))
    enter('What%sis%s2%splus%s3?',QUESTION)
    tap('发送')
    see(reply_present,'no completed local model answer',180)
    log('Complete candidate: original entry points present; one ordinary synthetic turn completed on embedded Qwen with no bridge or guest route.')

    tap('私密')
    private_view(see(lambda p:len(visible(p,'返回普通'))==1,'cannot enter private'))
    enter(DRAFT,DRAFT)
    device('shell','input','keyevent','KEYCODE_HOME')
    # Use Android's own background task snapshot before asking Activity Manager
    # to kill this one cached process. No force-stop, task removal or activity injection.
    time.sleep(2)
    def kill_background():
        if not pid(): return True
        device('shell','am','kill',APP)
        return not pid()
    wait(kill_background,'Android did not kill the background process',32)
    start(False)
    post_pid=wait(pid,'restored candidate did not yield PID')
    post_tid=wait(task,'restored candidate did not yield task ID')
    assert post_pid!=pre_pid and post_tid==pre_tid
    after=see(lambda p:len(visible(p,'返回普通'))==1 and "私密 · " in all_text(p),'new process did not restore the private shell')
    private_view(after)
    assert DRAFT not in all_text(after) and QUESTION not in all_text(after)
    assert all(n.get('text','') in ('','在手机上提问') for n in after if n.get('class')=='android.widget.EditText')
    log('Complete candidate: changed PID, same Android task; private status kept, ordinary history and private draft hidden, connect/export gates disabled.')

    tap('返回普通',after)
    returned=see(reply_present,'ordinary history disappeared after explicit return')
    assert DRAFT not in all_text(returned)
    assert all(len(visible(returned,x))==1 for x in GATES)
    assert not device('reverse','--list').strip()
    assert "default" not in device("shell","ip","route","show")
    log('Only explicit return reopened the preserved ordinary conversation and the original connected entry points.')
    PROOF.update({'pidChanged':True,'sameTaskId':True,'modeAfterRecreation':'private','ordinaryHistoryVisibleWhilePrivate':False,
                 'unsentDraftRestored':False,'ordinaryHistoryAfterExplicitReturn':True,
                 'syntheticLocalInferenceTurns':1,'portReverseConfigured':False,'trueJournalReadsInstrumented':False})


    # Keep this installation. Clear the synthetic ordinary turn before Windows sync.
    tap('清空');tap('删除',see(lambda ns:visible(ns,'删除'),'clear confirmation'))
    see(lambda ns:'今天想聊点什么' in all_text(ns) and QUESTION not in all_text(ns),'did not clear local sample')
    def restart():
        device('shell','am','force-stop',APP)
        # A user's cold entry has MAIN/LAUNCHER. A bare start -n can create a
        # different activity record in the same task on subsequent launcher entry.
        start(True)
        screen('连接电脑记忆')
    def screen(label,seconds=40):
        return see(lambda ns:label in all_text(ns),'missing control: '+label,seconds)
    with TemporaryDirectory(dir=HERE,prefix="usb-synthetic-ledger-") as tmp:
        path=Path(tmp)/"usb.sqlite"
        speaker=Speaker(lambda *_:None)
        session=Session(path,Mock(0))
        def no_voice(): raise AssertionError("No voice can be used in recovery test")
        link=Link(session,speaker,voice=no_voice); session.link=link

        def ready():
            data={}
            while True:
                k,v=session.events.get(timeout=15)
                if k in ("fatal","error"):
                    raise AssertionError("Synthetic session command was not applied")
                data[k]=v
                if k=="ready": return data

        def do(op, value=None):
            session.request(op,value)
            return ready()

        def state():
            conn=sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)
            try:
                plans=conn.execute("SELECT x.due FROM facts f JOIN extraction x USING(revision) "
                    "WHERE f.scope='mock' AND f.name='面试' ORDER BY f.revision DESC").fetchall()
                writes=conn.execute("SELECT COUNT(*) FROM turns WHERE id LIKE 'pocket-plan-%' AND status='done'").fetchone()[0]
                return tuple(d for d, in plans),writes
            finally: conn.close()

        bridge=None;bound=False
        lost=Event(); permit=Event(); confirmed=Event()
        trace=[]
        normal=link.handle
        def deny_external_fixtures(request):
            code,op,version,key,body=request.decode().split("\t",4)
            # The sole transport is the authentic stock Pocket route/frames in a
            # closed test fixture. No voice, file, cloud or third-party actions.
            assert op in {"pocket_view","pocket_cache","pocket_check","pocket_result","pocket_history","pocket_plan"},op
            assert op!="pocket_history" or json.loads(body)["rows"]==[]
            value=normal(request)
            status=value[0].split(b"\t",1)[0].decode()
            trace.append((op,status))
            if status=="applied" and not lost.is_set():
                lost.set()
                # Stock Handler catches EOFError and closes this real request
                # without writing any reply bytes; the backend transaction is done.
                raise EOFError
            if status=="confirmed":
                if not permit.is_set(): raise EOFError
                confirmed.set()
            return value

        def reverse(on):
            nonlocal bound
            if on:
                assert not bound
                device("reverse","--no-rebind",PROBE_PORT,f"tcp:{bridge.server_address[1]}")
                bound=True
            elif bound:
                device("reverse","--remove",PROBE_PORT)
                bound=False

        def pair():
            tap("连接电脑记忆")
            page=screen("取消")
            points=[n for n in page if n.get("class")=="android.widget.EditText" and n.get("password")=="true"]
            assert len(points)==1
            point(points[0])
            device("shell","input","text",access)
            if "mInputShown=true" in device("shell","dumpsys","input_method"):
                device("shell","input","keyevent","KEYCODE_BACK")
            tap("连接",screen("取消"))

        try:
            ready()
            if story_clock is None:
                do("maintenance","BACKUP")
                do("send",ORIGINAL)
            else:
                do("send",ORIGINAL)
                do("send",CONTROL)
                assert "maintained" in do("maintenance","BACKUP")
                story_clock[0]=local_hour(date(2026,12,17),17)
            item,=do("agenda")["agenda"][0]
            original=item.due
            due=(date.fromisoformat(original)+timedelta(days=5 if story_clock is None else 3)).isoformat()
            assert state()==((original,),0)
            if story_clock is not None:
                assert (original,due)==("2026-12-18","2026-12-21")
                old_at,new_at=(local_hour(date.fromisoformat(day)) for day in (original,due))
                assert all(8<=datetime.fromtimestamp(stamp).hour<22 for stamp in (old_at,new_at,story_clock[0]))
                old_view=do("work_enable",True)["work_inbox"][0]
                assert old_view.enabled and old_view.agenda and old_view.agenda.due==original
                assert ORIGINAL in do("work_source",old_view.token)["work_source"]
                PROOF["firstStory"]={"originalVisibleBeforeMobileEdit":True}
                log("Desktop Work suggestion initially exposes the original synthetic Friday and its source.")
            access=link.authorize_pocket()
            assert isinstance(access,str) and re.fullmatch("[a-f0-9]{16}",access)
            session.request("link")
            link.handle=deny_external_fixtures
            bridge=Bridge(link,0)
            assert bridge.server_address[0]=="127.0.0.1" and bridge.server_address[1]!=38194
            restart()
            reverse(True)
            pair()
            screen("电脑近期安排")
            tap("改期草稿")
            tap("面试 · "+original,screen("选一项安排留作草稿"))
            tap("保存草稿")
            tap("知道了",screen("草稿已加密保存"))
            tap("断开电脑记忆")
            reverse(False)
            assert not device("reverse","--list").strip()
            tap("改期草稿"); tap("修改日期和原因")
            row=next(n for n in screen("保存草稿") if n.get("class")=="android.widget.EditText" and n.get("text")==original)
            point(row);device("shell","input","keyevent","123",*(["67"]*10))
            device("shell","input","text",due)
            tap("保存草稿")
            tap("知道了",screen("草稿已加密保存"))
            assert state()==((original,),0)
            log("Real Pocket draft picked, edited offline; Windows retained original and no planned write")

            reverse(True)
            pair()
            screen("草稿来源有效")
            tap("改期草稿")
            tap("核对并提交")
            tap("确认提交",screen("确认更改电脑安排"))
            assert lost.wait(18),"No applied receipt to drop"
            reverse(False)
            assert state()==((due,original),1)
            first=[r for r in trace if r[0]=="pocket_plan"]
            assert len(first)==1
            log("Windows applied once; normal bridge closed request before sending the actual applied receipt")

            restart()
            tap("改期草稿")
            panel=screen("结果未知")
            text="\n".join(n.get("text","") for n in panel)
            assert all(v in text for v in (original,due,"手机不会自动重发"))
            assert "核对并提交" not in text and "修改日期和原因" not in text
            tap("关闭",panel)
            n=len(trace)
            reverse(True)
            time.sleep(2)
            assert len(trace)==n,"Restored cable without user consent transmitted frames"
            assert state()==((due,original),1)
            log("Cold relaunch displays unknown receipt; restoring ADB mapping alone sent zero frames")

            # No explicit re-pair yet even though the transport is available.
            tap('私密');private_view(screen('返回普通'));enter(DRAFT,DRAFT)
            old_pid=wait(pid,'no PID before reclaim with pending receipt')
            old_tid=wait(task,'no unique task before reclaim with pending receipt')
            old_id=wait(identity,'no unique activity record before pending reclaim')
            device('shell','input','keyevent','KEYCODE_HOME')
            time.sleep(2);wait(kill_background,'could not reclaim with pending receipt',32)
            start(False)
            assert old_pid!=wait(pid,'no PID after pending reclaim') and old_tid==wait(task,'incorrect task')
            new_id=wait(identity,'no unique activity record after pending reclaim')
            pane=see(lambda ns:visible(ns,'返回普通') or visible(ns,'私密'),'neither ordinary nor private controls after reclaim')
            observed=labels(pane)
            log('Reclaim diagnostics: ' + json.dumps({'pidChanged':True,'taskIdSame':True,'recordSame':old_id==new_id,
                'modeLabels':observed},ensure_ascii=True))
            assert old_id==new_id,'Android started a fresh activity record in the retained task'
            private_view(pane)
            assert DRAFT not in all_text(pane) and len(trace)==n
            tap('返回普通',pane);tap('改期草稿')
            verify=all_text(screen('结果未知'))
            assert original in verify and due in verify and '核对并提交' not in verify and '修改日期和原因' not in verify
            tap('关闭')
            assert len(trace)==n and state()==((due,original),1)
            log('Same task reclaimed with pending receipt: new PID, still private, no automatic frames, original and new dates preserved.')
            PROOF.update({'sameTaskPrivateDuringUnknown':True,'noNewFramesWhileUnknownPrivate':True})

            permit.set()
            pair()
            screen("电脑已确认上次改期，已清除本机草稿")
            assert confirmed.is_set()
            assert state()==((due,original),1) and len([r for r in trace if r[0]=="pocket_plan"])==1
            tap("改期草稿")
            show=screen("选一项安排留作草稿")
            assert all(node.get("text")!="删除草稿" for node in show)
            tap("取消",show)
            reverse(False)
            restart(); tap("改期草稿")
            show=screen("先连接电脑")
            assert all(node.get("text")!="删除草稿" for node in show)
            assert not device("reverse","--list").strip() and "default" not in device("shell","ip","route","show")
            assert state()==((due,original),1)
            PROOF.update({'receiptDroppedAfterCommit':True,'confirmedExplicitly':True,'finalCommittedWrites':state()[1],
                          'planRequests':len([pair for pair in trace if pair[0]=='pocket_plan']),'finalDateRevisions':len(state()[0])})
            log("Manual pairing authenticated and rechecked; old draft gone after another cold start; one write, exact two revisions")
            if story_clock is not None:
                story_clock[0]=old_at
                after_old=do("work_peek")["work_inbox"][0]
                assert after_old.enabled and not after_old.has_item and not after_old.holds
                assert "静默时段" not in after_old.reason
                story_clock[0]=new_at
                after_new=do("work_peek")["work_inbox"][0]
                assert after_new.agenda and after_new.agenda.due==due
                assert after_new.source_ids!=old_view.source_ids
                assert "手机离线改期" in do("work_source",after_new.token)["work_source"]
                PROOF["firstStory"].update({"oldDateQuiet":True,"newDateHasMobileSource":True})
                log("Friday stays quiet; Monday's Windows Work suggestion asks about the new date with the real mobile edit as source.")
                tap("知道了",show)
                reverse(True)
                pair()
                see(lambda page: "电脑近期安排" in all_text(page) and due+"  面试" in all_text(page),
                    "fresh paired phone did not see revised plan")
                assert "memory" in do("forget","面试")
                assert not state()[0] and not do("work_peek")["work_inbox"][0].has_item
                restart()
                pair()
                page=see(lambda ns: "电脑近期安排 · 北京时间\n暂无" in all_text(ns),
                         "fresh paired phone did not read the empty withdrawn projection")
                assert "面试" not in all_text(page)
                assert "maintained" in do("maintenance","verify")
                PROOF["firstStory"].update({"withdrawnFromWindowsWork":True,"freshPhoneReadAfterWithdrawal":True})
                log("After desktop withdrawal, an explicit fresh Pocket connect reads an empty agenda; no notification or voice action was scheduled.")
        finally:
            try:
                reverse(False)
            finally:
                if bridge is not None: bridge.close()
                session.request("exit")
                session.worker.join(8)
                speaker.close()
                assert not session.worker.is_alive()
        if story_clock is not None:
            recover_story(path,old_at,new_at,log)




class VoiceTimeline:
    """Monotonic, redacted snapshots from the fixture's actual Link boundary."""

    def __init__(self):
        self.condition = Condition()
        self.started = time.monotonic_ns()
        self.rows = []

    def mark(self, name, number=0):
        with self.condition:
            self.rows.append((time.monotonic_ns() - self.started, name, number))
            self.condition.notify_all()

    def snapshot(self):
        with self.condition:
            return [{"offsetMs": round(t / 1_000_000, 3), "event": name, "sentence": number}
                    for t, name, number in self.rows]

    def require(self, name, number=0, *, seconds):
        with self.condition:
            found = self.condition.wait_for(
                lambda: any((kind, index) == (name, number) for _, kind, index in self.rows), seconds)
        if not found:
            raise AssertionError(f"Windows Link did not observe {name}({number}) within {seconds} seconds")

    def order(self, *expected):
        with self.condition:
            events = iter((name, n) for _, name, n in self.rows)
            for item in expected:
                if not any(row == item for row in events):
                    raise AssertionError(f"Missing ordered voice event {item}")

def voice_owner(device, log, root, *, reuse_install=False, event_first=False):
    """Use real internal LinkActivity and software AudioTrack, never host audio output."""
    import numpy as np

    lines=("朝ですね。","窓を開けましょう。","紙飛行機を遠くまで飛ばしてみましょう。")
    bilingual="\n".join(a+"｜"+b for a,b in zip(lines,("早上了。","打开窗吧。","试试让纸飞机飞得远一点吧。")))
    quote="合成接续测试"
    route=PROBE_PORT
    assert not device("reverse","--list").strip() and "default" not in device("shell","ip","route","show")
    if not reuse_install:
        assert not device("shell","pm","list","packages","org.amadeus.pocket").strip()
        assert "Success" in device("install",str(APK),timeout=150)
    assert device("shell","pm","list","packages","org.amadeus.pocket").strip()=="package:"+APP
    wait,see,all_text,visible,point,tap,_=pocket_controls(device)

    def page(label,timeout=40):
        return see(lambda p:label in all_text(p), "missing Link surface: "+label,timeout)

    def launcher():
        call=device("shell","am","start","-W","-a","android.intent.action.MAIN","-c","android.intent.category.LAUNCHER",
                    "-f","0x10200000","-n",ACT)
        assert "Status: ok" in call
        foreground=see(lambda p:visible(p,"联机对话与朗读") or "电脑端 16 位连接码" in all_text(p),"missing Pocket launch surface")
        if visible(foreground,"联机对话与朗读"):
            tap("联机对话与朗读",foreground)
        return page("电脑端 16 位连接码")

    def bind(on):
        if on:
            assert not device("reverse","--list").strip()
            device("reverse","--no-rebind",route,f"tcp:{bridge.server_address[1]}")
        else:
            device("reverse","--remove",route)
            assert not device("reverse","--list").strip()

    def pair(code):
        first=page("电脑端 16 位连接码")
        fields=[n for n in first if n.get("class")=="android.widget.EditText" and n.get("password")=="true"]
        assert len(fields)==1
        point(fields[0])
        device("shell","input","text",code)
        if not event_first and "mInputShown=true" in device("shell","dumpsys","input_method"):
            device("shell","input","keyevent","KEYCODE_BACK")
        tap("连接")
        return page("已同步")

    class FixtureVoice:
        rate=44100
        def generate(self,line):
            n=lines.index(line)
            # First/last are long enough to observe interrupted Android output.
            # Distinct sample magnitude is a test marker, not an audible quality test.
            return np.full(self.rate*(12,2,12)[n],(n+1)*.01,dtype=np.float32)

    pc_started=[]
    pc_live=Event()
    second_entered=Event()
    pc_stopped=Event()
    overlap=Event()
    traces=[]
    timeline=VoiceTimeline() if event_first else None
    bridge=None
    bound=False
    started=time.monotonic()
    with TemporaryDirectory(dir=root,prefix="voice-ledger-") as tmp:
        provider=Mock(0)
        provider.stream=lambda _messages,emit:emit(bilingual)
        session=Session(Path(tmp)/"voice.sqlite",provider)

        def sink(samples,rate,stop):
            assert len(samples)>0 and rate==44100
            index=round(float(samples[0])*100)
            pc_live.set()
            try:
                if not link.outputs.pc_active:
                    overlap.set()
                pc_started.append(index)
                if timeline:
                    timeline.mark("pc-sink-enter",index)
                if index==2:
                    second_entered.set()
                    assert stop.wait(40),"PC output must be explicitly stopped"
                    pc_stopped.set()
            finally:
                pc_live.clear()
                if timeline:
                    timeline.mark("pc-sink-exit",index)

        speaker=Speaker(lambda *_:None,FixtureVoice,sink)
        link=Link(session,speaker,voice=FixtureVoice)
        session.link=link
        normal=link.handle

        def watch(frame):
            _,op,lease,number,payload=frame.decode().split("\t",4)
            assert op in {"sync","agenda","take_next","next_audio","beat","drain","release"},op
            assert not payload
            message,pcm=normal(frame)
            state,version,text=message.decode().split("\t",2)
            if op in {"take_next","next_audio","drain","release"}:
                traces.append((op,lease,number,state,version,text))
            if op=="next_audio" and state=="audio" and (pc_live.is_set() or link.outputs.pc_active):
                overlap.set()
            if timeline:
                event = {
                    ("take_next", "ok"): "phone-granted",
                    ("next_audio", "audio"): "phone-frame",
                    ("drain", "next"): "phone-drained",
                    ("release", "ok"): "phone-released",
                    ("sync", "locked"): "phone-private-view-locked",
                }.get((op,state))
                if event:
                    index = text if op == "take_next" else number
                    timeline.mark(event,int(index) if index.isdigit() else 0)
            return message,pcm

        def ready(op=None,value=None):
            if op is not None:
                session.request(op,value)
            while True:
                k,v=session.events.get(timeout=12)
                assert k not in ("fatal","error","phone_error"),k
                if k=="ready":
                    return v

        def stale(op,epoch,index=""):
            payload=f"{link.code}\t{op}\t{epoch}\t{index}\t".encode()
            with socket.create_connection(bridge.server_address,timeout=5) as sock, sock.makefile("rb") as r:
                sock.sendall(struct.pack(">I",len(payload))+payload)
                length=int.from_bytes(r.read(4),"big")
                assert 0<length<1000
                message=r.read(length)
                size=int.from_bytes(r.read(4),"big")
                assert size==0
            return message.split(b"\t",1)[0]

        def wait_release(epoch):
            wait(lambda:any(row[:4]==("release",str(epoch),"","ok") for row in traces),
                 "Android did not release the playing lease",10)

        def begin_remote(n):
            tap("接续朗读")
            page(f"接续朗读 · 第 {n} 句")
            epoch=link.remote_epoch
            assert epoch and not link.outputs.pc_active and link.issued==(epoch,str(n))
            return epoch

        try:
            ready()
            link.handle=watch
            bridge=Bridge(link,0)
            assert bridge.server_address[0]=="127.0.0.1" and bridge.server_address[1]!=38194
            launcher()
            bind(True)
            bound=True
            ticket=link.cancel_pc(starting=True)
            ready("send",quote+"甲")
            assert link.blocks==lines
            paired=pair(link.code)
            for i,line in enumerate(lines,1):
                assert link.outputs.submit(ticket,i,line)
            assert second_entered.wait(8) and speaker.drained_for(ticket)=={1}
            # Android receives 2, really drains it through software AudioTrack,
            # and begins 3 before the PC asks to take the lease back.
            if timeline:
                assert visible(paired,"接续朗读")
                assert not any(row[0]=="take_next" for row in traces)
                timeline.mark("phone-ui-tap")
                tap("接续朗读",paired)
                timeline.require("phone-granted",2,seconds=12)
                timeline.require("phone-drained",2,seconds=15)
                timeline.require("phone-frame",3,seconds=12)
            else:
                tap("接续朗读")
                page("接续朗读 · 第 3 句")
            remote=link.remote_epoch
            assert remote and pc_stopped.is_set() and ticket.is_set() and link.cursor==2
            assert ("take_next",str(link.version),"","ok",str(remote),"2") in traces
            assert any(row[:4]==("drain",str(remote),"2","next") for row in traces)
            assert not link.outputs.pc_active and not pc_live.is_set() and pc_started==[1,2]
            assert link.resume_pc()[0] is None and not link.outputs.submit(ticket,2,lines[1])
            with link.lock,link.outputs.lock:
                if timeline:
                    timeline.mark("pc-return-request")
                claim=link.request_return()
                assert claim is not None and link.poll_return(claim) is None
            if timeline:
                timeline.require("phone-released",seconds=10)
            else:
                wait_release(remote)
            assert stale("drain",remote,"3")==b"stale" and stale("next_audio",remote,"3")==b"stale"
            assert link.cursor==2
            resumed,label=link.poll_return(claim)
            assert resumed is not None and label.endswith("3 / 3 句")
            wait(lambda:speaker.drained_for(resumed)=={3},"PC did not finish only the interrupted third line",8)
            assert not link.outputs.submit(ticket,2,lines[1]) and link.poll_return(claim)[0] is None
            assert link.resume_pc()[0] is None and link.cursor==3 and pc_started==[1,2,3] and not overlap.is_set()
            if timeline:
                timeline.order(("pc-sink-enter",1),("pc-sink-enter",2),("phone-ui-tap",0),
                               ("pc-sink-exit",2),("phone-granted",2),("phone-frame",2),
                               ("phone-drained",2),("phone-frame",3),("pc-return-request",0),
                               ("phone-released",0),("pc-sink-enter",3),("pc-sink-exit",3))
                assert sum(row["event"]=="phone-granted" for row in timeline.snapshot())==1
                ready("private")
                timeline.require("phone-private-view-locked",seconds=10)
                cleared=page("电脑已暂停共享")
                assert quote not in all_text(cleared) and visible(cleared,"停止",False)
                assert not link.blocks and link.resume_pc()[0] is None
                PROOF["voiceOwner"]={"pcDrained":[1,3],"phoneDrained":[2],"phoneThirdFrameServed":True,
                    "phoneUiTakeover":True,"noOverlapObserved":True,"lateLeaseAndLocalTicketRejected":True,
                    "desktopPrivateClearsFinalView":True,"physicalAudio":False,"timeline":timeline.snapshot()}
                log("Event evidence: PC 1, Android drained 2, PC only resumes 3. Last private view cleared.")
                return
            log("PC drained 1 and stopped 2; Pocket internal LinkActivity drained 2 and started 3; PC reclaimed only 3. Stale lease and local ticket did not advance or play.")

            ready("send",quote+"乙")
            page(quote+"乙")
            remote=begin_remote(1)
            device("shell","input","keyevent","KEYCODE_HOME")
            if timeline:
                timeline.require("phone-released",seconds=10)
            else:
                wait_release(remote)
            assert link.cursor==0 and stale("drain",remote,"1")==b"stale"
            home=launcher()
            assert quote not in all_text(home) and visible(home,"停止",False)
            log("Android background explicitly released its lease, returned disconnected and cleared shared text; unfinished line was not counted.")

            pair(link.code)
            remote=begin_remote(1)
            bind(False)
            bound=False
            disconnected=page("连接中断")
            assert quote not in all_text(disconnected) and visible(disconnected,"停止",False)
            wait(lambda: link.outputs.pc_active,"PC did not regain an expired disconnected lease",8)
            assert link.cursor==0
            bind(True)
            bound=True
            takes=sum(row[0]=="take_next" for row in traces)
            time.sleep(1.3)
            assert sum(row[0]=="take_next" for row in traces)==takes and link.cursor==0
            pair(link.code)
            assert sum(row[0]=="take_next" for row in traces)==takes
            log("Dropped the isolated reverse route; Android cleared the shared view and stopped. Transport and pairing recovery did not auto-play.")

            remote=begin_remote(1)
            ready("private")
            cleared=page("电脑已暂停共享")
            assert quote not in all_text(cleared) and visible(cleared,"停止",False)
            assert stale("drain",remote,"1")==b"locked" and not link.blocks and link.resume_pc()[0] is None
            assert pc_started==[1,2,3] and not overlap.is_set()
            PROOF["voiceOwner"]={"pcDrained":[1,3],"phoneDrained":[2],"pcInterrupted":[2],"phoneInterrupted":[3],
                "noOverlapObserved":True,"lateLeaseAndLocalTicketRejected":True,"backgroundRelease":True,
                "disconnectAndNoAutomaticReplay":True,"desktopPrivateStopsAndClears":True,
                "physicalAudio":False,"deviceLockScreenTested":False,"elapsedSeconds":round(time.monotonic()-started,1)}
            log("Desktop privacy stopped playback, cleared shared text, and denied a stale frame; no hardware acoustics measured.")
        finally:
            if timeline:
                log("Voice event timeline: "+json.dumps(timeline.snapshot(),ensure_ascii=True))
            try:
                if bound:
                    bind(False)
            finally:
                if bridge is not None:
                    bridge.close()
                session.request("exit")
                session.worker.join(8)
                speaker.close()
                assert not session.worker.is_alive()


def static():
    bt=SDK/'build-tools'/'36.0.0';java=shutil.which('java')
    if not java: raise RuntimeError('java required to verify APK signatures')
    def run(*args):
        return subprocess.run([str(x) for x in args],capture_output=True,text=True,encoding='utf-8',errors='replace',
            check=True,timeout=120,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).stdout
    records={}
    for abi,(slug,digest) in PINNED.items():
        f=HERE/f'Amadeus-Pocket-Private-Recovery-{slug}.apk'
        with f.open('rb') as stream: assert hashlib.file_digest(stream,'sha256').hexdigest()==digest
        out=run(java,'-jar',bt/'lib/apksigner.jar','verify','--verbose','--print-certs',f)
        assert 'Verified using v2 scheme (APK Signature Scheme v2): true' in out
        assert 'Number of signers: 1' in out and ('Signer #1 certificate SHA-256 digest: '+SIGNER) in out
        manifest=run(bt/'aapt2.exe','dump','badging',f)
        assert f"package: name='{APP}' versionCode='2' versionName='0.2-private-recovery-next'" in manifest
        assert "launchable-activity: name='org.amadeus.pocket.PocketActivity'" in manifest
        assert any(x in manifest for x in ("minSdkVersion:'30'","sdkVersion:'30'")) and "targetSdkVersion:'36'" in manifest
        assert [s for s in manifest.splitlines() if s.startswith('uses-permission')]==["uses-permission: name='android.permission.INTERNET'"]
        with ZipFile(f) as z:
            libs=[s for s in z.namelist() if s.startswith('lib/')]
            assert len(libs)==4 and all(s.startswith('lib/'+abi+'/') and s.endswith('.so') for s in libs)
            dex=hashlib.sha256(z.read('classes.dex')).hexdigest()
            assert dex=='c36a418c7742e196cf894de3bdc5d6dbf61f2c2056773de378ddae5c4a85e02a'
        run(bt/'zipalign.exe','-c','-P','16','4',f)
        records[abi]={'bytes':f.stat().st_size,'sha256':digest,'v2cert':SIGNER,'package':APP,'versionCode':2,'minApi':30}
    return records

def installed_pair_story():
    """Both scenarios use one audited installation in one disposable AVD."""
    clock=[local_hour(date(2026,12,17))]
    def synthetic_chat(*args,**kwargs):
        return Chat(*args,**kwargs,clock=lambda:clock[0])
    def both(device,log,root):
        with patch("amadeus.session.Chat",new=synthetic_chat):
            scenario(device,log,root,story_clock=clock)
        assert not device("reverse","--list").strip()
        log("Retaining the same frozen APK installation; starting a distinct isolated voice ledger.")
        device("shell","am","force-stop",APP)
        voice_owner(device,log,root,reuse_install=True)
    run_linkclean(5246,5644,both)
    return PROOF


if __name__=='__main__':
    if not __debug__: raise RuntimeError('assertions required')
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument("--first-story",action="store_true")
    modes.add_argument("--voice-owner",action="store_true")
    args=parser.parse_args()
    records=static()
    print('Both frozen APKs pass file digest, v2 signer, DEX, exact ABI, manifest and 16-KiB alignment.',flush=True)
    if args.first_story:
        clock=[local_hour(date(2026,12,17))]
        # Only this isolated Session constructor receives the simulated dates.
        def synthetic_chat(*args,**kwargs):
            return Chat(*args,**kwargs,clock=lambda:clock[0])
        with patch("amadeus.session.Chat",new=synthetic_chat):
            run_linkclean(5242,5636,partial(scenario,story_clock=clock))
    elif args.voice_owner:
        run_linkclean(5243,5638,voice_owner)
    else:
        run_linkclean(5241,5634,scenario)
    print(json.dumps({'apk':records,'observed':PROOF,'physicalPhone':False,
        'voiceHandoffTested':args.voice_owner,'computerOffNetworkTested':False,'productionReady':False},ensure_ascii=True),flush=True)
    print('POCKET UNIFIED CANDIDATE PASS after cleanup.',flush=True)
