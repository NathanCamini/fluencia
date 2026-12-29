import sys,time; sys.path.insert(0,".")
from pydantic import BaseModel, Field
import app.llm as L; from app.config import load_config; from app import prompts, providers
cfg=load_config(); llm=L.LLM(cfg); url=cfg.ollama_url
class B(BaseModel):
    sense: str
    translation: str
EXTRA="\n\nAntes de traduzir, preencha sense: se a frase tiver expressão idiomática ou sentido figurado, diga em poucas palavras o que ela quer dizer de verdade; se não tiver, deixe vazio. Depois traduza por esse sentido."
S=[("inglês","The old man looked at the boy.","“Don’t pull my leg,” he said, bursting into laughter."),("inglês","","She let the cat out of the bag before the party."),("inglês","He was tired.","It was raining cats and dogs, so we called it a day."),("inglês","","He kicked the bucket last winter, poor fellow."),("inglês","","“Break a leg!” shouted Tom from the wings."),("inglês","","The house stood on a slight rise just on the edge of the village."),("inglês","","He looked after his mother until she passed away."),
("alemão","","Ich verstehe nur Bahnhof, sagte er und gab auf."),("alemão","","Er hat ihr einen Bären aufgebunden."),("francês","","Il pleuvait des cordes et j’avais le cafard."),("espanhol","","No tenía pelos en la lengua y siempre metía la pata."),("russo","","Он вешал ей лапшу на уши, а она молчала."),("italiano","","In bocca al lupo!, gridò la madre.")]
for m in ("gemma4:e2b-it-qat","gemma4:e4b-it-qat"):
    p=providers.Ollama(url,m); llm.translator=p; p.warm_up(); print("\n=====",m)
    for lang,b,t in S:
        s=time.time(); a=llm.translate(t,lang,b,""); d=time.time()-s; s=time.time()
        r=p.json(prompts.TRANSLATE_SYSTEM.format(language=lang,native=cfg.native_name)+EXTRA,prompts.TRANSLATE_USER.format(text=t,before=b,after=""),B,0.2,300); d2=time.time()-s
        print(f"\n[{lang}] {t}\n  A {a} ({d:.1f}s)\n  B {r.translation} ({d2:.1f}s) <{r.sense}>")
print("\n===== analise e4b"); llm.realtime=providers.Ollama(url,"gemma4:e4b-it-qat")
for lang,t,tr in (("alemão","Sie rief ihre Mutter an und bat sie, sofort zu kommen.","Ela ligou para a mãe e pediu que viesse imediatamente."),("inglês","He picked the letter up, folded it carefully and put it away.","Ele pegou a carta, dobrou-a com cuidado e a guardou.")):
    s=time.time(); an=llm.analyze(t,lang,tr); print(t,f"({time.time()-s:.1f}s)"); [print("  ",e.words,e.kind,e.meaning) for e in an.expressions]; print("  ",an.tips,an.vocabulary)
print("fim")
