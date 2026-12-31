'use strict';
if (new URLSearchParams(location.search).get('local') === '1') document.documentElement.classList.add('local-kiosk');
const $=id=>document.getElementById(id);
let latest=null, busy=false, polling=false, generation=0, editing=null, editRevision=null, settingsRevision=null, recent=[], lastObserved=null, listKey=null;
let thresholdWorking=false, thresholdQueue=[], thresholdPointers=new Map();
function stopThresholdPress(pointerId){
 const stop=id=>{clearTimeout(thresholdPointers.get(id));thresholdPointers.delete(id)};
 if(pointerId===undefined)for(const id of thresholdPointers.keys())stop(id);else stop(pointerId);
}
function queueThreshold(delta){
 if(!latest||(!thresholdWorking&&busy))return;
 thresholdQueue.push(delta);drainThreshold();
}
async function drainThreshold(){
 if(thresholdWorking)return;
 thresholdWorking=true;
 try{
  while(thresholdQueue.length&&latest){
   const delta=thresholdQueue.shift(), threshold=controllerAdapter.view(latest).threshold;
   if(!Number.isFinite(threshold)){thresholdQueue=[];stopThresholdPress();break}
   const next=Math.max(-160,Math.min(0,threshold+delta));
   if(next===threshold)continue;
   if(!await request({method:'POST',path:'/api/threshold',body:{threshold:next,revision:latest.revision}})){
    thresholdQueue=[];stopThresholdPress();break;
   }
  }
 }finally{if(!latest)thresholdQueue=[];thresholdWorking=false;if(latest)render(latest)}
}
const db=v=>Number.isFinite(v)?v.toFixed(1)+' dBFS':'Unavailable';
// Presentation only: never put a retained reading back into controller status.
let sampleTimer, sampleRevision;
function clearSample(){
 clearTimeout(sampleTimer);
 sampleRevision=null;
 $('signal-source').textContent='No recent sample';
 $('signal-value').textContent='Unavailable';
 $('signal-fill').style.width='0%';
 $('signal-meter').setAttribute('aria-label','Power unavailable');
}
const pos=n=>Math.max(0,Math.min(100,(n+120)/110*100));
function updateSample(s,c,threshold){
 if(s.error || !c || !Number.isFinite(c.frequency) || s.revision!==sampleRevision)clearSample();
 if(s.error || !c || !Number.isFinite(c.frequency) || s.blanking!==false || !Number.isFinite(s.signal))return;
 const source='Last sample · '+(c.frequency/1e6).toFixed(4)+' MHz';
 $('signal-source').textContent=source;
 $('signal-value').textContent=db(s.signal);
 $('signal-fill').style.width=pos(s.signal)+'%';
 $('signal-meter').setAttribute('aria-label',source+', '+db(s.signal)+', uncalibrated, threshold '+db(threshold));
 sampleRevision=s.revision;
 clearTimeout(sampleTimer);
 sampleTimer=setTimeout(clearSample,1500);
}
const chartParams=new URLSearchParams(location.search);
const canvas=$('audio-spectrum'), ctx=canvas.getContext('2d'), label=$('audio-state');
const axis=[...document.querySelectorAll('.spectrum-axis span')], audioAxis=axis.map(x=>x.textContent);
let chart='audio', stream, pending, scheduled=false, paintedCount=0, freshCount=0;
const measureChart=chartParams.has('fps')||chartParams.get('local')==='1';
let distinctCount=0,lastGeometry=null,nextPaint=0;
let lastId=0, lastGeneration, lastArrival=0, lastSample=0, accent;
const movingScan=s=>!!s&&!s.error&&s.scanning&&!s.signal_hold;
const spectrumAllowed=s=>!!s&&!s.error&&!movingScan(s)&&!!s.channel&&Number.isFinite(s.config?.channels?.find(c=>c.id===s.channel)?.frequency);
function bounds(bins,other=bins){
 let low=Infinity,high=-Infinity;
 for(let i=0;i<bins.length;i++){low=Math.min(low,bins[i],other[i]);high=Math.max(high,bins[i],other[i])}
 const margin=Math.max(1,(high-low)*.1);
 return [low-margin,high+margin];
}
function spectrumGap(backingWidth,displayWidth){return 1.25*backingWidth/Math.max(1,displayWidth)}
function spectrumEdge(i,count,sourceCount,width){return Math.round(Math.floor(i*sourceCount/count)*width/sourceCount)}
function aggregateBins(bins,count=32){
 const n=Math.min(count,bins.length), out=[];
 for(let i=0;i<n;i++){
  let peak=-Infinity;
  for(let j=Math.floor(i*bins.length/n);j<Math.floor((i+1)*bins.length/n);j++)peak=Math.max(peak,bins[j]);
  out.push(peak);
 }
 return out;
}
let visual=null;
function resetVisual(){visual=null}
function visualFrame(bins,now){
 if(!visual||visual.smooth.length!==bins.length){
  visual={smooth:Float32Array.from(bins),peak:Float32Array.from(bins),hold:new Float64Array(bins.length),at:now};
  visual.hold.fill(now+400);return visual;
 }
 const dt=Math.max(0,Math.min(1000,now-visual.at)), attack=1-Math.exp(-dt/100), decay=1-Math.exp(-dt/220);
 for(let i=0;i<bins.length;i++){
  const x=bins[i],s=visual.smooth[i];
  visual.smooth[i]=s+(x-s)*(x>s?attack:decay);
  if(x>=visual.peak[i]){visual.peak[i]=x;visual.hold[i]=now+400}
  else if(now>visual.hold[i])visual.peak[i]=Math.max(x,visual.peak[i]-24*Math.min(dt,now-visual.hold[i])/1000);
 }
 visual.at=now;return visual;
}
function clearPlot(text='Unavailable'){
 resetVisual();pending=null;lastGeometry=null;nextPaint=0;
 if(label.textContent===text)return;
 ctx.clearRect(0,0,canvas.width,canvas.height);
 label.className='';label.textContent=text;
}
function drawSpectrum(s){
 for(const id of ['chart-audio','chart-rf'])$(id).disabled=false;
 if(movingScan(s))return clearPlot('Scanning');
 const frequency=state=>state?.config?.channels?.find(c=>c.id===state.channel)?.frequency;
 if(!s?.channel||s.error||s.blanking||s.spectrum_generation!==lastGeneration ||
    s.channel!==latest?.channel || frequency(s)!==frequency(latest))
  clearPlot(s?.blanking?'Tuning':'Unavailable');
}
function paint(){
 scheduled=false;
 const f=pending;
 if(!f||document.hidden||!spectrumAllowed(latest)||latest.blanking||latest.spectrum_generation!==f[0])return;
 const now=performance.now();
 if(now-lastArrival>300)return clearPlot();
 const bins=f[3];
 if(!bins.length)return clearPlot('Silent');
 if(now+1<nextPaint){scheduled=true;requestAnimationFrame(paint);return}
 nextPaint=Math.max(now-33.333,nextPaint)+33.333;
 const displayWidth=Math.max(1,Math.floor(canvas.parentElement.getBoundingClientRect().width-2));
 canvas.style.width=displayWidth+'px';canvas.style.marginInline='auto';
 if(canvas.width!==displayWidth)canvas.width=displayWidth;
 const gap=1, pitch=Math.max(1,Math.floor((canvas.width+gap)/bins.length));
 const barWidth=Math.max(1,pitch-gap), left=Math.floor((canvas.width-(pitch*bins.length-gap))/2);
 const edge=i=>left+i*pitch;
 const v=visualFrame(bins,now), smoothed=v.smooth, peaks=v.peak;
 const [lo,hi]=bounds(smoothed,peaks), scale=canvas.height/(hi-lo);
 ctx.clearRect(0,0,canvas.width,canvas.height);
 ctx.fillStyle=accent;ctx.beginPath();let geometry=2166136261;
 for(let i=0;i<bins.length;i++){
  const h=Math.max(0,Math.round((smoothed[i]-lo)*scale)),x=edge(i);
  if(measureChart)geometry=Math.imul(geometry^h,16777619);
  ctx.rect(x,canvas.height-h,barWidth,h);
 }
 ctx.fill();ctx.fillStyle='#fff';ctx.beginPath();
 for(let i=0;i<bins.length;i++){
  const x=edge(i), y=Math.round(canvas.height-(peaks[i]-lo)*scale);
  if(measureChart)geometry=Math.imul(geometry^y,16777619);
  ctx.rect(x,y,barWidth,2);
 }
 ctx.fill();paintedCount++;
 if(measureChart&&geometry!==lastGeometry){distinctCount++;lastGeometry=geometry}
 if(label.textContent!=='Live'){label.className='live';label.textContent='Live'}
 if(pending===f){scheduled=true;requestAnimationFrame(paint)}
}
function receiveFrame(f){
 if(movingScan(latest))return;
 // A rejected server sample is not itself a stale stream; the freshness timer
 // clears the graph if no valid replacement arrives within the normal window.
 if(f===null && spectrumAllowed(latest) && !latest.blanking)return;
 if(!f||!latest?.channel||latest.error||latest.blanking||latest.spectrum_generation!==f[0])return clearPlot(latest?.blanking?'Tuning':'Unavailable');
 if(lastGeneration!==f[0]){lastGeneration=f[0];lastId=0}
 if(!Number.isSafeInteger(f[2])||f[2]<=lastId)return;
 if(!Array.isArray(f[3])||(f[3].length&&f[3].length!==(chart==='rf'?160:133))||!f[3].every(Number.isFinite))return clearPlot();
 const now=performance.now();
 if(f[3].length&&pending?.[0]===f[0]&&now-lastArrival<100)return;
 lastId=f[2]; lastArrival=now;lastSample=f[1];pending=[f[0],f[1],f[2],aggregateBins(f[3]),f[3].length];if(f[3].length)freshCount++;
 if(!scheduled){scheduled=true;requestAnimationFrame(paint)}
}
function selectChart(name){
 stream?.close();stream=null;chart=name;lastGeneration=null;lastId=0;clearPlot(movingScan(latest)?'Scanning':'Unavailable');
 for(const id of ['audio','rf']){
  const button=$('chart-'+id);button.classList.toggle('active',id===name);button.setAttribute('aria-pressed',String(id===name));
 }
 const ticks=name==='rf'?['−300k','−150k','Tuned','+150k','+300 kHz']:audioAxis;
 axis.forEach((el,i)=>el.textContent=ticks[i]);
 canvas.setAttribute('aria-label',(name==='rf'?'RF relative to tuned channel':'Audio')+' spectrum, adaptive dBFS, smoothed bars and white peak hold markers');
 accent=getComputedStyle(canvas).getPropertyValue('--accent-primary');
 if(document.hidden||!spectrumAllowed(latest))return;
 const feed=stream=new EventSource('/api/spectrum/'+name);
 feed.onmessage=e=>{if(feed===stream)receiveFrame(JSON.parse(e.data))};
 feed.onerror=()=>{if(feed===stream)clearPlot()};
}
function syncSpectrum(){
 if(document.hidden||!spectrumAllowed(latest)){
  if(stream){stream.close();stream=null;lastGeneration=null;lastId=0}
  clearPlot(movingScan(latest)?'Scanning':'Unavailable');
 }else if(!stream)selectChart(chart);
}
for(const name of ['audio','rf'])$('chart-'+name).onclick=()=>{if(chart!==name)selectChart(name)};
document.addEventListener('visibilitychange',()=>selectChart(chart));
selectChart(chartParams.get('chart')==='rf'?'rf':'audio');
setInterval(()=>{
 if(performance.now()-lastArrival>450&&['Silent','Live'].includes(label.textContent))clearPlot();
},100);
if(measureChart){
 if(chartParams.has('fps')){$('fps').hidden=false;$('fps').textContent='Measuring…'}
 let start=performance.now(),count=0,distinct=0,fresh=0;
 setInterval(()=>{
  const now=performance.now();
  const rate=n=>(n*1000/(now-start)).toFixed(1);
  $('fps').textContent=rate(freshCount-fresh)+' in · '+rate(paintedCount-count)+' draw · '+rate(distinctCount-distinct)+' Δ';
  count=paintedCount;distinct=distinctCount;fresh=freshCount;start=now;
 },10000);
}
function render(s){
 if(!latest||latest.error)$('error').textContent='';
 if(s!==latest)drawSpectrum(s);
 const v=controllerAdapter.view(s), c=v.channel;
 if(s!==latest)updateSample(s,c,v.threshold);
 latest=s;
 syncSpectrum();
 $('link').textContent=s.error?'Controller offline':'Controller online';$('link').className=s.error?'badge offline':'badge online';
 $('name').textContent=c?(c.label||c.id):'No preset confirmed';
 $('tuned-frequency').textContent=c?(c.frequency/1e6).toFixed(4)+' MHz · '+c.mode:'—';
 $('detail').textContent='Global threshold '+db(v.threshold);
 $('state').textContent=s.error?'Controller failure':s.scanning?(s.signal_hold?'Signal hold · scanning paused':'Scanning'):c?'Manual hold':'No channel held';
 $('state').className=s.error?'failure':'';
 const eligible=s.config.channels.filter(ch=>ch.include_in_scan ?? (s.config.banks.includes(ch.bank)&&!ch.lockout)), index=eligible.findIndex(ch=>ch.id===s.channel);
 $('detail').textContent=eligible.length+' eligible presets';
 $('progress').textContent=s.scanning?(index>=0?'Scan position '+(index+1)+' of '+eligible.length:'Scan position unavailable'):'';
 if(s.scanning&&c&&c.id!==lastObserved){recent.unshift(c.label||c.id);recent=recent.slice(0,3);lastObserved=c.id}else if(!s.scanning)lastObserved=null;
 $('recent').hidden=!s.scanning || !recent.length;
 $('recent').textContent=recent.length?'Recently observed (sampled): '+recent.join(' · '):'Recently observed: unavailable';
 $('threshold-marker').hidden=$('threshold-marker-label').hidden=!Number.isFinite(v.threshold);
 if(!$('threshold-marker').hidden){
  const marker=$('threshold-marker'), label=$('threshold-marker-label'), track=$('signal-meter');
  const fraction=pos(v.threshold)/100, width=track.clientWidth;
  marker.style.left=(fraction*100)+'%';
  const outside=v.threshold < -120?' · below scale':v.threshold > -10?' · above scale':'';
  label.textContent='Threshold '+db(v.threshold)+outside;
  label.style.left=Math.max(0,Math.min(width-label.offsetWidth,fraction*width-label.offsetWidth/2))+'px';
 }
 for(const id of ['scan','hold'])$(id).disabled=busy;for(const [id,limit] of [['threshold-down',-160],['threshold-up',0]])$(id).disabled=(busy&&!thresholdWorking)||!Number.isFinite(v.threshold)||(!thresholdWorking&&v.threshold===limit);document.querySelectorAll('#settings-menu button[type=submit],#presets-menu form button,#presets-menu form input,#presets-menu form select').forEach(x=>x.disabled=busy);$('skip').disabled=busy||!s.scanning;
 $('scan').className=s.scanning&&!s.error?'active':'';$('hold').className=!s.scanning&&!s.error&&c?'active':'';
 const key=s.revision+':'+busy;
 if(listKey!==key){listKey=key;
 const list=$('presets');list.replaceChildren();
 for(const ch of s.config.channels){const row=document.createElement('div'),title=document.createElement('span'),select=document.createElement('button'),edit=document.createElement('button'),del=document.createElement('button'),label=document.createElement('label'),include=document.createElement('input');row.className='remove-row';title.textContent=(ch.label||ch.id)+' · '+(ch.frequency/1e6).toFixed(4)+' MHz '+ch.mode;include.type='checkbox';include.setAttribute('role','switch');include.dataset.channel=ch.id;include.checked=ch.include_in_scan ?? (!ch.lockout&&s.config.banks.includes(ch.bank));include.disabled=busy;include.setAttribute('aria-label','Include '+(ch.label||ch.id)+' in scan');include.onchange=async()=>{const checked=include.checked;await mutate(cfg=>{cfg.channels.find(x=>x.id===ch.id).include_in_scan=checked},s.revision,true);
 if(document.activeElement===document.body && $('presets-menu').open){
  Array.from(list.querySelectorAll('[role=switch]')).find(x=>x.dataset.channel===ch.id)?.focus({preventScroll:true});
 }
 };label.append(include,document.createTextNode(' Include in scan'));select.textContent='Select';select.setAttribute('aria-label','Select '+(ch.label||ch.id));select.disabled=busy;select.onclick=()=>request({method:'POST',path:'/api/select',body:{channel:ch.id,revision:s.revision}});edit.textContent='Edit';edit.setAttribute('aria-label','Edit '+(ch.label||ch.id));del.textContent='Delete';del.setAttribute('aria-label','Delete '+(ch.label||ch.id));edit.disabled=del.disabled=busy;edit.onclick=()=>startEdit(ch,s.revision);del.onclick=()=>{if(confirm('Delete '+(ch.label||ch.id)+'?'))mutate(cfg=>{cfg.channels=cfg.channels.filter(x=>x.id!==ch.id)},s.revision,true)};row.append(title,label,select,edit,del);list.append(row)}
 }
 if(s.error)$('error').textContent=s.error;
}
function offline(message){drawSpectrum(null);latest=null;syncSpectrum();lastObserved=null;listKey=null;$('state').textContent='Controller unavailable';$('state').className='failure';$('detail').textContent='Threshold unavailable';$('progress').textContent='Scan position unavailable';$('recent').hidden=true;$('recent').textContent='Recently observed: unavailable';$('link').textContent='Controller offline';$('link').className='badge offline';$('name').textContent='Controller status unavailable';$('tuned-frequency').textContent='—';clearSample();$('threshold-marker').hidden=$('threshold-marker-label').hidden=true;$('scan').className=$('hold').className='';$('error').textContent=message;document.querySelectorAll('main button:not(#fullscreen-toggle):not(#audio-play), #presets-menu button, #presets-menu input, #settings-menu button[type=submit]').forEach(x=>x.disabled=true)}
async function request(req,settings=false){if(busy||!latest)return false;busy=true;generation++;render(latest);const target=settings?$(settings==='scan'?'scan-settings-message':'settings-message'):$('error');target.textContent='';try{const r=await fetch(req.path,{method:req.method,headers:{'Content-Type':'application/json'},body:JSON.stringify(req.body),...(req.path==='/api/threshold'?{signal:AbortSignal.timeout(5000)}:{})});const data=await r.json();if(!r.ok){if(r.status===409){target.textContent='Revision conflict: changes were not saved. Reload the form and retry.';await refresh();return false}throw Error(data.error||'Request failed')}render(data);target.textContent=settings?'Saved by controller':'';return true}catch(e){clearSample();target.textContent=req.path==='/api/threshold'?'Threshold request failed; outcome may be unknown. Check controller status before retrying.':e.message;return false}finally{busy=false;if(latest)render(latest)}}
async function refresh(){const r=await fetch('/api/status',{cache:'no-store',signal:AbortSignal.timeout(1500)});if(!r.ok)throw Error('Status unavailable');const s=await r.json();controllerAdapter.view(s);render(s)}
async function poll(){if(polling||busy)return;polling=true;const g=generation;try{const r=await fetch('/api/status',{cache:'no-store',signal:AbortSignal.timeout(1500)});if(!r.ok)throw Error('Status unavailable');const s=await r.json();controllerAdapter.view(s);if(!busy&&g===generation)render(s)}catch(e){if(!busy&&g===generation)offline(e.message)}finally{polling=false}}
function mutate(fn,revision,settings=false){if(!latest)return;const s=revision?{...latest,revision}:latest;return request(controllerAdapter.edit(s,fn),settings)}
for(const [id,delta] of [['threshold-down',-1],['threshold-up',1]]){
 const button=$(id);
 button.addEventListener('pointerdown',e=>{
  if(e.button!==0||thresholdPointers.has(e.pointerId)||button.disabled)return;
  e.preventDefault();button.setPointerCapture(e.pointerId);
  const repeat=()=>{if(!thresholdPointers.has(e.pointerId))return;queueThreshold(delta);thresholdPointers.set(e.pointerId,setTimeout(repeat,150))};
  thresholdPointers.set(e.pointerId,setTimeout(repeat,400));queueThreshold(delta);
 });
 for(const event of ['pointerup','pointercancel','lostpointercapture'])button.addEventListener(event,e=>stopThresholdPress(e.pointerId));
 button.addEventListener('click',e=>{if(e.detail===0)queueThreshold(delta)});
}
window.addEventListener('blur',()=>stopThresholdPress());
document.addEventListener('visibilitychange',()=>{if(document.hidden)stopThresholdPress()});
for(const name of ['scan','hold','skip'])$(name).onclick=()=>latest&&request(controllerAdapter.action(latest,name));
function loadSettings(){if(latest){settingsRevision=latest.revision;for(const [id,key] of [['setting-dwell','dwell'],['setting-min-hold','min_hold'],['setting-hang','hang'],['setting-blank','blank']])$(id).value=latest.config[key]}}
$('settings-menu').querySelector('summary').addEventListener('click',()=>{if(!$('settings-menu').open){$('presets-menu').open=false;loadSettings()}});
$('presets-menu').querySelector('summary').addEventListener('click',()=>{if(!$('presets-menu').open)$('settings-menu').open=false});
$('settings-form').onsubmit=e=>{e.preventDefault();mutate(cfg=>{cfg.dwell=Number($('setting-dwell').value);cfg.min_hold=Number($('setting-min-hold').value);cfg.hang=Number($('setting-hang').value);cfg.blank=Number($('setting-blank').value)},settingsRevision,'scan').then(ok=>{if(ok)settingsRevision=latest.revision})};
function startEdit(ch,revision){editing=ch.id;editRevision=revision;$('presets-menu').open=true;$('preset-name').value=ch.label||'';$('preset-frequency').value=ch.frequency/1e6;$('preset-mode').value=ch.mode;$('save-preset').textContent='Save preset';$('preset-name').focus()}
function resetEdit(){editing=null;editRevision=latest?.revision||null;$('preset-form').reset();$('save-preset').textContent='Add preset'}
$('cancel-edit').onclick=resetEdit;
function newId(){const bytes=new Uint8Array(16);crypto.getRandomValues(bytes);return Array.from(bytes,x=>x.toString(16).padStart(2,'0')).join('')}
$('preset-form').onsubmit=async e=>{e.preventDefault();if(!latest)return;const label=$('preset-name').value.trim(), f=Number($('preset-frequency').value)*1e6;if(!label||!Number.isFinite(f)||Math.abs(f-Math.round(f))>0.00001||f<24000000||f>1700000000){$('settings-message').textContent='Enter a name and frequency to the nearest Hz';return}const id=editing||newId(), mode=$('preset-mode').value, revision=editing?editRevision:latest.revision;const ok=await mutate(cfg=>{const old=cfg.channels.find(c=>c.id===id);const channel={...(old||{bank:'Presets',lockout:false,include_in_scan:true}),id,label,frequency:Math.round(f),mode};if(old)cfg.channels[cfg.channels.indexOf(old)]=channel;else cfg.channels.push(channel)},revision,true);if(ok)resetEdit()};
if(new URLSearchParams(location.search).get('local')==='1')$('audio-row').hidden=true;else{
 const a=$('audio'), fullscreen=$('fullscreen-toggle');
 const header=document.querySelector('header'), topline=document.querySelector('.topline');
 topline.append(fullscreen);
 header.after($('fullscreen-status'));
 // Preserve complete status text for assistive technology and tooltips while
 // providing bounded, unambiguous labels for compact layouts.
 for(const node of [$('link'),$('audio-state')]){
  const sync=()=>{const text=node.textContent; node.title=text; node.setAttribute('aria-label',(node.id==='link'?'Controller status: ':'Spectrum status: ')+text); node.dataset.compact=({'Controller online':'Online','Controller offline':'Offline','Connecting':'Connecting','Scanning':'Scan','Unavailable':'No data','Tuning':'Tuning','Live':'Live','Silent':'Silent'})[text] || 'Status';};
  new MutationObserver(sync).observe(node,{childList:true,characterData:true,subtree:true}); sync();
 }
 const player=document.createElement('div'); player.className='remote-player';
 const play=document.createElement('button'); play.id='audio-play'; play.type='button';
 const volumeLabel=document.createElement('label'); volumeLabel.className='volume-control';
 volumeLabel.append('Volume');
 const volume=document.createElement('input'); volume.id='audio-volume'; volume.type='range'; volume.min='0'; volume.max='1'; volume.step='0.05'; volume.value=String(a.volume); volume.setAttribute('aria-label','Audio volume');
 volumeLabel.append(volume);
 const fallback=document.createElement('details'); fallback.className='audio-fallback';
 const summary=document.createElement('summary'); summary.textContent='Browser controls'; fallback.append(summary,a);
 player.append(play,volumeLabel,fallback); $('audio-row').append(player);
 function updateAudio(message){play.textContent=a.paused?'Play':'Pause';play.setAttribute('aria-label',a.paused?'Play external audio':'Pause external audio');if(message!==undefined)$('audio-status').textContent=message}
 let audioFailed=false;
 function startAudio(){if(a.error)a.load(); audioFailed=false; updateAudio('Connecting audio…'); a.play().catch(e=>{audioFailed=e.name!=='NotAllowedError';updateAudio(audioFailed?'Audio could not start; press play to retry':'Tap play to listen')})}
 play.addEventListener('click',()=>{if(a.paused)startAudio();else a.pause()});
 volume.addEventListener('input',()=>{a.volume=Number(volume.value)});
 a.addEventListener('volumechange',()=>{volume.value=String(a.volume)});
 a.addEventListener('playing',()=>updateAudio('Live audio'));
 a.addEventListener('waiting',()=>updateAudio('Buffering audio…'));
 a.addEventListener('pause',()=>updateAudio(audioFailed?undefined:'Audio paused'));
 a.addEventListener('error',()=>{audioFailed=true;updateAudio('Audio unavailable; press play to retry')});
 a.src='/api/audio'; updateAudio('Tap play to listen'); startAudio();
 fullscreen.hidden=false;
 fullscreen.onclick=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else if(document.fullscreenEnabled && document.documentElement.requestFullscreen)await document.documentElement.requestFullscreen();else $('fullscreen-status').textContent='Fullscreen unavailable. On iPhone, use Share → Add to Home Screen for an app-like view.'}catch(e){$('fullscreen-status').textContent='Fullscreen unavailable. On iPhone, use Share → Add to Home Screen for an app-like view.'}};
 document.addEventListener('fullscreenchange',()=>{const active=!!document.fullscreenElement, label=active?'Exit fullscreen':'Enter fullscreen';fullscreen.setAttribute('aria-pressed',String(active));fullscreen.setAttribute('aria-label',label);fullscreen.title=label;$('fullscreen-status').textContent=''});
}
poll();setInterval(poll,250);