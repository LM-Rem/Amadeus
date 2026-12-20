"""Export a single offline scoring page; validate returned ballots before unblinding."""
import argparse
import base64
import csv
import hashlib
import json
import re
from html import escape
from . import benchmark as b

# Fixed code only. No network, persistent browser storage or spreadsheet formulas.
SCRIPT = r"""document.querySelector('#save').addEventListener('click', () => {
 const table = [...document.querySelectorAll('fieldset')];
 const rows = [document.body.dataset.fields.split('|')];
 for (const box of table) {
   const vals = [...box.querySelectorAll('[data-col]')].map(e=>e.value.trim());
   rows.push([document.body.dataset.token,box.dataset.q,...vals]);
 }
 const text=JSON.stringify({format:'amadeus-blind-v1',rows});
 const url=URL.createObjectURL(new Blob([text],{type:'application/json;charset=utf-8'}));
 const a=document.createElement('a'); a.href=url; a.download='returned-'+document.body.dataset.token+'.json';
 a.click(); setTimeout(()=>URL.revokeObjectURL(url),10000);
 document.querySelector('#notice').textContent='已请求保存选票。请确认下载已完成，再关闭此页。';
});"""


def safe_paths(folder, *names):
    for name in names:
        p = folder/name
        if p.resolve() != p:
            raise ValueError("拒绝重定向的评测路径。")


def write_new(path, data):
    with path.open("xb") as f:
        f.write(data)


def control(label, options=None):
    key=escape(label,quote=True)
    if options is None:
        field=f'<input data-col="{key}" aria-label="{key}" maxlength="16000">'
    else:
        opts="".join(f"<option>{escape(v)}</option>" for v in ["",*options])
        field=f'<select data-col="{key}" aria-label="{key}">{opts}</select>'
    return f"<label>{key} {field}</label> "


def export(folder):
    safe_paths(folder,"review/review.html","sealed/key.json","source.json","offline-review.html")
    key=b.read(folder/"sealed/key.json")
    token=key["token"]
    if not re.fullmatch("[0-9a-f]{20}",token):
        raise ValueError("无效轮次码。")
    b.evaluate(folder, ballot_bytes=b.to_csv(b.blank_votes(token)).encode())  # check original commitments
    if all(answer is None for case in b.read(folder/"source.json")["cases"] for answer in case["answers"]):
        raise ValueError("没有可评的供样，保留缺测回执。")
    page=(folder/"review/review.html").read_text("utf-8")
    digest64=base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()
    page=page.replace("style-src &#39;unsafe-inline&#39;",f"style-src &#39;unsafe-inline&#39;; script-src &#39;sha256-{digest64}&#39;")
    page=page.replace("<h1>",f'<body data-fields="{"|".join(b.FIELDS)}" data-token="{token}"><h1>',1)
    page=page.replace("仅在同目录 ballot.csv 填票；不需联网。","直接在下方填票，页末保存 JSON 后交回。未评可以整题留空。关闭页面不会保存草稿；不需联网。")
    parts=page.split("</section>")
    if len(parts)!=9:raise ValueError("未识别的盲页版本。")
    for i,part in enumerate(parts[:-1]):
        controls=control("偏好",["A","B","相当","都不喜欢","无效"])
        for side in "AB":
            controls+="<p>"+"".join(control(side+k,list("12345")) for k in b.METRICS)
            controls+=control(side+"风险")+control(side+"原句")+"</p>"
        parts[i]=part+f'<fieldset data-q="{i+1}"><legend>第 {i+1} 题选票</legend>{controls}</fieldset></section>'
    page="".join(parts).replace("</html>",f'<button id="save" type="button">保存选票 JSON</button> <output id="notice"></output><script>{SCRIPT}</script></body></html>')
    dest=folder/"offline-review.html"
    write_new(dest,page.encode())
    return dest


def receive(folder):
    safe_paths(folder,"review/review.html","sealed/key.json","source.json","returned.json","ballot-receipt.json")
    src=b.read(folder/"source.json")
    if not any(v is not None for c in src["cases"] for v in c["answers"]):
        raise ValueError("没有可评的供样，不接收或计分。")
    with (folder/"returned.json").open("rb") as f:data=f.read(2_000_001)
    if len(data)>2_000_000:raise ValueError("票表超过大小限制。")
    obj=json.loads(data.decode("utf-8-sig"))
    if not isinstance(obj,dict) or set(obj)!={"format","rows"} or obj["format"]!="amadeus-blind-v1":
        raise ValueError("非盲评回票格式。")
    rows=obj["rows"]
    if (not isinstance(rows,list) or len(rows)!=9 or rows[0]!=b.FIELDS
        or any(not isinstance(row,list) or len(row)!=len(b.FIELDS)
               or not all(isinstance(v,str) for v in row) for row in rows[1:])):
        raise ValueError("回票行列错误。")
    csv_data=b.to_csv([dict(zip(b.FIELDS,row)) for row in rows[1:]]).encode()
    result=b.evaluate(folder,ballot_bytes=csv_data)
    result["导回文件SHA256"]=b.digest(data)
    if not result["逐题审计"]:raise ValueError("尚未填写任一题，不封存空票。")
    if src["origin"]=="synthetic-demo":
        result={"来源":"synthetic-demo","轮次码":result["轮次码"],"导回文件SHA256":b.digest(data),
                "已核对行数":len(result["逐题审计"]),"说明":"演练回执；零真实供样，不产生人格成绩。"}
    path=folder/"ballot-receipt.json"
    write_new(path,b.js(result).encode())
    return path


def main(argv=None):
    parser=argparse.ArgumentParser(description="离线单文件盲评与交卷；仅导出盲页，评分回执仅供供样方复核。")
    parser.add_argument("operation",choices=("export","receive"));parser.add_argument("name")
    args=parser.parse_args(argv)
    try:
        folder=b.root_for(args.name)
        print((export if args.operation=="export" else receive)(folder))
    except (OSError,ValueError,KeyError,TypeError,csv.Error) as exc:parser.error(str(exc))


if __name__=="__main__":main()
