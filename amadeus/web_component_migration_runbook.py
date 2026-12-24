"""Read-only planning for an AMF1->s5 maintenance window; NEVER executes commands.

Operator supplied metadata reports and decisions are only planning inputs. This
module cannot authenticate approval, prove a remote process stopped, issue a
production permit, restart a service or turn synthetic #247 into admission.
"""
from dataclasses import dataclass
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import UUID
import argparse,json,re
from .web_memory_preflight import compare_observations
from .web_component_offline_migration import Selection, _verified, _write_new, _path, _small_json, SELECTION

FORMAT="amadeus-amf1-cutover-dry-plan-v1"
POLICY="amadeus-amf1-offline-selection-policy-v1"
ROLES=("cloud","pc")
QQ=("inbox","dialogue","proactive","daily_cloud")
SCOPES=("align_sync","freeze_old","cold_backup","inspect_shadow","select_policy","convert_shadow","prepare_isolated")
_OLD=("business","sync")
_HEX=re.compile(r"[0-9a-f]{64}\Z")
_LIMIT=2048
_MAXFILE=64*1024*1024
_STOPPED={"pc_replica","pc_bridge","cloud_edge","cloud_daily","cloud_peer","all_qq_writers","all_other_old_writers","all_inflight_classified"}
_QSTATES={"inbox":("pending","claimed","done","uncertain","expired","other"),
          "dialogue":("reserved","held","done","other"),
          "proactive":("queued","approved","evaluating","reserved","sent","uncertain","cancelled","expired","denied","failed","other")}
_HASH_KEYS={"cloud/business","cloud/sync","pc/business","pc/sync","qq/inbox","qq/dialogue","qq/proactive","qq/daily_cloud"}

def need(ok,code):
    if not ok:raise ValueError(code)
def _uuid(x):
    try:
        if type(x) is str and str(UUID(x))==x:return x
    except ValueError:pass
    raise ValueError("invalid_plan_id")
def _sha(x):
    need(type(x) is str and bool(_HEX.fullmatch(x)),"invalid_plan_digest");return x
def _n(x):
    need(type(x) is int and 0<=x<2**63,"invalid_plan_counter");return x
def _bool(x):
    need(type(x) is bool,"invalid_plan_flag");return x
def _obj(x,keys):
    need(type(x) is dict and set(x)==set(keys),"invalid_plan_shape");return x
def _json(x):return json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)
def digest(x):return sha256(_json(x).encode("ascii")).hexdigest()
def _day(x):
    need(type(x) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}",x) is not None,"invalid_plan_day")
    try:return date.fromisoformat(x)
    except ValueError:raise ValueError("invalid_plan_day") from None
def _stamp(x):
    need(type(x) is int and 0<x<2**63,"invalid_plan_capture_time");return x

def _obs(report,role):
    need(type(report) is dict and report.get("role")==role and report.get("observation_only") is True
         and report.get("production_cutover_allowed") is False and report.get("cross_node_identity_verified") is False,
         "metadata_only_observation_required")
    _day(report.get("sampled_day"));p=report.get("pair")
    need(type(p) is dict and p.get("metadata_complete") is True,"metadata_unavailable")
    for k in _OLD:
        f=p.get(k)
        need(type(f) is dict and f.get("present") is True and f.get("status")=="present" and f.get("journal_mode")=="delete"
             and 0<_n(f.get("bytes"))<=_MAXFILE and all(v is False for v in _obj(f.get("sidecars"),("wal","shm","journal")).values()),
             "unsafe_or_oversized_metadata_file")
    need(p["business"].get("application_id")==0x414D4631 and p["business"].get("schema")==2
         and p["sync"].get("application_id")==0x41575331 and p.get("binding_matches_local") is True
         and p.get("paired") is True and p.get("rollback_floor_satisfied") is True,"old_binding_or_floor_unproven")
    w=_obj(p.get("watermarks"),("head","received","revision","head_floor","in_floor","remote","confirmed"))
    for v in w.values():_n(v)
    e=p.get("events");need(type(e) is dict,"invalid_plan_shape")
    kinds=_obj(e.get("kinds"),("chat","delete","agenda","other"))
    for v in kinds.values():_n(v)
    total=_n(e.get("total"));need(total==sum(kinds.values())==w["head"]+w["received"]<=_LIMIT and
        _n(e.get("operations"))<=_LIMIT*2 and _n(e.get("held"))==_n(e.get("unstable"))==kinds["other"]==0 and
        e.get("sequence_counts_match") is True and w["head"]>=max(w["head_floor"],w["confirmed"]) and
        w["received"]>=w["in_floor"],"old_events_or_floor_unproven")
    _n(e.get("tombstones"));_bool(p.get("paused"))
    local=w["head"]==w["head_floor"]==w["confirmed"] and w["received"]==w["in_floor"]==w["remote"]
    need(p.get("local_watermarks_settled") is local and type(p.get("blockers")) is list and
        p["blockers"]==([] if local else ["watermarks_not_settled"]),"metadata_blockers")
    return {"role":role,"day":report["sampled_day"],"w":w,"events":e,"bytes":[p[k]["bytes"] for k in _OLD],
            "settled":local,"paused":p["paused"]}

