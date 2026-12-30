"""Servidor que responde como o Ollama. python fake_ollama.py PORTA"""
import json,sys,time,threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
log=[]; conf={"delay":0.03,"down":False,"badjson":set(),"models":["gemma4:e2b-it-qat"]}
def answer(b):
    props=b["format"]["properties"]; user=b["messages"][-1]["content"]
    if "topic" in props: return {"topic":"minhas férias na Bahia","language_code":"en","language_name":"inglês"}
    if "question" in props: return {"question":"What was the best part?","continuation_1":"The best part was…","continuation_2":"After that, we left."}
    if "corrected" in props:
        t=user.split("<texto>\n")[1].split("\n</texto>")[0]
        return {"corrected":t.replace("I have went","I went"),"explanation":"Com tempo definido, use o passado simples.","translation":"PT: "+t}
    if "notes" in props: return {"translation":"PT: "+user.split("<texto>\n")[1].split("\n</texto>")[0],"notes":"Nota de uso."}
    if "translation" in props:
        t=user.split("<frase>")[1].split("</frase>")[0]
        return {"translation":"PT: "+t}
    t=user.split("<frase>")[1].split("</frase>")[0]
    ex=[{"words":["given","up"],"kind":"phrasal_verb","meaning":"Desistir de algo."},{"words":["given up hope of"],"kind":"collocation","meaning":"Perder a esperança de algo. Depois de “of”, use o verbo com -ing."},{"words":["finding his way back home"],"kind":"idiom","meaning":"Achar o caminho de casa."}] if "given up" in t else [{"words":["palavra inexistente"],"kind":"idiom","meaning":"x"}]
    return {"expressions":ex,"tips":["“Had given” é o past perfect: algo anterior a outro momento do passado."],"examples":[{"text":"She has given up smoking.","translation":"Ela parou de fumar."}],"vocabulary":[{"word":"hope","lemma":"hope","meaning":"esperança"},{"word":"finding","lemma":"find","meaning":"encontrar"}]}
class S(BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def out(s,b,code=200): s.send_response(code); s.send_header("content-length",str(len(b))); s.end_headers(); s.wfile.write(b)
    def do_GET(s): s.out(json.dumps({"models":[{"name":n,"size":10,"size_vram":10} for n in conf["models"]]}).encode())
    def do_POST(s):
        b=json.loads(s.rfile.read(int(s.headers["content-length"])) or b"{}")
        if conf["down"]: return s.out(b'{"error":"boom"}',404)
        if s.path=="/api/pull":
            time.sleep(conf["delay"]*10); conf["models"].append(b["model"]); return s.out(b'{"status":"pulling","completed":5,"total":10}\n{"status":"success"}\n')
        if not b.get("messages"): return s.out(b'{"done":true,"done_reason":"load"}\n')
        time.sleep(conf["delay"]); log.append(b)
        out=json.dumps(answer(b)) if "format" in b else "## Visão geral\nBom trabalho.\n\n## Erros a corrigir\nLast summer ~~I have went~~ **I went**\n\nUse o passado simples."
        if any(x in b["messages"][-1]["content"] for x in conf["badjson"]): out="não sei"
        s.out((json.dumps({"message":{"content":out},"done":False})+"\n"+json.dumps({"message":{"content":""},"done":True,"done_reason":"stop"})+"\n").encode())
def serve(port=0):
    srv=ThreadingHTTPServer(("127.0.0.1",port),S); threading.Thread(target=srv.serve_forever,daemon=True).start(); return srv
if __name__=="__main__": ThreadingHTTPServer(("127.0.0.1",int(sys.argv[1])),S).serve_forever()
