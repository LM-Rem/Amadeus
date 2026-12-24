"""Explicit OS-fixed installed QQ features; only selected features command calls this.

Uses the existing #290 installation and same #293 worker hub. No scan in text-
only commands, no autonomous credential discovery or signing. Removing or
editing a grant closes the optional scope, not the shared Web worker.
"""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from . import web_component_formal_qq_features as f
from . import web_component_formal_activation as a
from . import qq_runtime
from .web_component_speech import ComponentVoiceHub,ComponentPCVoice
from .web_component_perception import ComponentPerceptionHub
from .web_component_operator_binding import need

FORMAT="amadeus-operator-qq-features-294-v1"


class InstalledQQFeatures:
    def __init__(self,installation,hub):
        from .web_component_operator_qq290 import InstalledQQ
        from tools import component_control_boot282 as boot
        need(type(installation) is InstalledQQ and installation.gate.node=="cloud" and installation.granted()
             and type(hub) in (ComponentVoiceHub,ComponentPerceptionHub),"qq_feature_installed_cloud_required")
        self.install=installation;self.hub=hub;self.root=boot._root();self.files={};self.cloud_files={};self._closed=False;self._cloud_closed=False
        def read(name,files,pin=None):
            p=boot.strict(self.root/name);boot.admin_owned(p);raw=boot.read(p,65536);h=sha256(raw).hexdigest()
            need(pin is None or a._hex(pin)==h,"qq_feature_install_hash")
            files[p]=h;return boot.json_bytes(raw)
        m=a._obj(read("qq-features-294.json",self.files),("format","feature_grant_sha256","cloud_grant_sha256"))
        need(m["format"]==FORMAT,"qq_feature_install_format")
        self.grant=read("qq-feature-grant-294.json",self.files,a._hex(m["feature_grant_sha256"]))
        p,self.binding=f.verify_grant(installation.profile,installation.grant,self.grant)
        self.p=p;self.cfg_path=Path(installation.live["credentials_dir"])/"qq-config.json"
        self.cfg=qq_runtime.read_config(self.cfg_path)
        need((self.cfg["owner_openid"],self.cfg["app_id"],self.cfg["enabled"])==
             (installation.payload["owner"],installation.payload["app_id"],True),"qq_feature_old_owner")
        need((p["voice"] is None or self.cfg["allow_voice"] is True) and
             (not p["auto_media"] or self.cfg["auto_media"] is True) and
             (not p["proactive"] or self.cfg["allow_proactive"] is True and self.cfg["proactive_extended"] is True) and
             (not p["followup"] or self.cfg["proactive_memory"] is True),"qq_feature_old_policy")
        self.catalog=None;self.catalog_pin=None
        if p["stickers"] is not None:
            root=Path(p["stickers"]["root"]);need(root.resolve()==root,"qq_feature_catalog_scope")
            self.catalog=qq_runtime._stickers(root.parent,self.cfg)
            need(f.catalog_manifest(self.catalog)==p["stickers"] and
                 (self.cfg["auto_media"] is True or set(self.catalog.ids)<=set(self.cfg["sticker_map"].values())),
                 "qq_feature_catalog_binding")
            self.catalog_pin=sha256(qq_runtime._private_file(root.parent/"stickers.json",16384)).hexdigest()
        self.cloud=None;self.cloud_binding=None;self.cloud_payload=None
        if m["cloud_grant_sha256"] is not None:
            self.cloud=read("qq-cloud-grant-294.json",self.cloud_files,a._hex(m["cloud_grant_sha256"]))
            c,self.cloud_binding=f.verify_grant(installation.profile,installation.grant,self.cloud,f.CLOUD)
            need(c["approval"]!=p["approval"] and "credential_file" in c and self.cfg["cloud_daily"] is True
                 and self.cfg["allow_cloud"] is False,"qq_feature_cloud_independent")
            # Do not read or test the real API key at installed construction.
            self.cloud_payload=c
        need(self.granted() and (self.cloud is None or self.cloud_granted()),"qq_feature_install_authority")

    def _files(self,values):
        from tools import component_control_boot282 as boot
        for p,h in values.items():
            boot.admin_owned(boot.strict(p));need(sha256(boot.read(p,65536)).hexdigest()==h,"qq_feature_install_drift")

    def granted(self):
        if self._closed:return False
        try:
            need(self.install.granted(),"qq_feature_base_revoked");self._files(self.files)
            p,b=f.verify_grant(self.install.profile,self.install.grant,self.grant)
            need((p,b)==(self.p,self.binding) and qq_runtime.read_config(self.cfg_path)==self.cfg,"qq_feature_install_changed")
            if self.catalog is not None:
                raw=qq_runtime._private_file(self.catalog._root.parent/"stickers.json",16384)
                need(sha256(raw).hexdigest()==self.catalog_pin and f.catalog_manifest(self.catalog)==p["stickers"],"qq_feature_catalog_drift")
        except Exception:self._closed=True
        return not self._closed

    def cloud_granted(self):
        if self.cloud is None or self._cloud_closed or not self.granted():return False
        try:
            self._files(self.cloud_files)
            p,b=f.verify_grant(self.install.profile,self.install.grant,self.cloud,f.CLOUD)
            need((p,b)==(self.cloud_payload,self.cloud_binding),"qq_feature_cloud_changed")
        except Exception:self._cloud_closed=True
        return not self._cloud_closed

    def voice(self):
        return self.p["voice"] if self.granted() else None

    def attach(self,lane,*,pc_online):
        need(self.granted() and lane._live and lane.gate is self.install.gate and lane.grant==self.install.grant and
             lane.run.backend._hub is self.hub and lane.live_config==self.cfg,"qq_feature_install_lane")
        v=self.voice();attachment=f.FeatureAttachment(lane,self.grant,still_granted=self.granted,
             voice=None if v is None else ComponentPCVoice(self.hub,v),stickers=self.catalog,pc_online=pc_online,
             cloud_grant=self.cloud,cloud_still_granted=self.cloud_granted if self.cloud is not None else None)
        attachment.install();return attachment