def _qq(report):
    q=_obj(report.get("qq"),QQ);out={}
    for k,r in q.items():
        need(type(r) is dict and r.get("present") is True and r.get("status")=="observed" and r.get("journal_mode")=="delete"
             and 0<_n(r.get("bytes"))<=_MAXFILE and all(v is False for v in _obj(r.get("sidecars"),("wal","shm","journal")).values()),
             "qq_ledger_unavailable")
        if k=="daily_cloud":
            need(type(r.get("cap")) is int and r["cap"]==16,"qq_daily_cap_mismatch")
            used=_n(r.get("used_today"));need(used<=16 and _n(r.get("remaining"))==16-used,"qq_budget_unproven")
            out[k]={"used":used,"enabled":_bool(r.get("enabled"))}
        else:
            c=_obj(r.get("counts"),_QSTATES[k])
            for v in c.values():_n(v)
            need(c["other"]==0,"unknown_qq_state")
            out[k]={"counts":c}
            if k=="proactive":
                n=_n(r.get("attempted_today"));need(n<=16,"qq_proactive_cap_mismatch");out[k]["attempted"]=n
    return out

def _snapshot(raw,*,stopped=False):
    keys={"capture","at_ms","scope","cloud","pc"}|({"stopped"} if stopped else set())
    _obj(raw,keys);_uuid(raw["capture"]);_stamp(raw["at_ms"])
    need(raw["scope"] in ("operator-metadata-only","synthetic-only"),"metadata_scope_required")
    c,p=(_obs(raw[r],r) for r in ROLES);q=_qq(raw["cloud"])
    need(c["day"]==p["day"],"metadata_day_boundary")
    if stopped:
        need(all(v is True for v in _obj(raw["stopped"],_STOPPED).values()),"all_old_writers_not_proven_stopped")
    cmp=compare_observations(raw["cloud"],raw["pc"])
    settled=bool(cmp["numeric_cross_watermarks_match"] and cmp["both_locally_unblocked"] and c["settled"] and p["settled"])
    need(c["w"]["received"]<=p["w"]["head"] and p["w"]["received"]<=c["w"]["head"],"watermark_peer_inconsistent")
    return {"capture":raw["capture"],"at_ms":raw["at_ms"],"scope":raw["scope"],"cloud":c,"pc":p,"qq":q,
            "settled":settled,"stopped":stopped,"unconfirmed_cloud":c["w"]["head"]-p["w"]["received"],
            "unconfirmed_pc":p["w"]["head"]-c["w"]["received"]}

def _later(a,b,*,same=False):
    need(a["capture"]!=b["capture"] and b["at_ms"]>a["at_ms"] and a["scope"]==b["scope"],"fresh_metadata_capture_required")
    for n in ROLES:
        old,new=a[n],b[n]
        need(all(new["w"][k]>=old["w"][k] for k in ("head","received","confirmed","revision")),"old_watermark_rollback")
        if same:
            need(new["w"]==old["w"] and new["events"]==old["events"],"watermarks_changed_after_alignment")
    q0,q1=a["qq"],b["qq"]
    need(_day(a["cloud"]["day"])<=_day(b["cloud"]["day"]),"qq_day_rollback")
    need(q0["daily_cloud"]["enabled"]==q1["daily_cloud"]["enabled"],"qq_existing_authorization_changed")
    if a["cloud"]["day"]==b["cloud"]["day"]:
        need(q1["daily_cloud"]["used"]>=q0["daily_cloud"]["used"] and
            q1["proactive"]["attempted"]>=q0["proactive"]["attempted"],"qq_today_counter_rollback")
    # Terminal dedup receipts must not disappear. No resetting an old ledger
    # even across day boundaries. A real migration still needs exact byte hashes.
    for k,terminal in (("inbox",("done","uncertain","expired")),("dialogue",("done",)),
                       ("proactive",("sent","uncertain","cancelled","expired","denied","failed"))):
        need(all(q1[k]["counts"][x]>=q0[k]["counts"][x] for x in terminal),"qq_receipt_rollback")
