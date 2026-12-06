"""Isolated Docker acceptance; no paid AI calls, real customer data or public ports.

Own random project/volumes only; cleanup always removes its own resources. Run after
bootstrap/build. This starts the real stack on loopback ports 18080/18443 and briefly
replaces only the RAG upstream with a labeled SSE fixture for proxy verification.
"""
from __future__ import annotations
import argparse
import http.client
import json
from pathlib import Path
import socket
import ssl
import subprocess
import time
import uuid
import yaml

DEPLOY=Path(__file__).resolve().parent
REPO=DEPLOY.parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=REPO/"backend/.pytest_production_audit_tmp/smoke")
    args=parser.parse_args();out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    project="ai-final-audit-"+uuid.uuid4().hex[:8]
    base=yaml.safe_load((DEPLOY/"docker-compose.yml").read_text(encoding="utf-8"))
    override=out/"override.yml"
    # Private test subnet and loopback ports: never collide with a stack already running on this host.
    command=[v.replace("172.30.10.2","10.253.210.2") for v in base["services"]["rag-backend"]["command"]]
    text=("services:\n  gateway:\n    ports: !override [\"127.0.0.1:18080:80\", \"127.0.0.1:18443:443\"]\n"
          "    networks:\n      rag_edge:\n        ipv4_address: 10.253.210.2\n"
          "  rag-backend:\n    command: "+json.dumps(command)+"\n"
          "networks:\n  rag_edge:\n    ipam:\n"
          "      config: !override [{subnet: 10.253.210.0/24, ip_range: 10.253.210.128/25}]\n")
    override.write_text(text,encoding="utf-8")
    compose=["docker","compose","--env-file",str(DEPLOY/".env"),"-p",project,
             "-f",str(DEPLOY/"docker-compose.yml"),"-f",str(override)]
    report={"project":project,"checks":{},"paid_ai_calls":False}
    checks=report["checks"]
    def run(command,*,data=None,timeout=240,check=True):
        result=subprocess.run(command,input=data,text=True,capture_output=True,timeout=timeout,encoding="utf-8",errors="replace")
        if check and result.returncode:
            # Docker logs contain no configured plaintext secret values.
            raise RuntimeError("Command failed: "+" ".join(command[:5])+"\n"+result.stderr[-2000:]+result.stdout[-2000:])
        return result
    def dc(*args,**kwargs):return run(compose+list(args),**kwargs)
    def wait(function,name,timeout=90):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            try:
                value=function()
                if value:return value
            except (OSError,http.client.HTTPException,AssertionError):pass
            time.sleep(.5)
        raise TimeoutError(name)
    tls=ssl.create_default_context(cafile=str(DEPLOY/"tls/local-ca.crt"))
    class HTTPS(http.client.HTTPSConnection):
        def connect(self):
            raw=socket.create_connection(("127.0.0.1",18443),timeout=10)
            self.sock=self._context.wrap_socket(raw,server_hostname=self.host)
    def request(host,path,method="GET",body=None,headers=None):
        c=HTTPS(host,18443,context=tls,timeout=10)
        c.request(method,path,body=body,headers=headers or {})
        response=c.getresponse();data=response.read()
        result=(response.status,dict(response.getheaders()),data)
        c.close();return result
    fixture=project+"-sse-fixture"
    created=False
    try:
        dc("config","--quiet")
        created=True
        dc("up","-d","--no-build","--wait","--wait-timeout","240",timeout=300)
        checks["stack_started"]=True
        # The actual non-root API and web images are serving before fixture substitution.
        wait(lambda:request("api-rag.localhost","/health")[0]==200,"api-rag.localhost health")
        assert request("rag.localhost","/")[0]==200
        checks["real_api_and_web_health"]=True
        h=http.client.HTTPConnection("127.0.0.1",18080,timeout=10)
        h.request("GET","/hello?x=1",headers={"Host":"rag.localhost"})
        response=h.getresponse()
        assert response.status==308 and response.getheader("Location")=="https://rag.localhost/hello?x=1"
        h.close();checks["http_redirect"]=True
        c=HTTPS("api-rag.localhost",18443,context=tls)
        c.request("GET","/health",headers={"Host":"rag.localhost"})
        assert c.getresponse().status==421;c.close();checks["sni_host_mismatch_rejected"]=True
        try:
            with socket.create_connection(("127.0.0.1",18443),timeout=5) as raw:
                with ssl._create_unverified_context().wrap_socket(raw,server_hostname="unknown.invalid"):pass
            raise AssertionError("unknown SNI accepted")
        except ssl.SSLError:checks["unknown_sni_rejected"]=True
        assert request("api-rag.localhost","/metrics")[0]==404
        checks["metrics_not_public"]=True
        # Strict streaming/header behavior is tested with an explicitly synthetic upstream.
        dc("stop","rag-backend")
        run(["docker","run","-d","--name",fixture,"--network",project+"_rag_edge","--network-alias","rag-backend",
             "--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
             "--mount",f"type=bind,src={DEPLOY/'smoke_asgi.py'},dst=/app/smoke_asgi.py,readonly",
             "--entrypoint","uvicorn","ai-systems-rag:audited","smoke_asgi:app","--host","0.0.0.0","--port","8000","--no-access-log"])
        wait(lambda:request("api-rag.localhost","/headers")[0]==200,"Nginx DNS recreate",timeout=45)
        data=json.loads(request("api-rag.localhost","/headers",headers={"X-Forwarded-For":"192.0.2.99","X-Forwarded-Proto":"http"})[2])
        assert data["x-forwarded-for"]!="192.0.2.99" and data["x-forwarded-proto"]=="https"
        checks["forwarded_headers_overwritten"]=True
        connection=HTTPS("api-rag.localhost",18443,context=tls)
        connection.request("GET","/chat/synthetic",headers={"Accept-Encoding":"gzip"})
        stream=connection.getresponse();start=time.monotonic()
        assert stream.status==200 and stream.getheader("Content-Encoding") is None
        assert stream.readline()==b"data: first\n"
        first=time.monotonic()-start
        assert stream.readline()==b"\n" and stream.readline()==b"data: second\n"
        second=time.monotonic()-start
        assert first<.8 and second>=1.0
        stream.read();connection.close()
        checks["sse_unbuffered"]={"first_frame_seconds":round(first,4),"second_frame_seconds":round(second,4)}
        css=request("api-rag.localhost","/style.css",headers={"Accept-Encoding":"gzip"})
        assert css[1].get("Content-Encoding")=="gzip"
        checks["normal_gzip_enabled"]=True
        run(["docker","rm","-f",fixture]);dc("start","rag-backend")
        wait(lambda:request("api-rag.localhost","/health")[0]==200,"real RAG restored",timeout=60)
        checks["docker_dns_recreate_recovery"]=True
        dc("exec","-T","gateway","nginx","-t","-c","/tmp/nginx.conf")
        dc("exec","-T","gateway","logrotate","--force","--state","/var/log/nginx/.logrotate-state","/etc/logrotate.d/ai-systems")
        dc("kill","-s","HUP","gateway")
        wait(lambda:request("api-rag.localhost","/health")[0]==200,"Nginx reload")
        dc("exec","-T","gateway","sh","-ec", "! grep -q 'Operation not permitted' /var/log/nginx/error.log")
        checks["nginx_config_and_log_rotation"]=True
        checks["nginx_hup_and_worker_signals"]=True
        report["status"]="passed"
    except BaseException as exc:
        report["status"]="failed";report["error"]=str(exc)[-3500:]
        if created:
            logs=dc("logs","--no-color","--tail","60",check=False)
            (out/"containers.log").write_text(logs.stdout+logs.stderr,encoding="utf-8")
        raise
    finally:
        run(["docker","rm","-f",fixture],check=False)
        if created:
            result=dc("down","--volumes","--remove-orphans",check=False,timeout=120)
            report["cleanup"]={"owned_project_removed":result.returncode==0}
        (out/"results.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
        print(json.dumps({"status":report.get("status"),"checks":len(checks),"report":str(out/"results.json")}))


if __name__=="__main__":main()
