import sys
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A5
def make(path):
    c=canvas.Canvas(path,pagesize=A5); c.setTitle("The Long Road"); W,H=A5
    def lines(ls,y,size=11,x=50,indent=False):
        c.setFont("Times-Roman",size)
        for i,l in enumerate(ls): c.drawString(x+(18 if indent and i==0 else 0),y,l); y-=size*1.35
        return y
    c.setFont("Times-Bold",18); c.drawString(50,H-70,"Chapter One")
    y=lines(["Mr. Smith had given up hope of ever finding his way back","home. He picked the letter up, folded it carefully and put it","away. “Really?” he asked. The road was empty and the unfor-","tunate traveller kept on walking, because it was all he knew."],H-110)
    y=lines(["Yes. It turned out that the old house still stood on the hill, and","somebody had left a light burning in the window. He knocked","twice and waited for the door to"],y-2,indent=True)
    c.setFont("Times-Roman",9); c.drawString(W/2,30,"12"); c.showPage()
    y=lines(["open. Nobody came. After a while he sat down on the steps and","looked at the stars, as he used to do when he was a child."],H-60)
    y=lines(["“You must be hungry,” said a voice behind him. It was a","woman he had never seen before."],y-2,indent=True)
    c.setFont("Times-Roman",9); c.drawString(W/2,30,"13"); c.showPage(); c.save()
if __name__=="__main__": make(sys.argv[1])