def _quiescent(s):
    q=s["qq"]
    need(s["settled"] and not any(q["inbox"]["counts"][x] for x in ("pending","claimed","uncertain"))
        and not any(q["dialogue"]["counts"][x] for x in ("reserved","held"))
        and not any(q["proactive"]["counts"][x] for x in ("queued","approved","evaluating","reserved","uncertain")),
        "old_qq_queue_or_watermarks_unsettled")

@dataclass(frozen=True)
class Review:
    scope:str
    decision:str
    for_digest:str
    def __post_init__(self):
        need(self.scope in SCOPES,"unsupported_or_activation_review");_uuid(self.decision);_sha(self.for_digest)

# These are inert text templates. No subprocess/SSH/runner exists in this
# module. The operator must supply protected paths and verify the actual unit
# names, prior release, owner authorization, absence of other writers, and ACL.
PC_REPO=r"D:\Desktop\Project\Amadeus"
PC_STATE=r"$env:USERPROFILE\AppData\Local\Amadeus-PC-Production149\state"
CLOUD_STATE="/var/lib/amadeus-daily79"
QQ_STATE="/var/lib/amadeus-qq171"
PC_META='python -B -X utf8 -m amadeus.web_memory_preflight --state "$env:USERPROFILE\\AppData\\Local\\Amadeus-PC-Production149\\state" --role pc --acknowledge-metadata-only'
CLOUD_META="python3 -B -X utf8 -m amadeus.web_memory_preflight --state /var/lib/amadeus-daily79 --role cloud --qq-state /var/lib/amadeus-qq171 --acknowledge-metadata-only"
_ALIGN=(
 "PC：仅关闭本机旧独立副本后，使用现有受限配对；若副本运行可先等待自带同步。本命令会写双方同步账本。",
 r'PC PowerShell: Set-Location -LiteralPath "D:\Desktop\Project\Amadeus"',
 r'PC PowerShell: .\Amadeus-PC-Synced.cmd --product 162 --sync-check',
 "PC #189 云继续原版本，不改QQ、不付费。随后两端重新独立 metadata-only 采样；不得以单端 sync-check 状态代替。",
 "PC PowerShell: "+PC_META,
 "ECS（既有维护会话中已验证且仅导入 #210 工具的目录）: "+CLOUD_META)
_FREEZE=(
 "先向本人通知维护开始，退出 PC 的 Amadeus-PC-Synced.cmd 与 Amadeus-PC-Bridge.cmd：原终端 Ctrl+C，等其正常结束；不要只关网页/结束所有 python；先核对已知路径和专用进程。",
 "ECS: systemctl show -p ActiveState -p SubState -p MainPID amadeus-ip-edge.service amadeus-daily79.service",
 "ECS: systemctl list-units 'amadeus*' --type=service --state=running --no-pager",
 "ECS: systemctl stop amadeus-ip-edge.service",
 "ECS: systemctl stop amadeus-daily79.service",
 "不要用 qq_control165 disable/revoke；它会改变队列和授权。若发现独立 QQ/其他旧写者，停止计划，由经核实的专用维护程序处理；不得猜服务名。",
 "ECS: systemctl show -p ActiveState -p SubState -p MainPID amadeus-ip-edge.service amadeus-daily79.service",
 "ECS: ss -H -ltn '( sport = :18779 or sport = :19855 or sport = :18443 )'",
 "PC PowerShell: Get-NetTCPConnection -LocalPort 8786,19855 -State Listen -ErrorAction SilentlyContinue",
 "PC PowerShell: @(Get-CimInstance Win32_Process -Filter \"Name='python.exe' OR Name='pythonw.exe'\" | Where-Object { $_.CommandLine -match 'tools\\.pc_sync_entry156|amadeus\\.web_pc_bridge' }).Count",
 "严格核对无旧写者、无未判定在途动作。关闭旧服务本身不证明在途 QQ 已决；若未决则留维护，不重派。",
 "再次采样，必须两个已停写副本均确认同一水位，且与对齐样本完全相同；如果有新增或不一致，不做冷备转换。",
 "PC PowerShell: "+PC_META,
 "ECS: "+CLOUD_META)
