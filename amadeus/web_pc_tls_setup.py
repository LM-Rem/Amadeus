"""Explicit offline browser certificate kit for one PC. No installation, trust changes or listener."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import ssl
import subprocess
from tempfile import TemporaryDirectory

from .p9_pilot import preferred_directory, regular
from .web_lan import selected_address
from .web_live_preview import _find_openssl


def prepare(directory, *, address="127.0.0.1", days=365, openssl=None):
    address=selected_address(address,allow_lan=address!="127.0.0.1")
    if type(days) is not int or not 7<=days<=365:
        raise ValueError("certificate_lifetime_refused")
    target=Path(directory)
    if not target.is_absolute() or target.resolve()!=target or not target.name or target.name.rstrip(" .")!=target.name:
        raise ValueError("absolute_new_tls_directory_required")
    preferred_directory(target.parent)
    if os.path.lexists(target):raise FileExistsError("new_tls_directory_required")
    command=openssl or _find_openssl()
    if type(command) is not str or not Path(command).is_absolute() or not Path(command).is_file():
        raise ValueError("explicit_local_openssl_required")
    target.mkdir(mode=0o700)
    preferred_directory(target)
    # Do not retain a CA signing key after this single leaf. No browser or OS trust store operation.
    # Everything temporary lives under the newly-created directory, never a supplied private-key path.
    def run(work,*args):
        subprocess.run([command,*args],cwd=work,check=True,stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=40,
                       creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    with TemporaryDirectory(prefix="one-leaf-",dir=target) as d:
        work=Path(d)
        run(work,"req","-x509","-newkey","rsa:3072","-nodes","-days",str(days),
            "-subj","/CN=Amadeus PC Browser CA","-addext","basicConstraints=critical,CA:TRUE,pathlen:0",
            "-addext","keyUsage=critical,keyCertSign,cRLSign","-addext","subjectKeyIdentifier=hash",
            "-keyout","ca.key","-out","ca.pem")
        run(work,"req","-newkey","rsa:2048","-nodes","-subj","/CN=Amadeus PC Browser",
            "-keyout","server.key","-out","server.csr")
        sans="IP:127.0.0.1"+(f",IP:{address}" if address!="127.0.0.1" else "")
        (work/"leaf.ext").write_text("subjectAltName="+sans+"\nbasicConstraints=critical,CA:FALSE\n"
            "keyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n"
            "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n",encoding="ascii")
        run(work,"x509","-req","-in","server.csr","-CA","ca.pem","-CAkey","ca.key","-CAcreateserial",
            "-out","server.pem","-days",str(days),"-extfile","leaf.ext")
        for host in {"127.0.0.1",address}:
            run(work,"verify","-CAfile","ca.pem","-purpose","sslserver","-verify_ip",host,"server.pem")
        sslctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        sslctx.load_cert_chain(work/"server.pem",work/"server.key",password=lambda:"")
        del sslctx
        for name in ("server-ca.pem","server.pem","server.key"):
            source=work/("ca.pem" if name=="server-ca.pem" else name)
            payload=regular(source,32768,private=name=="server.key").read_bytes()
            fd=os.open(target/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"wb") as stream:stream.write(payload)
    ca=target/"server-ca.pem"
    digest=hashlib.sha256(ssl.PEM_cert_to_DER_cert(ca.read_text(encoding="ascii"))).hexdigest()
    return {"address":address,"days":days,"caSha256":digest,"ca":str(ca),
            "cert":str(target/"server.pem"),"key":str(target/"server.key"),"trustInstalled":False}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",required=True,help="新建本机私有目录（绝对路径）")
    p.add_argument("--address",default="127.0.0.1",help="明确的本机 RFC1918 地址或回环地址")
    p.add_argument("--days",type=int,default=365)
    p.add_argument("--openssl",help="本机 OpenSSL 可执行文件绝对路径")
    args=p.parse_args(argv)
    try:result=prepare(args.out,address=args.address,days=args.days,openssl=args.openssl)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
        p.exit(2,"证书准备失败；未调整浏览器或系统信任。请使用尚不存在的专用私有目录及明确地址。\n")
    print(json.dumps(result,ensure_ascii=False))

if __name__=="__main__":main()
