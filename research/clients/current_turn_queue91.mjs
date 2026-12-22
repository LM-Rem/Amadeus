/** Independent one-player queue prototype. No HTTP, DOM, credentials, provider or default app registration. */
export class TurnQueue {
  constructor({take,stage,clear,discard,status=()=>{}}){
    if (![take,stage,clear,discard,status].every(fn=>typeof fn==="function")) throw Error("invalid_callbacks");
    Object.assign(this,{take,stage,clear,discard,status}); this.serial=0; this.run=null;
  }
  begin({ticket,total,mode,confirmed}){
    if(confirmed!==true||typeof ticket!=="string"||!ticket||!Number.isInteger(total)||total<1||total>8
       ||!["mock","strict","soft"].includes(mode)) throw Error("turn_confirmation_required");
    this.stop("new_turn");
    const run={id:++this.serial,ticket,total,mode,ctl:new AbortController(),active:null,ready:null,
      pending:null,lastEnded:-1,next:0,playing:false};
    this.run=run; this.pull(run); return run.id;
  }
  stop(reason="stopped"){
    const r=this.run;if(!r)return;
    this.run=null;r.ctl.abort();this.clear(reason);
    if(r.active)this.discard(r.active);if(r.ready)this.discard(r.ready);
    r.active=r.ready=null;this.status(reason);
  }
  pull(r){
    if(this.run!==r || r.pending!==null || r.ready || r.next>=r.total)return;
    // Except for the first clip, require the current clip to have really entered playback.
    if(r.next>0&&(!r.active||!r.playing||r.next!==r.active.index+1))return;
    const i=r.next++;r.pending=i;
    Promise.resolve().then(()=>{
      if(this.run!==r||r.ctl.signal.aborted)throw Error("cancelled");
      return this.take({ticket:r.ticket,index:i,signal:r.ctl.signal});
    }).then(clip=>{
      if(this.run!==r){if(clip)this.discard(clip);return;}
      r.pending=null;
      if(!clip||clip.index!==i||!clip.audio||(r.mode==="soft" && clip.usage!=="settled")){
        if(clip)this.discard(clip);this.stop("unconfirmed_segment");return;
      }
      r.ready=clip;this.advance(r);
    }).catch(()=>{if(this.run===r)this.stop("request_failed_no_retry");});
  }
  advance(r){
    if(this.run!==r||r.active||!r.ready)return;
    if(r.ready.index!==r.lastEnded+1){this.stop("incorrect_order");return;}
    r.active=r.ready;r.ready=null;r.playing=false;
    this.stage(r.active,r.id); // adapter uses one existing audio element; blocked play must wait for a real event
  }
  onPlaying(runId,index){
    const r=this.run;if(!r||r.id!==runId||r.active?.index!==index||r.playing)return;
    r.playing=true;this.pull(r);
  }
  onEnded(runId,index){
    const r=this.run;if(!r||r.id!==runId||!r.playing||r.active?.index!==index)return;
    const previous=r.active;r.active=null;r.playing=false;r.lastEnded=index;
    this.discard(previous);
    if(index===r.total-1){this.stop("finished");return;}
    this.advance(r);
  }
}