_BACKUP=(
 "仅已批准、且重新核实无旧写者及同水位后，选择新、独立、账号私有冷备路径；变量由操作员从已批准位置设置；任何已存在目录/同路径/重解析点拒绝。保留全部原状态，不写原文件。",
 "ECS: umask 077; test -n \"$CLOUD_COLD\" && test ! -e \"$CLOUD_COLD\" && test -n \"$QQ_COLD\" && test ! -e \"$QQ_COLD\"",
 "ECS: mkdir -m 700 -- \"$CLOUD_COLD\" \"$QQ_COLD\"",
 "ECS: cp -- /var/lib/amadeus-daily79/cloud.db /var/lib/amadeus-daily79/cloud.db.sync.sqlite3 \"$CLOUD_COLD/\"",
 "ECS: cp -- /var/lib/amadeus-qq171/qq_inbox.sqlite3 /var/lib/amadeus-qq171/qq_dialogue.sqlite3 /var/lib/amadeus-qq171/qq_proactive.sqlite3 /var/lib/amadeus-qq171/qq_cloud_daily.sqlite3 \"$QQ_COLD/\"",
 "ECS: chmod 600 -- \"$CLOUD_COLD/cloud.db\" \"$CLOUD_COLD/cloud.db.sync.sqlite3\" \"$QQ_COLD/qq_inbox.sqlite3\" \"$QQ_COLD/qq_dialogue.sqlite3\" \"$QQ_COLD/qq_proactive.sqlite3\" \"$QQ_COLD/qq_cloud_daily.sqlite3\"",
 "ECS: sha256sum -- /var/lib/amadeus-daily79/cloud.db /var/lib/amadeus-daily79/cloud.db.sync.sqlite3 \"$CLOUD_COLD/cloud.db\" \"$CLOUD_COLD/cloud.db.sync.sqlite3\" /var/lib/amadeus-qq171/qq_inbox.sqlite3 /var/lib/amadeus-qq171/qq_dialogue.sqlite3 /var/lib/amadeus-qq171/qq_proactive.sqlite3 /var/lib/amadeus-qq171/qq_cloud_daily.sqlite3 \"$QQ_COLD/qq_inbox.sqlite3\" \"$QQ_COLD/qq_dialogue.sqlite3\" \"$QQ_COLD/qq_proactive.sqlite3\" \"$QQ_COLD/qq_cloud_daily.sqlite3\"",
 r'PC PowerShell: $PcSource = "$env:USERPROFILE\AppData\Local\Amadeus-PC-Production149\state"',
 r'PC PowerShell: if (-not $PcCold -or (Test-Path -LiteralPath $PcCold)) { throw "需要新的已批准私有冷备目录" }',
 r'PC PowerShell: New-Item -ItemType Directory -Path $PcCold -ErrorAction Stop | Out-Null',
 r'PC PowerShell: (Get-Acl -LiteralPath $PcCold).Access | Select-Object IdentityReference,FileSystemRights,AccessControlType',
 r'PC PowerShell: # 先独立核验ACL仅该账号/管理员可读，未通过不复制。',
 r'PC PowerShell: foreach ($name in @("pc.db","pc.db.sync.sqlite3")) { Copy-Item -LiteralPath (Join-Path $PcSource $name) -Destination (Join-Path $PcCold $name) -ErrorAction Stop; if ((Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $PcSource $name)).Hash -ne (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $PcCold $name)).Hash) { throw "冷备摘要不同" } }',
 "两端原件与副本逐文件一致，全部须为普通单链接文件、无WAL/journal且快速完整性核验通过。摘要本地保管，不发到聊天。另行核对现有预算/角色/人格/表情/绑定、旧代码配置和附属状态清单；不导出密钥、口令或会话，禁止重建旧QQ库。",
 "依据 #252 格式由可信操作员对两份冷备写同一次实际批准 AMF1_APPROVED_COLD_SHADOW.json；ID 从各本地源精确核验，摘要保存在冷备内。不允许用合成证明或猜测实际停写。",
 "跨设备传送冷影子副本只可使用另批允许的受信私有链路；本计划没有 scp/上传/实际执行。")
