import copy
import json
import math
import os
import tempfile
import threading
import time
import uuid

class Detector:
    def __init__(self, minimum, hang):
        self.minimum, self.hang = minimum, hang
        self.opened = self.last = None

    def update(self, now, above):
        if above:
            if self.opened is None: self.opened = now
            self.last = now
            return True
        if self.opened is None: return False
        if now - self.opened < self.minimum or now - self.last < self.hang: return True
        self.opened = self.last = None
        return False

def validate(c):
    if not isinstance(c, dict) or set(c)-{'channels','mode_thresholds','global_threshold','banks','hang','min_hold','dwell','blank'} or not {'channels','mode_thresholds','banks','hang','min_hold','dwell','blank'} <= set(c): raise ValueError('invalid config fields')
    def number(x, low, high): return type(x) in (int,float) and math.isfinite(x) and low <= x <= high
    if not all(number(c[k],a,b) for k,a,b in [('hang',0,3600),('min_hold',0,86400),('dwell',.05,60),('blank',.2,5)]): raise ValueError('invalid timing')
    if not isinstance(c['mode_thresholds'],dict) or set(c['mode_thresholds']) != {'FM','AM'} or not all(number(x,-160,0) for x in c['mode_thresholds'].values()): raise ValueError('invalid mode thresholds')
    if 'global_threshold' in c and not number(c['global_threshold'],-160,0): raise ValueError('invalid global threshold')
    if not isinstance(c['banks'],list) or len(set(c['banks'])) != len(c['banks']) or not all(isinstance(x,str) and x for x in c['banks']): raise ValueError('invalid banks')
    if not isinstance(c['channels'],list): raise ValueError('invalid channels')
    ids=set()
    for ch in c['channels']:
        if not isinstance(ch,dict) or not {'id','frequency','mode','bank','lockout'} <= ch.keys() or set(ch)-{'id','frequency','mode','bank','lockout','threshold','label','include_in_scan'}: raise ValueError('invalid channel')
        if not isinstance(ch['id'],str) or not ch['id'] or ch['id'] in ids or not isinstance(ch['bank'],str) or not ch['bank'] or ch['mode'] not in ('FM','AM') or type(ch['frequency']) is not int or not 24000000 <= ch['frequency'] <= 1700000000 or type(ch['lockout']) is not bool: raise ValueError('invalid channel fields')
        if 'threshold' in ch and not number(ch['threshold'],-160,0): raise ValueError('invalid channel threshold')
        if 'include_in_scan' in ch and type(ch['include_in_scan']) is not bool: raise ValueError('invalid scan inclusion')
        if 'label' in ch and not isinstance(ch['label'],str): raise ValueError('invalid label')
        ids.add(ch['id'])
    result=copy.deepcopy(c)
    result.setdefault('global_threshold',c['mode_thresholds']['AM'])
    return result

def migrate_legacy(presets):
    if not isinstance(presets,list): raise ValueError('legacy presets must be a list')
    channels=[]
    for i,p in enumerate(presets):
        if not isinstance(p,dict) or set(p)!={'name','frequency','mode','scan'} or type(p['scan']) is not bool or not isinstance(p['name'],str):
            raise ValueError('invalid legacy preset')
        channels.append({'id':f'legacy-{i}', 'label':p['name'], 'frequency':p['frequency'], 'mode':p['mode'], 'bank':'Legacy', 'lockout':not p['scan']})
    return validate({'channels':channels,'mode_thresholds':{'FM':-85,'AM':-90},'banks':['Legacy'], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25})

