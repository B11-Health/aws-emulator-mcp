from PIL import Image,ImageDraw,ImageFont
from pathlib import Path
import os,sys
p=Path(sys.argv[1] if len(sys.argv)>1 else 'self-heal.png');im=Image.new('RGB',(1200,630),'#0C1725');d=ImageDraw.Draw(im)
def font(n,b=False):return ImageFont.truetype(str((Path('C:/Windows/Fonts')/('segoeuib.ttf' if b else 'segoeui.ttf')) if os.name=='nt' else (Path('/usr/share/fonts/truetype/dejavu')/('DejaVuSans-Bold.ttf' if b else 'DejaVuSans.ttf'))),n)
def t(x,y,s,n=21,c='#EAF2FA',b=False):d.text((x,y),s,font=font(n,b),fill=c)
def panel(x,y,w,h,head,num,sub,c):
 d.rounded_rectangle((x,y,x+w,y+h),radius=16,fill='#182C41',outline='#39546C',width=2);t(x+19,y+15,head,20,'#AEC3DA',True);t(x+19,y+47,num,55,c,True);t(x+19,y+119,sub,18,'#B6C7D8')
def arrow(x,y):d.line((x,y,x+28,y),fill='#7C9DB5',width=3);d.polygon([(x+28,y-7),(x+41,y),(x+28,y+7)],fill='#7C9DB5')
t(45,31,'SELF-HEALING CLOUD APPLICATION LAB',21,'#72D8E7',True);t(45,66,'The caller never came back.',51,'#F6FAFF',True);t(47,134,'AWS Emulator MCP  •  signed native build  •  fixed synthetic contract',22,'#A2B8D0')
for x,head,num,sub,col in [(45,'CALLER','1','Submission / no retry','#70DBEA'),(335,'FAILURE','4','Actual worker exits','#FF8C7E'),(625,'RECOVERY','4','Concurrent workers','#F9C273'),(915,'BUSINESS','1','Durable fulfillment','#6BE6A8')]:panel(x,198,240,170,head,num,sub,col)
for x in (291,581,871):arrow(x,280)
# Lower proof strip
for x,w,head,sub,col in [(45,345,'DynamoDB','Atomic order + outbox','#70DCEA'),(427,345,'SQS','2 physical messages','#F9C273'),(809,345,'DynamoDB','1 ledger + effect','#6BE6A8')]:
 d.rounded_rectangle((x,410,x+w,493),radius=12,fill='#16283C',outline='#345169',width=2);t(x+17,422,head,23,col,True);t(x+17,456,sub,20,'#B6C7DA')
for x in (393,775):d.line((x,451,x+22,451),fill='#7598BA',width=3);d.polygon([(x+22,444),(x+31,451),(x+22,458)],fill='#7598BA')
d.line((45,517,1155,517),fill='#345169',width=2);t(45,535,'34 / 34 checks passed',27,'#6BE6A8',True);t(485,535,'1 of 4 lease claims won',27,'#F0F5FC',True);t(45,576,'Local reliability gate only. No production AWS parity or deployment approval.',18,'#9EB4CA')
im.save(p);print(p,im.size)