_INSPECT=(
 "仅已批准的加密/受限冷备内，独立完整核验，不读活库。仅输出聚合分类数量；不显示旧原话、旧助手、账号/ID或密钥。",
 "offline: python -B -X utf8 -m amadeus.web_component_migration_runbook classify --cloud-shadow <CLOUD_COLD_ABS> --pc-shadow <PC_COLD_ABS> --approval <REAL_COLD_APPROVAL_UUID> --acknowledge-authorized-cold-shadow")
_SELECT=(
 "本人可批准不迁入旧用户原话、只选明确 op，或全部合格独立用户原话并排除指定 op；候选列表仅限未撤回、无失效/任何旧日程依赖的普通用户原话。旧助手 0 导入。",
 "在私有目录保存含本次实际审批和分类摘要的策略文件；如要逐条排除，必须另批本地受限审阅，不能将原文发往聊天。",
 "offline: python -B -X utf8 -m amadeus.web_component_migration_runbook select --cloud-shadow <CLOUD_COLD_ABS> --pc-shadow <PC_COLD_ABS> --policy-file <APPROVED_POLICY_JSON_ABS> --output <NEW_SELECTION_JSON_ABS> --acknowledge-authorized-cold-shadow")
_CONVERT=(
 "仅独立绝对新目录，目标与 floor 各不存在且不互嵌。#252 不读取实际服务、不自动启动，也不会发 READY。",
 "offline: python -B -X utf8 -m amadeus.web_component_offline_migration --cloud-shadow <CLOUD_COLD_ABS> --pc-shadow <PC_COLD_ABS> --approval-file <NEW_SELECTION_JSON_ABS> --target <NEW_TARGET_ABS> --floor <NEW_FLOOR_ABS> --acknowledge-inspection-only")
_PREPARE=(
 "F2：两真实主机另配新 s5 身份、独立见证和新的私有部署位置；各自在关闭网络外发和所有旧入口时核对转换结果、原定/改期/墓碑/旧助手0/QQ原账本全部保留。单机临时两个目录不算物理独立。",
 "当前 #247 工具只接受 synthetic-only；不能签发真实 F3 授权。#245 持久入口拒绝 INSPECTION_ONLY；不得删除标记、制造 COMPONENT_DAILY_READY.json 或改旧 ExecStart 硬开。真实生产协调器、双端认证证明/独立见证及新入口须另行实现和接受审批。",
 "只有真正协调器完成 F3、用户按渠道单独确认后才可规划新正式入口；本输出不包含任何新上线命令。")

_ABORT=(
 "若任何水位/文件/许可/源不一致：停止后续动作、保护旧现场和检查副本、不删库不重试未知QQ。",
 "在真实生产F3尚未发生且可信双端证明没有新写入/撤回/外部副作用、两侧新槽均保持关闭及用户另批恢复前，不得执行以下原版本恢复。",
 "ECS（仅经另批确认原 drop-in、旧 #189、原证书/状态/权限仍在）：systemctl start amadeus-daily79.service",
 "ECS（先确认旧日用内部健康/原回环后）：systemctl start amadeus-ip-edge.service",
 r'PC（原 #162/r2 未动，当恢复明确批准）: D:\Desktop\Project\Amadeus\Amadeus-PC-Synced.cmd --product 162',
 r'PC（另批恢复原电脑算力桥）: D:\Desktop\Project\Amadeus\Amadeus-PC-Bridge.cmd',
 "绝不覆盖原库、重建日额度、恢复旧QQ队列或原样恢复F0快照到已发生新操作的世界。")
_COMMANDS=dict(zip(SCOPES,(_ALIGN,_FREEZE,_BACKUP,_INSPECT,_SELECT,_CONVERT,_PREPARE)))

def _backup(raw,frozen):
    _obj(raw,("snapshot","matched_files","cold_approval","manifests","private_backup_verified","ancillary_preserved","no_credential_export"))
    need(all(raw.get(k) is True for k in ("private_backup_verified","ancillary_preserved","no_credential_export")),"cold_backup_attestation_required")
    _uuid(raw["cold_approval"]);h=_obj(raw["matched_files"],_HASH_KEYS)
    for k,v in h.items():
        _obj(v,("source","copy"));need(_sha(v["source"])==_sha(v["copy"]),"cold_backup_digest_mismatch")
    for v in _obj(raw["manifests"],ROLES).values():_sha(v)
    b=_snapshot(raw["snapshot"],stopped=True);_later(frozen,b,same=True);_quiescent(b)
    need(b["qq"]==frozen["qq"] and all(b[n]["bytes"]==frozen[n]["bytes"] for n in ROLES),"cold_backup_metadata_changed")
    return {"approval":raw["cold_approval"],"manifests":raw["manifests"],"files":{k:v["copy"] for k,v in h.items()},"snapshot":b}

