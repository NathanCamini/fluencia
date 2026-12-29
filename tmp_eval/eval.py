import sys,time,os; sys.path.insert(0,".")
from app.config import load_config; from app.llm import LLM, describe_error; from app.reading.segment import words, locate
llm=LLM(load_config()); llm.warm_up()
S=[("inglês","The letter lay on the table.","Mr. Smith had given up hope of ever finding his way back home.","He sat down."),
("inglês","","He picked the letter up, folded it carefully and put it away.",""),
("inglês","The old man looked at the boy.","“Don’t pull my leg,” he said, bursting into laughter.",""),
("inglês","Alice was beginning to get very tired of sitting by her sister on the bank.","Once or twice she had peeped into the book her sister was reading, but it had no pictures or conversations in it.",""),
("inglês","","It was a bright cold day.",""),
("inglês","","Chapter One",""),
("alemão","Es war spät.","Sie rief ihre Mutter an und bat sie, sofort zu kommen.",""),
("alemão","","Als Gregor Samsa eines Morgens aus unruhigen Träumen erwachte, fand er sich in seinem Bett zu einem ungeheuren Ungeziefer verwandelt.",""),
("russo","","Все счастливые семьи похожи друг на друга, каждая несчастливая семья несчастлива по-своему.",""),
("francês","","Longtemps, je me suis couché de bonne heure.",""),
("espanhol","","Se dio cuenta de que había echado de menos a su hermano.","")]
bad=0
for lang,b,t,a in S:
    try:
        s=time.time(); tr=llm.translate(t,lang,b,a); d1=time.time()-s; s=time.time(); an=llm.analyze(t,lang,tr); d2=time.time()-s
    except Exception as e: print("##",lang,t,"-> ERRO",describe_error(e)); bad+=1; continue
    w=words(t); print(f"\n## [{lang}] {t}\n   PT: {tr}   ({d1:.1f}s / {d2:.1f}s)")
    for e in an.expressions: print("   EXP",e.words,"->",[w[i].text for i in locate(e.words,w)] or "NAO ACHOU",e.kind,"|",e.meaning)
    for x in an.tips: print("   DICA",x)
    for x in an.examples: print("   EX",x.text,"=",x.translation)
    print("   VOC","; ".join(f"{v.word} ({v.lemma}): {v.meaning}" for v in an.vocabulary))
print("erros",bad)
