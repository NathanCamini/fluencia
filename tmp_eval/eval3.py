import sys,time,json,urllib.request; sys.path.insert(0,".")
import app.llm as L; from app.config import load_config; from app import prompts, providers
from app.providers import _shape
cfg=load_config(); llm=L.LLM(cfg); url=cfg.ollama_url; model=sys.argv[1]
S=[("inglês","en","The old man looked at the boy.","“Don’t pull my leg,” he said, bursting into laughter."),("inglês","en","","She let the cat out of the bag before the party."),("inglês","en","He was tired.","It was raining cats and dogs, so we called it a day."),
("inglês","en","","“Break a leg!” shouted Tom from the wings."),("inglês","en","","The house stood on a slight rise just on the edge of the village."),
("inglês","en","","It was a bright cold day in April, and the clocks were striking thirteen."),
("inglês","en","Elizabeth had been obliged, by the scarcity of gentlemen, to sit down for two dances.","She is tolerable, but not handsome enough to tempt me; I am in no humour at present to give consequence to young ladies who are slighted by other men."),
("inglês","en","","He had half a mind to turn back, but the thought of facing her empty-handed kept him going."),
("alemão","de","","Er hat ihr einen Bären aufgebunden."),("alemão","de","","Ich verstehe nur Bahnhof, sagte er und gab auf."),("francês","fr","","Il pleuvait des cordes et j’avais le cafard."),("espanhol","es","","No tenía pelos en la lengua y siempre metía la pata."),("russo","ru","","Он вешал ей лапшу на уши, а она молчала."),("francês","fr","","Longtemps, je me suis couché de bonne heure.")]
p=providers.Ollama(url,model); providers.LOCAL_TIMEOUT=900; t0=time.time(); p.warm_up(); print("=====",model,"carregou em %.0fs"%(time.time()-t0),flush=True)
for lang,code,b,t in S:
    s=time.time()
    try:
        if model.startswith("translategemma"):
            q=f"You are a professional {lang} ({code}) to Portuguese (pt-BR) translator. Your goal is to accurately convey the meaning and nuances of the original text while adhering to Portuguese grammar, vocabulary, and cultural sensitivities.\nProduce only the Portuguese translation, without any additional explanations or commentary. Please translate the following {lang} text into Portuguese:\n\n\n{t}"
            r=json.load(urllib.request.urlopen(urllib.request.Request(url+"/api/chat",data=json.dumps({"model":model,"stream":False,"messages":[{"role":"user","content":q}],"options":{"temperature":.2,"num_ctx":4096}}).encode()),timeout=900)); a=r["message"]["content"].strip()
        else:
            llm.translator=p; a=llm.translate(t,lang,b,"")
    except Exception as e: a="ERRO "+repr(e)[:200]
    print(f"[{code}] {t}\n    {a}  ({time.time()-s:.1f}s)",flush=True)
print(urllib.request.urlopen(url+"/api/ps").read().decode()[:400]); print("fim")