def classification(cloud,pc,approval):
    """On explicit #252 cold shadows only, return aggregate eligible count and
    a policy digest bound to their exact approval and content. No output IDs.
    """
    sel=Selection(approval,())
    with _verified(cloud,pc,sel) as (shadows,events,dead,live,legacy,report):
        proof={"markers":{n:s.marker_hash for n,s in shadows.items()},"source_lineage":digest(events),
               "eligible_digest":digest(sorted(legacy)),"approval":approval}
        return {"format":"amadeus-amf1-shadow-classification-v1","approval":approval,"proof_digest":digest(proof),
                "shadow_manifest_digest":digest({"markers":proof["markers"],"approval":approval}),"source_lineage":proof["source_lineage"],
                "shadow_files_digest":digest({n+"/"+name:v for n,sh in shadows.items() for name,v in zip(_OLD,sh.hashes)}),
                "source_event_count":report["source_event_count"],"eligible_user_count":len(legacy),
                "legacy_chat_blocked":report["legacy_chat_blocked"],"legacy_chat_inspection_only":report["legacy_chat_inspection_only"],
                "legacy_assistant_imported":0,"production_cutover_allowed":False}

def make_selection(cloud,pc,policy,*,output):
    _obj(policy,("format","approval","decision","proof_digest","strategy","excluded_user_ops","included_user_ops"))
    need(policy["format"]==POLICY,"selection_policy_required")
    _uuid(policy["approval"]);_uuid(policy["decision"]);need(policy["decision"]!=policy["approval"],"separate_selection_decision_required")
    _sha(policy["proof_digest"])
    strategy=policy["strategy"];need(strategy in ("none","explicit","all_eligible"),"selection_strategy_required")
    # Required exact arrays with disjoint canonical IDs. Nonexistent exclusion
    # fails rather than silently allowing more than the owner reviewed.
    for k in ("included_user_ops","excluded_user_ops"):
        v=policy[k];need(type(v) is list and len(v)<=_LIMIT and len({_uuid(x) for x in v})==len(v),"invalid_selection_ops")
    include=set(policy["included_user_ops"]);exclude=set(policy["excluded_user_ops"])
    need(not include&exclude and (strategy=="explicit" or not include) and (strategy=="all_eligible" or not exclude),"ambiguous_selection_policy")
    dest=_path(output,exists=False)
    for root in (Path(cloud),Path(pc)):
        need(root.resolve() not in dest.parents and root.resolve()!=dest,"selection_output_must_be_separate")
    _path(dest.parent,directory=True)
    sel=Selection(policy["approval"],())
    with _verified(cloud,pc,sel) as (shadows,events,dead,live,legacy,report):
        proof={"markers":{n:s.marker_hash for n,s in shadows.items()},"source_lineage":digest(events),
               "eligible_digest":digest(sorted(legacy)),"approval":sel.approval}
        need(digest(proof)==policy["proof_digest"],"classification_changed")
        need(include|exclude<=set(legacy),"unreviewed_or_ineligible_selection")
        selected=sorted((set(legacy)-exclude) if strategy=="all_eligible" else include)
        choice={"format":SELECTION,"approval":sel.approval,"readmitted_user_ops":selected}
        selection_digest=digest(selected)
        # Exact shadow recheck before publishing; parent path is explicitly
        # chosen by the trusted operator and kept private (no auto transport).
        for s in shadows.values():s.recheck()
    _write_new(dest,choice)
    return {"format":"amadeus-amf1-shadow-selected-v1","approval":sel.approval,"proof_digest":policy["proof_digest"],
            "policy_digest":digest(policy),"selected_count":len(selected),"eligible_user_count":len(legacy),
            "selected_digest":selection_digest,"legacy_assistant_imported":0,"production_cutover_allowed":False}

