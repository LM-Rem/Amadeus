package org.amadeus.p9lab;
import android.app.*;
import android.os.*;
import android.util.AtomicFile;
import android.widget.*;
import org.json.*;
import java.io.*;
import java.net.*;
import java.util.*;
import java.util.concurrent.*;

public final class Main extends Activity {
  private final ExecutorService executor=Executors.newSingleThreadExecutor();
  private final Map<String,JSONObject> records=new LinkedHashMap<>();
  private final Set<String> retired=new HashSet<>();
  private final String[] topics={"sample-appointment","sample-project"};
  private String epoch, token, lineage, savedLineage;
  private boolean pairing, writable;
  private String claim, requestId;
  private EditText invitation;
  private Button askPair, finishPair;
  private AtomicFile state;
  private boolean bound, corrupt;
  private int port, cursor, clientSeq, confirmThrough;
  private JSONObject draft;
  private boolean busy, offline;
  private volatile boolean ended;
  private TextView report;
  private Spinner topic,phase;
  private EditText day;
  private Button sync,confirm,send,stage,revoke,network,discard,bind;
  @Override public void onCreate(Bundle b) {
    super.onCreate(b);
    getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
    epoch=getIntent().getStringExtra("epoch");
    pairing=getIntent().getBooleanExtra("pairing",false);
    token=pairing?null:getIntent().getStringExtra("token");
    writable=!pairing;
    port=getIntent().getIntExtra("port",0);
    lineage=getIntent().getStringExtra("lineage");
    state=new AtomicFile(new File(getNoBackupFilesDir(),"p9-synthetic-v1.json"));
    try { restore(); } catch(Exception e) {
      records.clear();retired.clear();draft=null;confirmThrough=0;savedLineage=null;corrupt=true;
    }
    LinearLayout box=new LinearLayout(this); box.setOrientation(1);box.setPadding(24,32,24,24);
    ScrollView sc=new ScrollView(this);sc.addView(box);setContentView(sc);
    report=new TextView(this);box.addView(report);
    if(pairing){
      invitation=new EditText(this);invitation.setSingleLine();invitation.setSaveEnabled(false);
      invitation.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD);
      invitation.setHint("输入电脑生成的一次性实验邀请");box.addView(invitation);
      askPair=button(box,"请求设备配对",()->{
        String code=invitation.getText().toString().trim();
        if(code.isEmpty()||code.length()>160){paint("请输入有效的一次性实验邀请。");return;}
        invitation.setText("");
        runPair(()->{
          JSONObject result=request("/pair/claim",new JSONObject().put("invitation",code),false);
          String next=result.getString("claim"), id=result.getString("request_id");
          if(!credential(next)||!id.matches("[a-zA-Z0-9_-]{4,80}"))throw new IOException();
          claim=next;requestId=id;return "请在电脑上核对请求编号并批准。";
        });
      });
      finishPair=button(box,"领取已批准连接",()->runPair(()->{
        JSONObject result=request("/pair/finish",new JSONObject().put("claim",claim),false);
        String next=result.getString("token"), scope=result.getString("scope");
        if(!credential(next)||!"mobile-fixture".equals(result.getString("device"))
            ||!Arrays.asList("read","read-write").contains(scope))throw new IOException();
        token=next;writable="read-write".equals(scope);claim=null;requestId=null;
        return writable?"已领取实验读写连接，请手动绑定端点。":"已领取实验只读连接，请手动绑定端点。";
      }));
    }
    topic=new Spinner(this);topic.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,topics));box.addView(topic);
    day=new EditText(this);day.setInputType(android.text.InputType.TYPE_CLASS_NUMBER);day.setText("5");day.setSaveEnabled(false);box.addView(day);
    phase=new Spinner(this);phase.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,new String[]{"planned","rescheduled","done"}));box.addView(phase);
    bind=button(box,"绑定本次实验端点",()->ask("确认绑定本次注入的合成服务？不会提交草稿。",()->run(()->{
      String message=pull(true); bound=true;return message;
    })));
    button(box,"清除实验本地副本",()->{if(!busy)ask("清空本机合成投影和草稿？",()->{
      state.delete();if(state.getBaseFile().exists()) {corrupt=true;paint("无法清除。");return;}
      bound=false;corrupt=false;savedLineage=null;records.clear();retired.clear();draft=null;confirmThrough=0;cursor=0;clientSeq=0;
      paint("已清空实验本地副本。");
    }); });
    sync=button(box,"同步合成日程",()->run(this::pull));
    confirm=button(box,"确认本地撤销",()->ask("确认已从本机投影清除？",()->run(this::ack)));
    stage=button(box,"建立草稿",()->prepare(false));
    revoke=button(box,"建立撤销草稿",()->prepare(true));
    send=button(box,"核对并提交",()-> { if(draft!=null) ask("确认提交此合成事件？\n"+draft.optString("subject"),()->run(this::submit)); });
    discard=button(box,"丢弃草稿",()-> {JSONObject old=draft;draft=null;try { persist();paint("草稿已丢弃。"); } catch(Exception ex){draft=old;paint("未能丢弃草稿。");}});
    network=button(box,"断线演练",()->{offline=!offline;paint(offline?"已断开；草稿不会发送。":"已恢复；不自动提交。");});
    paint("仅合成数据；独立于普通 Amadeus。");
  }
  Button button(LinearLayout box,String title,Runnable action) {Button b=new Button(this);b.setText(title);b.setOnClickListener(v->action.run());box.addView(b);return b;}
  void ask(String text,Runnable yes) {new AlertDialog.Builder(this).setMessage(text).setNegativeButton("返回",null).setPositiveButton("确认",(d,w)->yes.run()).show();}
  static boolean credential(String value){return value!=null&&value.matches("[A-Za-z0-9_-]{40,48}");}
  boolean endpoint(){return !corrupt&&id(lineage)&&(savedLineage==null||savedLineage.equals(lineage))&&port>1024&&port<65536&&id(epoch);}
  boolean configured(){return endpoint()&&credential(token);}
  void runPair(Job job){
    if(busy||offline||!pairing||!endpoint()||token!=null)return;
    busy=true;paint("正在联系本地合成配对服务……");
    executor.execute(()->{
      String status;
      try {status=job.call();}
      catch(Exception e){
        int code=e instanceof HttpRejected?((HttpRejected)e).status:0;
        if(code==401){claim=null;requestId=null;status="邀请或配对请求无效或已过期。";}
        else if(code==409)status="请求尚未获批或不可用，请在电脑端核对。";
        else status="未领取连接，可在恢复连接后重试。";
      }
      final String result=status;
      runOnUiThread(()->{if(!ended){busy=false;paint(result);}});
    });
  }
  void paint(String status) {
    StringBuilder out=new StringBuilder("P9 合成日程实验 · Android 真客户端\n").append(status);
    if(!bound)out.append("\n请显式绑定本次实验端点。未绑定时不显示缓存。");
    if(corrupt)out.append("\n本地合成副本异常，请显式清除后再绑定。");
    if(savedLineage!=null&&!savedLineage.equals(lineage))out.append("\n不接受自动跨实验切换。");
    if(bound)for(String key:topics) {
      JSONObject row=records.get(key);
      out.append("\n").append(key).append(": ");
      if(retired.contains(key)) out.append("已撤销");
      else if(row==null) out.append("暂无");
      else { JSONObject p=row.optJSONObject("payload");out.append("D+").append(p.optInt("day_offset")).append(" ").append(p.optString("phase")); }
    }
    if(pairing&&requestId!=null)out.append("\n请求编号：").append(requestId);
    if(pairing&&credential(token))out.append(writable?"\n权限：读写":"\n权限：只读");
    if(draft!=null&&writable)out.append("\n草稿待确认");
    if(confirmThrough>0)out.append("\n请先确认本地撤销");
    report.setText(out);
    boolean ready=configured()&&bound&&!busy;
    bind.setEnabled(configured()&&!busy&&!offline&&!bound);
    if(pairing){
      boolean canPair=endpoint()&&!busy&&!offline&&token==null;
      invitation.setEnabled(canPair);askPair.setEnabled(canPair);
      for(android.view.View view:Arrays.<android.view.View>asList(invitation,askPair,finishPair))
        view.setVisibility(token==null?android.view.View.VISIBLE:android.view.View.GONE);
      finishPair.setEnabled(canPair&&claim!=null);
      for(android.view.View view:Arrays.<android.view.View>asList(topic,day,phase,stage,revoke,send,discard))
        view.setVisibility(writable?android.view.View.VISIBLE:android.view.View.GONE);
    }
    sync.setEnabled(ready&&!offline&&confirmThrough==0);confirm.setEnabled(ready&&!offline&&confirmThrough>0);
    stage.setEnabled(writable&&ready&&draft==null&&confirmThrough==0);revoke.setEnabled(stage.isEnabled());
    send.setEnabled(writable&&ready&&!offline&&draft!=null&&confirmThrough==0);
    discard.setEnabled(writable&&!busy&&draft!=null);network.setEnabled(ready);
    network.setText(offline?"恢复连接":"断线演练");
  }
  void prepare(boolean remove) {
    if(!writable)return;
    try {
      String key=(String)topic.getSelectedItem();if(retired.contains(key))return;
      JSONObject body=new JSONObject().put("epoch",epoch).put("event_id",UUID.randomUUID().toString())
        .put("client_seq",clientSeq+1).put("subject",key).put("expected_revision",records.containsKey(key)?records.get(key).getInt("revision"):0)
        .put("op",remove?"revoke":"put");
      if(!remove) {
        int d=Integer.parseInt(day.getText().toString());if(d<0||d>31)throw new IllegalArgumentException();
        body.put("payload",new JSONObject().put("day_offset",d).put("phase",phase.getSelectedItem()));
      }
      draft=body;try {persist();} catch(Exception e){draft=null;throw e;} paint("草稿仅保存在本机实验副本，未发送。");
    } catch(Exception e){paint("请输入 0–31 的合成日偏移。");}
  }
  interface Job {String call() throws Exception;}
  void run(Job job) {
    if(busy||offline||!configured()) return;
    busy=true;paint("正在核对本机实验服务…");
    executor.execute(()->{
      String status;
      try {status=job.call();} catch (Exception e) {
        bound=false;
        if(e instanceof HttpRejected && ((HttpRejected)e).status==401) {
          if(pairing){token=null;writable=false;claim=null;requestId=null;}
          records.clear();draft=null;
          try {persist();} catch(Exception ignored){corrupt=true;}
          status="本次凭据已失效；已清除未授权的本地展示和草稿。";
        } else status="操作未确认；校验端点后重新绑定，草稿不会自动发送。";
      }
      final String result=status;
      runOnUiThread(()->{if(!ended){busy=false;paint(result);}});
    });
  }
  static final class HttpRejected extends IOException {
    final int status; HttpRejected(int status){this.status=status;}
  }
  static boolean id(String value){return value!=null&&value.matches("[a-fA-F0-9-]{32,36}");}
  boolean subject(String key){return Arrays.asList(topics).contains(key);}
  void persist() throws Exception {
    String owner=savedLineage==null?lineage:savedLineage;
    if(!id(owner))throw new IOException();
    JSONObject body=new JSONObject().put("lineage",owner).put("barrier",confirmThrough)
        .put("retired",new JSONArray(retired)).put("records",new JSONArray(records.values()))
        .put("draft",draft==null?JSONObject.NULL:draft);
    byte[] bytes=body.toString().getBytes("UTF-8");
    if(bytes.length>4096)throw new IOException();
    FileOutputStream file=state.startWrite();
    try {file.write(bytes);state.finishWrite(file);savedLineage=owner;}
    catch(Exception ex){state.failWrite(file);throw ex;}
  }
  void restore() throws Exception {
    byte[] bytes;
    try(InputStream in=state.openRead();ByteArrayOutputStream out=new ByteArrayOutputStream()){
      byte[] buf=new byte[512];int n;while((n=in.read(buf))!=-1){out.write(buf,0,n);if(out.size()>4096)throw new IOException();}
      bytes=out.toByteArray();
    } catch(FileNotFoundException e) {if(state.getBaseFile().exists())throw e;return;}
    JSONObject body=new JSONObject(new String(bytes,"UTF-8"));
    if(body.length()!=5||!body.has("draft"))throw new IOException();
    savedLineage=body.getString("lineage");confirmThrough=body.getInt("barrier");
    if(!id(savedLineage)||confirmThrough<0||confirmThrough>2000)throw new IOException();
    JSONArray tomb=body.getJSONArray("retired"), known=body.getJSONArray("records");
    if(tomb.length()>2||known.length()>2)throw new IOException();
    for(int i=0;i<tomb.length();i++){String key=tomb.getString(i);if(!subject(key)||!retired.add(key))throw new IOException();}
    for(int i=0;i<known.length();i++){
      JSONObject row=known.getJSONObject(i);String key=row.getString("subject");
      if(row.length()!=4||!subject(key)||retired.contains(key)||row.getInt("revision")<1||row.getInt("seq")<1||
        row.getInt("seq")>2000||!validPayload(row.getJSONObject("payload"))||records.put(key,row)!=null)throw new IOException();
    }
    if(!body.isNull("draft")){
      JSONObject row=body.getJSONObject("draft");String key=row.getString("subject"),op=row.getString("op");
      int base=row.getInt("expected_revision"),seq=row.getInt("client_seq");
      if(!subject(key)||retired.contains(key)||!id(row.getString("event_id"))||!id(row.getString("epoch"))
        ||base<0||base>2000||seq<1||seq>2000||!("put".equals(op)&&row.length()==7&&validPayload(row.getJSONObject("payload"))
        ||"revoke".equals(op)&&row.length()==6))throw new IOException();
      draft=row;
    }
  }
  boolean validPayload(JSONObject data) throws Exception {
    int day=data.getInt("day_offset");
    return data.length()==2&&day>=0&&day<=31&&Arrays.asList("planned","rescheduled","done").contains(data.getString("phase"));
  }
  JSONObject req(String path,JSONObject body) throws Exception {return request(path,body,true);}
  JSONObject request(String path,JSONObject body,boolean authorize) throws Exception {
    if(ended)throw new IOException();
    HttpURLConnection c=(HttpURLConnection)new URL("http://127.0.0.1:"+port+"/lab/p9/v0"+path).openConnection(Proxy.NO_PROXY);
    c.setInstanceFollowRedirects(false);c.setConnectTimeout(2500);c.setReadTimeout(3000);
    if(authorize)c.setRequestProperty("Authorization","Bearer "+token);
    try {
      if(body!=null) {
        byte[] raw=body.toString().getBytes("UTF-8");c.setRequestMethod("POST");c.setDoOutput(true);
        c.setFixedLengthStreamingMode(raw.length);c.setRequestProperty("Content-Type","application/json");
        try(OutputStream out=c.getOutputStream()){out.write(raw);}
      }
      int response=c.getResponseCode();if(response/100!=2)throw new HttpRejected(response);
      try(InputStream in=c.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){
        byte[] buf=new byte[1024];int n;while((n=in.read(buf))!=-1){out.write(buf,0,n);if(out.size()>65536)throw new IOException();}
        return new JSONObject(out.toString("UTF-8"));
      }
    } finally {c.disconnect();}
  }
  JSONObject checkedCheckpoint() throws Exception {
    JSONObject checkpoint=req("/checkpoint",new JSONObject().put("epoch",epoch));
    if(!"mobile-fixture".equals(checkpoint.getString("device")) ||
        !lineage.equals(checkpoint.getString("lineage")) ||
        (savedLineage!=null&&!savedLineage.equals(checkpoint.getString("lineage"))))
      throw new IOException();
    return checkpoint;
  }
  String pull() throws Exception { return pull(false); }
  String pull(boolean rebind) throws Exception {
    JSONObject checkpoint=checkedCheckpoint();
    if(rebind){confirmThrough=0;cursor=0;records.clear();}
    clientSeq=checkpoint.getInt("client_seq");
    if(draft!=null&&draft.optString("event_id").equals(checkpoint.optString("last_event_id")))draft=null;
    JSONArray blocked=checkpoint.getJSONArray("retired");
    for(int i=0;i<blocked.length();i++)retire(blocked.getString(i));
    persist();
    for(int pages=0;pages<32;pages++){
      JSONObject page=req("/sync?epoch="+epoch+"&after="+cursor+"&limit=64",null);
      JSONArray list=page.getJSONArray("records");
      if("revocations".equals(page.getString("kind"))){
        for(int i=0;i<list.length();i++){
          JSONObject row=list.getJSONObject(i);retire(row.getString("subject"));confirmThrough=row.getInt("seq");
        }
        persist();
        return "本机已清除撤销项目；等待确认。";
      }
      for(int i=0;i<list.length();i++){
        JSONObject row=list.getJSONObject(i);String key=row.getString("subject");
        if(Arrays.asList(topics).contains(key)&&!retired.contains(key))records.put(key,row);
      }
      cursor=page.getInt("next_after");if(!page.getBoolean("more"))break;
    }
    persist();
    return "同步完成。";
  }
  void retire(String key){retired.add(key);records.remove(key);if(draft!=null&&key.equals(draft.optString("subject")))draft=null;}
  String ack() throws Exception {
    checkedCheckpoint();
    JSONObject accepted=req("/sync/ack",new JSONObject().put("epoch",epoch).put("through",confirmThrough));
    if(accepted.getInt("acknowledged")!=confirmThrough)throw new IOException();
    confirmThrough=0;persist();return "已确认本地撤销；可继续普通同步。";
  }
  String submit() throws Exception {
    if(!writable)throw new IOException();
    JSONObject requested=draft;
    pull();
    if(confirmThrough>0)return "请先确认本地撤销；未提交草稿。";
    if(draft==null)return "草稿已处理或来源已撤销。";
    String key=requested.getString("subject");
    int current=records.containsKey(key)?records.get(key).getInt("revision"):0;
    if(current!=requested.getInt("expected_revision"))return "原修订变化：未提交，也未自动改写草稿。请丢弃并重新建立。";
    // Only this explicit action may translate the bound epoch and current
    // client sequence. Preserve the original expected revision and event ID.
    JSONObject body=new JSONObject(requested.toString()).put("epoch",epoch).put("client_seq",clientSeq+1);
    req("/events",body);draft=null;persist();pull();
    return confirmThrough>0?"已提交；请确认本地撤销。":"合成事件已提交。";
  }
  @Override protected void onDestroy(){ended=true;executor.shutdownNow();super.onDestroy();}
}
