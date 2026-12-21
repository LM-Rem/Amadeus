"""Windows hidden Tk tests: folder chooser is opt-in, atomic, and sandboxed."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import filedialog,messagebox
import unittest
from unittest.mock import patch

from amadeus import windows_release as release


@unittest.skipUnless(os.name=="nt","Windows native Tk and fixed local storage")
class ModelStorePickerTest(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.install=self.base/"isolated-install"
        self.other=self.base/"unrelated-install"
        self.appdata=self.base/"synthetic-ordinary-data"
        self.appdata.mkdir()
        sandbox=patch.dict(os.environ,{"LOCALAPPDATA":str(self.appdata),"APPDATA":str(self.appdata)})
        sandbox.start()
        self.addCleanup(sandbox.stop)
        self.prior=self.base/"prior-store"
        self.selected=self.base/"picked store 合成"
        self.archive=self.appdata/"Amadeus"/"archive"
        for p in (self.prior,self.selected,self.archive):
            p.mkdir(parents=True)
        self.version="0.1.0-preview.700001"
        self.older="0.1.0-preview.700002"
        self.install_fixture(self.install,self.version,True)
        self.install_fixture(self.install,self.older,False)
        self.install_fixture(self.other,self.version,True)
        release.activate(self.install,self.version)
        release.model_store_setting(self.install,"set",self.prior)
        self.config=self.install/release.MODEL_STORE_CONFIG
        self.saved=self.config.read_bytes()

    def install_fixture(self,root,version,capable):
        """Minimal verified install layout; not a runnable app and no new ZIP."""
        release._owned_root(root,create=True)
        folder=root/"versions"/version
        names=release.REQUIRED|{"amadeus/startup_check.py","amadeus/windows_release.py",
                                "amadeus/windows_release_policy.py"}
        data={name:b"synthetic install manifest fixture\n" for name in names}
        if capable:
            data["amadeus/windows_material.py"]=b"MODEL_STORE_LAUNCH_API = 1\n"
        rows=[]
        for name,raw in data.items():
            p=folder/name
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(raw)
            rows.append({"path":name,"size":len(raw),"sha256":sha256(raw).hexdigest()})
        (folder/release.INDEX).write_text(json.dumps({"schema":1,"version":version,"files":rows}),encoding="utf8")

    def pick(self,path,confirm):
        with ExitStack() as stack:
            dialogs=stack.enter_context(patch.object(filedialog,"askdirectory",return_value=path))
            approval=stack.enter_context(patch.object(messagebox,"askyesno",side_effect=confirm))
            stack.enter_context(patch("socket.socket.connect",side_effect=AssertionError("no network")))
            stack.enter_context(patch("subprocess.Popen",side_effect=AssertionError("no process")))
            captured=stack.enter_context(redirect_stdout(io.StringIO()))
            self.assertEqual(release.main(["--root",str(self.install),"model-store","choose"]),0)
        if dialogs.called:
            self.assertTrue(dialogs.call_args.kwargs["mustexist"])
            self.assertNotIn("initialdir",dialogs.call_args.kwargs)
        return json.loads(captured.getvalue()),dialogs,approval

    def test_native_hidden_tk_saves_precisely_the_confirmed_path(self):
        def approve(title,text,*,parent,default):
            self.assertIsInstance(parent,tk.Tk)
            self.assertEqual(parent.state(),"withdrawn")
            self.assertIn(str(self.selected),text)
            self.assertIn(str(self.install),text)
            self.assertEqual(default,"no")
            self.assertEqual(self.config.read_bytes(),self.saved)
            return True
        result,dialog,approval=self.pick(str(self.selected),approve)
        self.assertEqual(result,{"changed":True,"model_store":str(self.selected)})
        dialog.assert_called_once()
        approval.assert_called_once()
        self.assertEqual(release.model_store_setting(self.install,"show"),{"model_store":str(self.selected)})
        self.assertEqual(release.model_store_setting(self.other,"show"),{"model_store":None})

    def test_cancel_picker_or_decline_confirmation_leaves_prior_bytes(self):
        for path,asked in (("",False),(str(self.selected),True)):
            with self.subTest(path=path):
                result,_,approval=self.pick(path,lambda *a,**k:False)
                self.assertEqual(result,{"changed":False,"reason":"cancelled"})
                self.assertEqual(approval.called,asked)
                self.assertEqual(self.config.read_bytes(),self.saved)

    def test_invalid_ordinary_archive_or_install_directory_cannot_be_confirmed(self):
        for location in (self.archive,self.install,self.base/"absent"):
            with self.subTest(location=location),                  patch.object(filedialog,"askdirectory",return_value=str(location)),                  patch.object(messagebox,"askyesno") as approve, redirect_stderr(io.StringIO()):
                self.assertEqual(release.main(["--root",str(self.install),"model-store","choose"]),2)
                approve.assert_not_called()
                self.assertEqual(self.config.read_bytes(),self.saved)

    def test_wrong_root_old_install_or_tampered_version_refused_before_opening_tk(self):
        choose=["model-store","choose"]
        with patch.object(tk,"Tk") as window, redirect_stderr(io.StringIO()):
            self.assertEqual(release.main(choose),2)
            # The other owned install has no active version.
            self.assertEqual(release.main(["--root",str(self.other),*choose]),2)
            args=["--root",str(self.install),*choose]
            release.activate(self.install,self.older)
            self.assertEqual(release.main(args),2)
            release.activate(self.install,self.version)
            artifact=self.install/"versions"/self.version/"amadeus/windows_material.py"
            artifact.write_bytes(artifact.read_bytes()+b"# tampered")
            self.assertEqual(release.main(args),2)
            window.assert_not_called()
            self.assertEqual(self.config.read_bytes(),self.saved)

    def test_version_switch_during_confirmation_cannot_save(self):
        def after_switch(*args,**kwargs):
            release.activate(self.install,self.older)
            return True
        with patch.object(filedialog,"askdirectory",return_value=str(self.selected)),              patch.object(messagebox,"askyesno",side_effect=after_switch), redirect_stderr(io.StringIO()) as message:
            self.assertEqual(release.main(["--root",str(self.install),"model-store","choose"]),2)
            self.assertIn("活动版本已变化",message.getvalue())
        self.assertEqual(self.config.read_bytes(),self.saved)

    def test_unavailable_tk_preserves_settings_and_has_cli_fallback(self):
        with patch.object(tk,"Tk",side_effect=tk.TclError("fixture unavailable")), redirect_stderr(io.StringIO()) as message:
            self.assertEqual(release.main(["--root",str(self.install),"model-store","choose"]),2)
            self.assertIn("model-store set",message.getvalue())
        self.assertEqual(self.config.read_bytes(),self.saved)