def _validate_class(raw,backup):
    _obj(raw,("format","approval","proof_digest","shadow_manifest_digest","shadow_files_digest","source_lineage","source_event_count","eligible_user_count","legacy_chat_blocked",
              "legacy_chat_inspection_only","legacy_assistant_imported","production_cutover_allowed"))
    need(raw["format"]=="amadeus-amf1-shadow-classification-v1" and raw["approval"]==backup["approval"]
         and raw["production_cutover_allowed"] is False and _n(raw["legacy_assistant_imported"])==0,"inspection_report_unproven")
    _sha(raw["proof_digest"]);_sha(raw["source_lineage"])
    need(raw["shadow_manifest_digest"]==digest({"markers":backup["manifests"],"approval":backup["approval"]})
         and raw["shadow_files_digest"]==digest({k:b for k,b in backup["files"].items() if not k.startswith("qq/")}),"cold_manifest_binding_mismatch")
    total=_n(raw["source_event_count"]);eligible=_n(raw["eligible_user_count"]);blocked=_n(raw["legacy_chat_blocked"]);legacy=_n(raw["legacy_chat_inspection_only"])
    need(total==backup["snapshot"]["cloud"]["events"]["total"] and eligible<=legacy
        and blocked+legacy==backup["snapshot"]["cloud"]["events"]["kinds"]["chat"],"inspection_count_mismatch")
    return raw

def _validate_selection(raw,c):
    _obj(raw,("format","approval","proof_digest","policy_digest","selected_count","eligible_user_count","selected_digest","legacy_assistant_imported","production_cutover_allowed"))
    need(raw["format"]=="amadeus-amf1-shadow-selected-v1" and raw["approval"]==c["approval"] and raw["proof_digest"]==c["proof_digest"]
         and raw["production_cutover_allowed"] is False and _n(raw["legacy_assistant_imported"])==0
         and _n(raw["selected_count"])<=_n(raw["eligible_user_count"])==c["eligible_user_count"],"selection_report_unproven")
    _sha(raw["policy_digest"]);_sha(raw["selected_digest"])
    return raw

def _validate_conversion(raw,c,s):
    _obj(raw,("report","manifest"));m=raw["manifest"];r=raw["report"]
    _obj(m,("format","approval","pair","source_lineage","selected_digest","target_manifest","inspection_only","production_cutover_allowed"))
    need(m["format"]=="amadeus-s5-offline-inspection-v1" and m["approval"]==s["approval"] and m["selected_digest"]==s["selected_digest"]
         and m["source_lineage"]==c["source_lineage"] and m["inspection_only"] is True and m["production_cutover_allowed"] is False,"conversion_manifest_unproven")
    _uuid(m["pair"]);need(m["pair"]!=m["approval"],"new_pair_required")
    _sha(m["source_lineage"]);_sha(m["target_manifest"])
    need(type(r) is dict and r.get("production_cutover_allowed") is False and r.get("inspection_only") is True and
         r.get("candidate_created") is True and r.get("source_event_count")==c["source_event_count"]
         and r.get("re_admitted_user_count")==s["selected_count"] and r.get("legacy_assistant_imported")==0,
         "conversion_report_unproven")
    return {"report":r,"manifest":m}

