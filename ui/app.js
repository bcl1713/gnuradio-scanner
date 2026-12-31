'use strict';
const $=id=>document.getElementById(id);
let latest=null, busy=false, polling=false, generation=0, editing=null, editRevision=null, settingsRevision=null, recent=[], lastObserved=null, listKey=null;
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
const pos=n=>Math.max(0,Math.min(100,(n+160)/160*100));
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
let lastId=0, lastGeneration, lastArrival=0, lastSample=0, accent;
function bounds(bins){
 const low=Math.min(...bins), high=Math.max(...bins), margin=Math.max(1,(high-low)*.1);
 return [low-margin,high+margin];
}
function clearPlot(text='Unavailable'){
 pending=null;
 if(label.textContent===text)return;
 ctx.clearRect(0,0,canvas.width,canvas.height);
 label.className='';label.textContent=text;
}
function drawSpectrum(s){
 for(const id of ['chart-audio','chart-rf'])$(id).disabled=false;
 if(!s?.channel||s.error||s.blanking||s.spectrum_generation!==lastGeneration)
  clearPlot(s?.blanking?'Tuning':'Unavailable');
}
function paint(){
 scheduled=false;
 const f=pending;pending=null;
 if(!f||document.hidden||!latest||latest.error||latest.blanking||latest.spectrum_generation!==f[0])return;
 if(performance.now()-lastArrival>300)return clearPlot();
 const bins=f[3];
 freshCount++;
 if(!bins.length)return clearPlot('Silent');
 const [lo,hi]=bounds(bins), step=canvas.width/bins.length, scale=canvas.height/(hi-lo);
 ctx.clearRect(0,0,canvas.width,canvas.height);
 ctx.fillStyle=accent;ctx.beginPath();
 for(let i=0;i<bins.length;i++){
  const h=Math.round((bins[i]-lo)*scale),x=Math.round(i*step);
  ctx.rect(x,canvas.height-h,Math.round((i+1)*step)-x-1,h);
 }
 ctx.fill();paintedCount++;
 if(label.textContent!=='Live'){label.className='live';label.textContent='Live'}
}
function receiveFrame(f){
 if(!f||!latest?.channel||latest.error||latest.blanking||latest.spectrum_generation!==f[0])return clearPlot(latest?.blanking?'Tuning':'Unavailable');
 if(lastGeneration!==f[0]){lastGeneration=f[0];lastId=0}
 if(!Number.isSafeInteger(f[2])||f[2]<=lastId)return;
 if(!Array.isArray(f[3])||(f[3].length&&f[3].length!==(chart==='rf'?160:133))||!f[3].every(Number.isFinite))return clearPlot();
 lastId=f[2]; lastArrival=performance.now();lastSample=f[1];pending=f;
 if(!scheduled){scheduled=true;requestAnimationFrame(paint)}
}
function selectChart(name){
 stream?.close();chart=name;lastGeneration=null;lastId=0;clearPlot();
 for(const id of ['audio','rf']){
  const button=$('chart-'+id);button.classList.toggle('active',id===name);button.setAttribute('aria-pressed',String(id===name));
 }
 const ticks=name==='rf'?['−300k','−150k','Tuned','+150k','+300 kHz']:audioAxis;
 axis.forEach((el,i)=>el.textContent=ticks[i]);
 canvas.setAttribute('aria-label',(name==='rf'?'RF relative to tuned channel':'Audio')+' spectrum, adaptive dBFS');
 accent=getComputedStyle(canvas).getPropertyValue('--accent-primary');
 if(document.hidden)return;
 const feed=stream=new EventSource('/api/spectrum/'+name);
 feed.onmessage=e=>{if(feed===stream)receiveFrame(JSON.parse(e.data))};
 feed.onerror=()=>{if(feed===stream)clearPlot()};
}
for(const name of ['audio','rf'])$('chart-'+name).onclick=()=>{if(chart!==name)selectChart(name)};
document.addEventListener('visibilitychange',()=>selectChart(chart));
selectChart(chartParams.get('chart')==='rf'?'rf':'audio');
setInterval(()=>{
 if(performance.now()-lastArrival>450&&['Silent','Live'].includes(label.textContent))clearPlot();
},100);
if(chartParams.has('fps')||chartParams.get('local')==='1'){
 $('fps').hidden=false;
 let start=performance.now(),count=0;
 setInterval(()=>{
  const now=performance.now();
  $('fps').textContent=((paintedCount-count)*1000/(now-start)).toFixed(1)+' fps';
  count=paintedCount;start=now;
 },10000);
}
function render(s){
 if(!latest||latest.error)$('error').textContent='';
 if(s!==latest)drawSpectrum(s);
 const v=controllerAdapter.view(s), c=v.channel;
 if(s!==latest)updateSample(s,c,v.threshold);
 latest=s;
 $('link').textContent='Controller online';$('link').className='badge online';
 $('name').textContent=c?(c.label||c.id):'No preset confirmed';
 $('tuned-frequency').textContent=c?(c.frequency/1e6).toFixed(4)+' MHz · '+c.mode:'—';
 $('detail').textContent='Global threshold '+db(v.threshold);
 $('state').textContent=s.error?'Controller failure':s.scanning?(s.signal_hold?'Signal hold · scanning paused':'Scanning'):'Manual hold';
 $('state').className=s.error?'failure':'';
 const eligible=s.config.channels.filter(ch=>ch.include_in_scan ?? (s.config.banks.includes(ch.bank)&&!ch.lockout)), index=eligible.findIndex(ch=>ch.id===s.channel);
 $('progress').textContent=s.scanning?(index>=0?'Scan position '+(index+1)+' of '+eligible.length+' eligible presets':'Scan position unavailable'):'Scan stopped · '+eligible.length+' eligible presets';
 if(s.scanning&&c&&c.id!==lastObserved){recent.unshift(c.label||c.id);recent=recent.slice(0,3);lastObserved=c.id}else if(!s.scanning)lastObserved=null;
 $('recent').textContent=recent.length?'Recently observed (sampled): '+recent.join(' · '):'Recently observed: unavailable';
 $('threshold-marker').hidden=!Number.isFinite(v.threshold);if(!$('threshold-marker').hidden)$('threshold-marker').style.left=pos(v.threshold)+'%';
 for(const id of ['scan','hold'])$(id).disabled=busy;for(const [id,limit] of [['threshold-down',-160],['threshold-up',0]])$(id).disabled=busy||!Number.isFinite(v.threshold)||v.threshold===limit;document.querySelectorAll('#settings-menu button[type=submit],#presets-menu form button,#presets-menu form input,#presets-menu form select').forEach(x=>x.disabled=busy);$('skip').disabled=busy||!s.scanning;
 $('scan').className=s.scanning?'active':'';$('hold').className=s.scanning?'':'active';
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
function offline(message){drawSpectrum(null);latest=null;lastObserved=null;listKey=null;$('state').textContent='Controller unavailable';$('state').className='failure';$('detail').textContent='Threshold unavailable';$('progress').textContent='Scan position unavailable';$('recent').textContent='Recently observed: unavailable';$('link').textContent='Controller offline';$('link').className='badge offline';$('name').textContent='Controller status unavailable';$('tuned-frequency').textContent='—';clearSample();$('threshold-marker').hidden=true;$('error').textContent=message;document.querySelectorAll('main button, #presets-menu button, #presets-menu input, #settings-menu button[type=submit]').forEach(x=>x.disabled=true)}
async function request(req,settings=false){if(busy||!latest)return false;busy=true;generation++;render(latest);const target=settings?$(settings==='scan'?'scan-settings-message':'settings-message'):$('error');target.textContent='';try{const r=await fetch(req.path,{method:req.method,headers:{'Content-Type':'application/json'},body:JSON.stringify(req.body)});const data=await r.json();if(!r.ok){if(r.status===409){target.textContent='Revision conflict: changes were not saved. Reload the form and retry.';await refresh();return false}throw Error(data.error||'Request failed')}render(data);target.textContent=settings?'Saved by controller':'';return true}catch(e){clearSample();target.textContent=e.message;return false}finally{busy=false;if(latest)render(latest)}}
async function refresh(){const r=await fetch('/api/status',{cache:'no-store',signal:AbortSignal.timeout(1500)});if(!r.ok)throw Error('Status unavailable');const s=await r.json();controllerAdapter.view(s);render(s)}
async function poll(){if(polling||busy)return;polling=true;const g=generation;try{const r=await fetch('/api/status',{cache:'no-store',signal:AbortSignal.timeout(1500)});if(!r.ok)throw Error('Status unavailable');const s=await r.json();controllerAdapter.view(s);if(!busy&&g===generation)render(s)}catch(e){if(!busy&&g===generation)offline(e.message)}finally{polling=false}}
function mutate(fn,revision,settings=false){if(!latest)return;const s=revision?{...latest,revision}:latest;return request(controllerAdapter.edit(s,fn),settings)}
for(const [id,delta] of [['threshold-down',-1],['threshold-up',1]])$(id).onclick=()=>{if(!latest)return;const {threshold}=controllerAdapter.view(latest);if(Number.isFinite(threshold))request({method:'POST',path:'/api/threshold',body:{threshold:Math.max(-160,Math.min(0,threshold+delta)),revision:latest.revision}})};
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
if(new URLSearchParams(location.search).get('local')==='1')$('audio-row').hidden=true;else{const u=new URL(location.href);u.port='8000';u.pathname='/scanner.mp3';u.search='';u.hash='';const a=$('audio');a.src=u.href;a.addEventListener('playing',()=>{$('audio-status').textContent=''});a.play().catch(e=>{$('audio-status').textContent=e.name==='NotAllowedError'?'Tap play to listen':'Audio could not start; press play to retry'})}
poll();setInterval(poll,250);