class Controller:
    """Single lock serializes receiver calls, ticks, status, and mutations."""
    def __init__(self, receiver, path, config=None, clock=time.monotonic):
        self.lock=threading.RLock(); self.receiver=receiver; self.path=os.fspath(path); self.clock=clock
        if os.path.exists(self.path):
            with open(self.path, encoding='utf8') as f: config=json.load(f)
        self.config=validate(config); self.revision=uuid.uuid4().hex
        self.scanning=False; self.index=None; self.error=None; self.signal=None; self.signal_at=None; self.detector=None; self.ready=0; self.entered=0
        self.intent=None; self.retry_at=0
        try:
            with open(self.path+'.intent', encoding='utf8') as f: intent=json.load(f)
            if intent == {'mode':'scan'}:
                self.intent=intent
                if self.eligible(): self.scanning=True
                else: self.error='no enabled channels in active banks'
            elif isinstance(intent,dict) and intent.get('mode')=='manual':
                ch=next((ch for ch in self.config['channels'] if all(intent.get(k)==ch.get(k) for k in ('id','frequency')) and intent.get('channel_mode')==ch.get('mode')),None)
                if ch is not None:
                    self.intent=intent; self._recover()
        except FileNotFoundError:
            try:
                with open(self.path+'.selection', encoding='utf8') as f: saved=json.load(f)
                ch=next((ch for ch in self.config['channels'] if all(saved.get(k)==ch.get(k) for k in ('id','frequency','mode'))),None)
                if ch is not None:
                    self._save_intent({'mode':'manual','id':ch['id'],'frequency':ch['frequency'],'channel_mode':ch['mode']}); self._recover()
            except (OSError, ValueError, TypeError, AttributeError):
                pass
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        except Exception as e:
            self._fail(e)
    def _save_intent(self, intent):
        path=self.path+'.intent'; directory=os.path.dirname(os.path.abspath(path)); os.makedirs(directory,exist_ok=True)
        fd,temp=tempfile.mkstemp(prefix='.intent-',dir=directory)
        try:
            with os.fdopen(fd,'w',encoding='utf8') as f:
                json.dump(intent,f); f.flush(); os.fsync(f.fileno())
            os.replace(temp,path)
        finally:
            if os.path.exists(temp): os.unlink(temp)
        self.intent=intent
    def _recover(self):
        try:
            if self.intent == {'mode':'scan'}:
                if not self.eligible(): raise ValueError('no enabled channels in active banks')
                self.scanning=True; self._advance()
            elif self.intent and self.intent.get('mode')=='manual':
                i=next((i for i,ch in enumerate(self.config['channels']) if all(self.intent.get(k)==ch.get(k) for k in ('id','frequency')) and self.intent.get('channel_mode')==ch.get('mode')),None)
                if i is None: raise ValueError('saved selection no longer matches a preset')
                self.receiver.tune(copy.deepcopy(self.config['channels'][i]),self.config['global_threshold'])
                self.index=i; self.scanning=False; self.ready=self.clock()+self.config['blank']
            self.error=None; self.revision=uuid.uuid4().hex
        except Exception as e:
            self._fail(e)
    def _save_selection(self, ch):
        path=self.path+'.selection'
        if ch is None:
            try: os.unlink(path)
            except FileNotFoundError: pass
            return
        directory=os.path.dirname(os.path.abspath(path)); os.makedirs(directory,exist_ok=True)
        fd,temp=tempfile.mkstemp(prefix='.selection-',dir=directory)
        try:
            with os.fdopen(fd,'w',encoding='utf8') as f:
                json.dump({k:ch[k] for k in ('id','frequency','mode')},f); f.flush(); os.fsync(f.fileno())
            os.replace(temp,path)
        finally:
            if os.path.exists(temp): os.unlink(temp)
    def eligible(self):
        return [i for i,c in enumerate(self.config['channels']) if c.get('include_in_scan',not c['lockout'] and c['bank'] in self.config['banks'])]
    def stream_generation(self):
        with self.lock:
            if self.error or self.index is None or self.clock() < self.ready: return None
            generation = getattr(self.receiver, 'generation', None)
            return str(generation) if generation else None

    def status(self):
        with self.lock:
            signal=self.signal if self.signal_at is not None and self.clock()-self.signal_at < .2 else None
            frame = getattr(self.receiver, 'audio_spectrum', None)
            now = self.clock()
            if (self.error or self.index is None or now < self.ready or not frame
                    or not 0 <= now - frame['at'] < .55):
                frame = None
            return {'spectrum_generation':self.stream_generation(), 'audio_spectrum':frame, 'scanning':self.scanning,'channel':None if self.index is None else self.config['channels'][self.index]['id'], 'signal':signal,'signal_hold':bool(self.detector and self.detector.opened is not None),'blanking':self.index is not None and self.clock()<self.ready,'revision':self.revision,'config':copy.deepcopy(self.config),'error':self.error}
    def configure(self, config, revision):
        with self.lock:
            if revision != self.revision: raise ValueError('stale revision')
            new=validate(config)
            old_by_id={ch['id']:ch for ch in self.config['channels']}
            for ch in new['channels']:
                old=old_by_id.get(ch['id'])
                if (old is None or ch.get('label')!=old.get('label')) and not ch.get('label','').strip(): raise ValueError('preset name required')
            if 'global_threshold' not in config or new['global_threshold'] != self.config['global_threshold']: raise ValueError('use global threshold control')
            was_scanning=self.scanning
            old_ch=None if self.index is None else self.config['channels'][self.index]
            retained=next((i for i,ch in enumerate(new['channels']) if old_ch is not None and all(ch.get(k)==old_ch.get(k) for k in ('id','frequency','mode'))),None)
            directory=os.path.dirname(os.path.abspath(self.path)); os.makedirs(directory,exist_ok=True)
            fd, temp=tempfile.mkstemp(prefix='.scanner-',dir=directory)
            try:
                with os.fdopen(fd,'w',encoding='utf8') as f:
                    json.dump(new,f,allow_nan=False); f.flush(); os.fsync(f.fileno())
                os.replace(temp,self.path)
            finally:
                if os.path.exists(temp): os.unlink(temp)
            self.config=new; self.index=retained; self.detector=None; self.signal=None; self.revision=uuid.uuid4().hex
            if retained is None:
                try:
                    self._save_selection(None)
                    if (self.intent and self.intent.get('mode')=='manual' and
                            not any(all(self.intent.get(k)==ch.get(k) for k in ('id','frequency')) and self.intent.get('channel_mode')==ch.get('mode') for ch in new['channels'])):
                        self._save_intent({'mode':'idle'})
                except OSError: self.error='could not clear saved manual selection'
            self.scanning=was_scanning and bool(self.eligible())
            if self.scanning and retained not in self.eligible(): self.index=None
            if self.scanning and self.index is not None: self.detector=Detector(self.config['min_hold'],self.config['hang'])
            if was_scanning and not self.scanning: self.error='no enabled channels in active banks'
    def set_global_threshold(self, threshold, revision):
        with self.lock:
            if revision != self.revision: raise ValueError('stale revision')
            new=copy.deepcopy(self.config)
            new['global_threshold']=threshold
            new=validate(new)
            ch=None if self.index is None else self.config['channels'][self.index]
            old=self.config['global_threshold']
            directory=os.path.dirname(os.path.abspath(self.path)); os.makedirs(directory,exist_ok=True)
            fd,temp=tempfile.mkstemp(prefix='.scanner-',dir=directory)
            try:
                with os.fdopen(fd,'w',encoding='utf8') as f:
                    json.dump(new,f,allow_nan=False); f.flush(); os.fsync(f.fileno())
                if ch is not None:
                    try:
                        self.receiver.tune(copy.deepcopy(ch),threshold)
                    except Exception as e:
                        self._fail(e); raise
                try:
                    os.replace(temp,self.path)
                except Exception as e:
                    try:
                        if ch is not None: self.receiver.tune(copy.deepcopy(ch),old)
                    except Exception as rollback_error: self._fail(rollback_error); raise
                    self.signal=None; self.ready=self.clock()+self.config['blank']
                    raise e
                self.config=new; self.revision=uuid.uuid4().hex
                self.signal=None; self.signal_at=None; self.ready=self.clock()+self.config['blank']
            finally:
                if os.path.exists(temp): os.unlink(temp)

    def _advance(self):
        indices=self.eligible()
        if not indices: raise ValueError('no enabled channels in active banks')
        nxt=next((i for i in indices if self.index is None or i>self.index),indices[0])
        ch=self.config['channels'][nxt]; threshold=self.config['global_threshold']
        self.index=None; self.signal=None; self.detector=None
        self.receiver.tune(copy.deepcopy(ch),threshold)
        self.index=nxt; self.entered=self.clock(); self.ready=self.entered+self.config['blank']; self.detector=Detector(self.config['min_hold'],self.config['hang'])
    def select(self, channel_id, revision):
        with self.lock:
            if revision != self.revision: raise ValueError('stale revision')
            index=next((i for i,ch in enumerate(self.config['channels']) if ch['id']==channel_id),None)
            if index is None: raise ValueError('unknown channel')
            ch=self.config['channels'][index]
            threshold=self.config['global_threshold']
            self._save_intent({'mode':'manual','id':ch['id'],'frequency':ch['frequency'],'channel_mode':ch['mode']})
            self.scanning=False; self.index=None; self.signal=None; self.detector=None
            try:
                self._save_selection(None)
                self.receiver.tune(copy.deepcopy(ch),threshold)
                self._save_selection(ch)
            except Exception as e:
                self._fail(e); raise
            self.index=index; self.entered=self.clock(); self.ready=self.entered+self.config['blank']; self.error=None; self.revision=uuid.uuid4().hex

    def action(self, action, revision=None):
        with self.lock:
            if revision is not None and revision != self.revision: raise ValueError('stale revision')
            if action=='hold':
                ch=None if self.index is None else self.config['channels'][self.index]
                if ch is None and self.error and self.intent and self.intent.get('mode')=='manual':
                    self.scanning=False; self.revision=uuid.uuid4().hex; return
                self._save_intent({'mode':'idle'} if ch is None else {'mode':'manual','id':ch['id'],'frequency':ch['frequency'],'channel_mode':ch['mode']})
                self._save_selection(ch)
                self.scanning=False; self.detector=None; self.error=None; self.revision=uuid.uuid4().hex; return
            if action=='scan':
                if not self.eligible(): raise ValueError('no enabled channels in active banks')
                self._save_intent({'mode':'scan'})
                self._save_selection(None)
                self.scanning=True; self.index=None; self.signal=None; self.detector=None; self.error=None; self.revision=uuid.uuid4().hex; return
            if action=='skip':
                if not self.scanning: raise ValueError('skip requires scanning')
                try: self._advance(); self.revision=uuid.uuid4().hex
                except Exception as e: self._fail(e); raise
                return
            raise ValueError('unknown action')
    def _fail(self,e):
        self.scanning=False; self.signal=None; self.detector=None; self.index=None; self.error=str(e)
        self.retry_at=self.clock()+5; self.revision=uuid.uuid4().hex
    def tick(self):
        with self.lock:
            if self.error and self.intent and self.clock()>=self.retry_at:
                self._recover(); return
            if not self.scanning and self.index is None: return
            try:
                if self.index is None: self._advance(); return
                now=self.clock()
                if now<self.ready: return
                value=self.receiver.power()
                if value is None:
                    if self.scanning: self.signal=None
                    return
                if type(value) not in (int,float) or not math.isfinite(value): raise ValueError('invalid power')
                self.signal=value; self.signal_at=self.clock()
                if not self.scanning: return
                ch=self.config['channels'][self.index]
                threshold=self.config['global_threshold']
                held=self.detector.update(now,value>=threshold)
                if not held and now-self.entered>=self.config['dwell']: self._advance()
            except Exception as e: self._fail(e)