def build_plan(raw):
    """Produce an inert next-stage checklist. Inputs are operator attestations,
    NOT authenticated controls. Old state is never accessed; no approval or
    sequence of files can return production_cutover_allowed True.
    """
    keys={"format","baseline","reviews","aligned","frozen","backup","classification","selection","conversion"}
    need(type(raw) is dict and {"format","baseline","reviews"}<=set(raw)<=keys and raw["format"]==FORMAT,"invalid_plan_shape")
    baseline=_snapshot(raw["baseline"])
    rv=raw["reviews"];need(type(rv) is list and len(rv)<=len(SCOPES),"invalid_plan_reviews")
    reviews=tuple(Review(**_obj(x,("scope","decision","for_digest"))) for x in rv)
    need(tuple(r.scope for r in reviews)==SCOPES[:len(reviews)] and len({r.decision for r in reviews})==len(reviews),
         "out_of_order_or_duplicate_review")
    artifacts=("aligned","frozen","backup","classification","selection","conversion")
    # No skipping ahead, no result without its previously claimed review.
    present=tuple(k for k in artifacts if k in raw)
    need(present==artifacts[:len(present)] and len(present)<=len(reviews) and len(reviews)<=len(present)+1,"out_of_order_artifact")
    chain=digest({"format":FORMAT,"baseline":baseline})
    phases=[]
    def gate(scope):
        i=len(phases);need(scope==SCOPES[i],"internal_plan_order")
        approved=i<len(reviews)
        if approved:
            need(reviews[i].scope==scope and reviews[i].for_digest==chain,"review_evidence_changed")
        if i<len(present):
            need(approved,"separate_stage_review_required")
            return None
        return {"format":FORMAT,"scope":baseline["scope"],"completed_evidence":phases,
                "next_scope":scope,"required_review_digest":chain,"operator_review_claimed":approved,
                "status":"draft_commands_after_claimed_review" if approved else "separate_owner_review_required",
                "baseline":{"PC_events":baseline["pc"]["events"]["total"],"ECS_events":baseline["cloud"]["events"]["total"],
                            "unconfirmed_cloud":baseline["unconfirmed_cloud"],"unconfirmed_pc":baseline["unconfirmed_pc"],
                            "cloud_used":baseline["qq"]["daily_cloud"]["used"],"proactive_attempted":baseline["qq"]["proactive"]["attempted"]},
                "commands":list(_COMMANDS[scope]) if approved else [],
                "abort_notes":list(_ABORT),"production_cutover_allowed":False,"executed_commands":0,
                "actual_authorization_verified":False,"dry_run_only":True,"commands_are_inert":True}
    def done(scope,value):
        nonlocal chain
        chain=digest({"previous":chain,"review":rv[len(phases)],"evidence":value})
        phases.append(scope)
    if (a:=gate("align_sync")) is not None:return a
    aligned=_snapshot(raw["aligned"]);_later(baseline,aligned)
    need(aligned["settled"] and aligned["cloud"]["events"]["total"]==aligned["pc"]["events"]["total"],
         "watermarks_not_aligned_after_sync")
    done("align_sync",aligned)
    if (a:=gate("freeze_old")) is not None:return a
    frozen=_snapshot(raw["frozen"],stopped=True);_later(aligned,frozen,same=True);_quiescent(frozen)
    done("freeze_old",frozen)
    if (a:=gate("cold_backup")) is not None:return a
    backup=_backup(raw["backup"],frozen);done("cold_backup",backup)
    if (a:=gate("inspect_shadow")) is not None:return a
    c=_validate_class(raw["classification"],backup);done("inspect_shadow",c)
    if (a:=gate("select_policy")) is not None:return a
    s=_validate_selection(raw["selection"],c);done("select_policy",s)
    if (a:=gate("convert_shadow")) is not None:return a
    converted=_validate_conversion(raw["conversion"],c,s);done("convert_shadow",converted)
    a=gate("prepare_isolated")
    # F2 checklist is the last planned operation. No "prepared" file is
    # admitted here, no real F3 token shape, and no commands for activation.
    if a["operator_review_claimed"]:
        a["status"]="draft_F2_only_real_F3_unimplemented"
        a["production_blockers"]=["real_F0_F3_coordinator_and_external_witness","actual_two_node_authenticated_fence",
            "dedicated_pc_cloud_entrypoints_and_https_edge","existing_owner_qq_identity_and_ledger_reuse",
            "separate_formal_user_authorization_and_per_channel_acceptance"]
    return a

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    p1=sub.add_parser("plan");p1.add_argument("--report",required=True);p1.add_argument("--acknowledge-dry-run",action="store_true",required=True)
    for name in ("classify","select"):
        q=sub.add_parser(name);q.add_argument("--cloud-shadow",required=True);q.add_argument("--pc-shadow",required=True)
        q.add_argument("--acknowledge-authorized-cold-shadow",action="store_true",required=True)
        if name=="classify":q.add_argument("--approval",required=True)
        else:q.add_argument("--policy-file",required=True);q.add_argument("--output",required=True)
    a=p.parse_args(argv)
    try:
        if a.action=="plan":
            o=build_plan(_small_json(a.report,1024*1024))
        elif a.action=="classify":
            o=classification(a.cloud_shadow,a.pc_shadow,a.approval)
        else:
            o=make_selection(a.cloud_shadow,a.pc_shadow,_small_json(a.policy_file),output=a.output)
        print(json.dumps(o,ensure_ascii=False,sort_keys=True));return 0
    except Exception as exc:
        code=str(exc)
        if not re.fullmatch(r"[a-z0-9_]{1,80}",code):code="migration_runbook_refused"
        print(_json({"error":code,"production_cutover_allowed":False,"executed_commands":0}));return 1
if __name__=="__main__":raise SystemExit(main())
