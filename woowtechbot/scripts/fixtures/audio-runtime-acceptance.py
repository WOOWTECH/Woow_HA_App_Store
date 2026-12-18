import hashlib,json,math,re,subprocess,wave
from pathlib import Path
import numpy as np
root=Path('/tmp/audio-fixture');root.mkdir()
ffmpeg='/opt/omb-tools/bin/ffmpeg';ffprobe='/opt/omb-tools/bin/ffprobe'
def run(args):return subprocess.run(args,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True).stdout
report={'image':'sha256:447bffad2b5014ba0adab4dd9d37bcd1536b04efbfb07f45f5b43e086bf61b2d','scope':'Isolated rc.28; synthetic 120-second procedural audio and modulated-tone sidechain fixture; no natural speech, user audio, model, cloud service or phone','formats':{},'complete':False,'naturalMandarinIntelligibilityTested':False,'phonePlaybackOrSharingTested':False}
try:
 report['ffmpegVersion']=run([ffmpeg,'-version']).splitlines()[0]
 license=run([ffmpeg,'-L']);report['ffmpegLicense']=license.strip()
 sample_rate=44100
 with wave.open(str(root/'synthetic.wav'),'wb') as w:
  w.setnchannels(2);w.setsampwidth(2);w.setframerate(sample_rate)
  for sec in range(120):
   t=np.arange(sample_rate)/sample_rate+sec
   beat=(t*2)%1
   bass=0.20*np.sin(2*np.pi*[110,130.8128,146.8324,164.8138][(sec//2)%4]*t)
   kick=0.30*np.sin(2*np.pi*(70*beat-15*beat**2))*np.exp(-beat*16)
   horn=0.12*np.sin(2*np.pi*(330*t+8*np.sin(2*np.pi*2*t)))*(beat<0.35)
   accent=0.12*np.sin(2*np.pi*55*t)*np.exp(-(t%20)*15)
   samples=(np.clip(bass+kick+horn+accent,-1,1)*32767).astype('<i2')
   w.writeframes(np.column_stack((samples,samples)).tobytes())
 encoders={'mp3':['-c:a','libmp3lame','-b:a','192k'],'m4a':['-c:a','aac','-b:a','160k'],'ogg':['-c:a','libopus','-b:a','128k'],'flac':['-c:a','flac']}
 for ext,args in encoders.items():run([ffmpeg,'-nostdin','-v','error','-threads','1','-i',str(root/'synthetic.wav'),*args,str(root/f'synthetic.{ext}')])
 for ext in ['wav',*encoders]:
  p=root/f'synthetic.{ext}'
  meta=json.loads(run([ffprobe,'-v','error','-show_entries','format=duration:stream=codec_name,sample_rate,channels','-of','json',str(p)]))
  duration=float(meta['format']['duration']);stream=meta['streams'][0]
  run([ffmpeg,'-nostdin','-v','error','-i',str(p),'-f','null','-'])
  assert abs(duration-120)<0.2 and stream['channels']==2
  report['formats'][ext]={'duration':duration,'codec':stream['codec_name'],'sampleRate':stream['sample_rate'],'channels':stream['channels'],'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'decodePassed':True}
 with wave.open(str(root/'sidechain-surrogate.wav'),'wb') as w:
  w.setnchannels(2);w.setsampwidth(2);w.setframerate(sample_rate)
  for sec in range(120):
   t=np.arange(sample_rate)/sample_rate+sec;position=t%20
   envelope=((position>=1)&(position<3)).astype(float)*(0.8+0.2*np.sin(2*np.pi*4*t))
   samples=(0.45*envelope*(0.7*np.sin(2*np.pi*220*t)+0.3*np.sin(2*np.pi*440*t))*32767).astype('<i2')
   w.writeframes(np.column_stack((samples,samples)).tobytes())
 filters='[0:a]volume=0.65[m];[1:a]asplit=2[side][voice];[m][side]sidechaincompress=threshold=0.025:ratio=8:attack=10:release=300:makeup=1,asplit=2[ducked][mixmusic];[mixmusic][voice]amix=inputs=2:normalize=0:duration=longest,alimiter=limit=0.891:level=false[mix]'
 run([ffmpeg,'-nostdin','-v','error','-i',str(root/'synthetic.wav'),'-i',str(root/'sidechain-surrogate.wav'),'-filter_complex',filters,'-map','[ducked]',str(root/'ducked.wav'),'-map','[mix]',str(root/'mix-raw.wav')])
 def rms_window(path,start,seconds=0.5):
  with wave.open(str(path),'rb') as w:
   w.setpos(int(start*w.getframerate()));data=np.frombuffer(w.readframes(int(seconds*w.getframerate())),dtype='<i2').astype(float)/32768
   return float(np.sqrt(np.mean(data*data)))
 attenuation=[];recovery=[]
 for cue in range(0,120,20):
  attenuation.append(20*math.log10(rms_window(root/'ducked.wav',cue+1.5)/(0.65*rms_window(root/'synthetic.wav',cue+1.5))))
  recovery.append(20*math.log10(rms_window(root/'ducked.wav',cue+8)/(0.65*rms_window(root/'synthetic.wav',cue+8))))
 assert all(v < -6 for v in attenuation) and all(abs(v)<1 for v in recovery)
 normalized=subprocess.run([ffmpeg,'-nostdin','-i',str(root/'mix-raw.wav'),'-af','loudnorm=I=-16:LRA=11:TP=-1.5:print_format=json','-ar','48000',str(root/'mix-normalized.wav')],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
 loudness=json.loads(re.findall(r'\{\s*"input_i".*?\}',normalized.stderr,re.S)[-1])
 assert -17.5<=float(loudness['output_i'])<=-14.5 and float(loudness['output_tp'])<=-1.0
 mixed={}
 for ext,args in {'mp3':['-c:a','libmp3lame','-b:a','192k'],'m4a':['-c:a','aac','-b:a','160k']}.items():
  path=root/f'mix.{ext}';run([ffmpeg,'-nostdin','-v','error','-i',str(root/'mix-normalized.wav'),*args,str(path)])
  run([ffmpeg,'-nostdin','-v','error','-i',str(path),'-f','null','-'])
  meta=json.loads(run([ffprobe,'-v','error','-show_entries','format=duration:stream=codec_name,sample_rate,channels','-of','json',str(path)]))
  assert abs(float(meta['format']['duration'])-120)<0.2
  mixed[ext]={'codec':meta['streams'][0]['codec_name'],'duration':float(meta['format']['duration']),'decodePassed':True}
 report['mixing']={'surrogateOnly':True,'cueSeconds':list(range(0,120,20)),'duckingDbAtEachCue':attenuation,'musicRecoveryDb':recovery,'integratedLufs':float(loudness['output_i']),'truePeakDbtp':float(loudness['output_tp']),'exports':mixed,'passed':True}
 report['complete']=True
except Exception as e:report['error']={'type':type(e).__name__,'stage':'audio_generation_or_codec'}
print(json.dumps(report,ensure_ascii=False))
if not report['complete']:raise SystemExit(1)
