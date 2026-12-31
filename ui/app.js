'use strict';
const $=id=>document.getElementById(id);
let latest=null, busy=false, polling=false, generation=0, editing=null, editRevision=null, settingsRevision=null, recent=[], lastObserved=null, listKey=null;
const db=v=>Number.isFinite(v)?v.toFixed(1)+' dBFS':'Unavailable';
function render(s){
 const v=controllerAdapter.view(s), c=v.channel; latest=s;
 $('link').textContent='Controller online';$('link').className='badge online';
 $('name').textContent=c?(c.label||c.id):'No preset confirmed';
 $('tuned-frequency').textContent=c?(c.frequency/1e6).toFixed(4)+' MHz · '+c.mode:'—';
 $('detail').textContent=(c?c.bank+' · ':'')+(s.blanking?'Power blanked · ':'')+'Threshold '+db(v.threshold)+(c?(Object.hasOwn(c,'threshold')?' · this preset':' · '+c.mode+' default'):'');
 $('state').textContent=s.error?'Controller failure':s.scanning?(s.signal_hold?'Signal hold · scanning paused':'Scanning'):'Manual hold';
 $('state').className=s.error?'failure':'';
 const eligible=s.config.channels.filter(ch=>s.config.banks.includes(ch.bank)&&!ch.lockout), index=eligible.findIndex(ch=>ch.id===s.channel);
 $('progress').textContent=s.scanning?(index>=0?'Scan position '+(index+1)+' of '+eligible.length+' eligible presets':'Scan position unavailable'):'Scan stopped · '+eligible.length+' eligible presets';
 if(s.scanning&&c&&c.id!==lastObserved){recent.unshift(c.label||c.id);recent=recent.slice(0,3);lastObserved=c.id}else if(!s.scanning)lastObserved=null;
 $('recent').textContent=recent.length?'Recently observed (sampled): '+recent.join(' · '):'Recently observed: unavailable';
 const signal=s.blanking?null:s.signal; $('signal-value').textContent=db(signal);
 const pos=n=>Math.max(0,Math.min(100,(n+160)/160*100));
 $('signal-fill').style.width=Number.isFinite(signal)?pos(signal)+'%':'0%';$('threshold-marker').hidden=!Number.isFinite(v.threshold);if(!$('threshold-marker').hidden)$('threshold-marker').style.left=pos(v.threshold)+'%';
 $('signal-meter').setAttribute('aria-label','Signal '+db(signal)+', threshold '+db(v.threshold));
 for(const id of ['scan','hold'])$(id).disabled=busy;for(const [id,limit] of [['threshold-down',-160],['threshold-up',0]])$(id).disabled=busy||!c||!Number.isFinite(v.threshold)||v.threshold===limit;document.querySelectorAll('#settings-menu button[type=submit]').forEach(x=>x.disabled=busy);$('skip').disabled=busy||!s.scanning;$('lockout').disabled=busy||!c||s.scanning;$('threshold-set').disabled=busy||!c||s.scanning;
 $('threshold-reset').disabled=busy||!c||!Object.hasOwn(c,'threshold');
 $('scan').className=s.scanning?'active':'';$('hold').className=s.scanning?'':'active';
 $('lockout').textContent=c&&c.lockout?'Unlock current preset':'Lock out current preset';
 const key=s.revision+':'+busy;
 if(listKey!==key){listKey=key;
 const banks=$('banks');banks.replaceChildren();
 const names=[...new Set([...s.config.banks,...s.config.channels.map(ch=>ch.bank)])];
 for(const name of names){const label=document.createElement('label'),input=document.createElement('input');input.type='checkbox';input.checked=s.config.banks.includes(name);input.disabled=busy;input.setAttribute('aria-label','Enable bank '+name);input.onchange=()=>mutate(cfg=>{cfg.banks=cfg.banks.filter(x=>x!==name);if(input.checked)cfg.banks.push(name)});label.append(input,document.createTextNode(' '+name+' '));banks.append(label)}
 const list=$('presets');list.replaceChildren();
 for(const ch of s.config.channels){const row=document.createElement('div'),title=document.createElement('span'),select=document.createElement('button'),edit=document.createElement('button'),del=document.createElement('button');row.className='remove-row';title.textContent=(ch.label||ch.id)+' · '+(ch.frequency/1e6).toFixed(4)+' MHz '+ch.mode+' · '+ch.bank+(ch.lockout?' · locked out':'');select.textContent='Select';select.setAttribute('aria-label','Select '+(ch.label||ch.id));select.disabled=busy;select.onclick=()=>request({method:'POST',path:'/api/select',body:{channel:ch.id,revision:s.revision}});edit.textContent='Edit';edit.setAttribute('aria-label','Edit '+(ch.label||ch.id));del.textContent='Remove';del.setAttribute('aria-label','Remove '+(ch.label||ch.id));edit.disabled=del.disabled=busy;edit.onclick=()=>startEdit(ch,s.revision);del.onclick=()=>{if(confirm('Remove '+(ch.label||ch.id)+'?'))mutate(cfg=>{cfg.channels=cfg.channels.filter(x=>x.id!==ch.id)},s.revision)};row.append(title,select,edit,del);list.append(row)}
 }
 if(s.error)$('error').textContent=s.error;
}
function offline(message){latest=null;lastObserved=null;listKey=null;$('state').textContent='Controller unavailable';$('state').className='failure';$('detail').textContent='Threshold unavailable';$('progress').textContent='Scan position unavailable';$('recent').textContent='Recently observed: unavailable';$('link').textContent='Controller offline';$('link').className='badge offline';$('name').textContent='Controller status unavailable';$('tuned-frequency').textContent='—';$('signal-value').textContent='Unavailable';$('signal-fill').style.width='0%';$('threshold-marker').hidden=true;$('error').textContent=message;document.querySelectorAll('main button, #banks input, #settings-menu button[type=submit]').forEach(x=>x.disabled=true)}
async function request(req,settings=false){if(busy||!latest)return false;busy=true;generation++;render(latest);const target=settings?$('settings-message'):$('error');target.textContent='';try{const r=await fetch(req.path,{method:req.method,headers:{'Content-Type':'application/json'},body:JSON.stringify(req.body)});const data=await r.json();if(!r.ok){if(r.status===409){target.textContent='Revision conflict: changes were not saved. Reload the form and retry.';await refresh();return false}throw Error(data.error||'Request failed')}render(data);target.textContent=settings?'Saved by controller':'';return true}catch(e){target.textContent=e.message;return false}finally{busy=false;if(latest)render(latest)}}
async function refresh(){const r=await fetch('/api/status',{cache:'no-store'});if(!r.ok)throw Error('Status unavailable');const s=await r.json();controllerAdapter.view(s);render(s)}
async function poll(){if(polling||busy)return;polling=true;const g=generation;try{const r=await fetch('/api/status',{cache:'no-store'});if(!r.ok)throw Error('Status unavailable');const s=await r.json();controllerAdapter.view(s);if(!busy&&g===generation)render(s)}catch(e){if(!busy&&g===generation)offline(e.message)}finally{polling=false}}
function mutate(fn,revision,settings=false){if(!latest)return;const s=revision?{...latest,revision}:latest;return request(controllerAdapter.edit(s,fn),settings)}
for(const [id,delta] of [['threshold-down',-1],['threshold-up',1]])$(id).onclick=()=>{if(!latest)return;const {channel,threshold}=controllerAdapter.view(latest);if(channel&&Number.isFinite(threshold))request({method:'POST',path:'/api/threshold',body:{channel:channel.id,threshold:Math.max(-160,Math.min(0,threshold+delta)),revision:latest.revision}})};
$('threshold-reset').onclick=()=>{if(!latest)return;const {channel}=controllerAdapter.view(latest);if(channel)request({method:'POST',path:'/api/threshold',body:{channel:channel.id,threshold:null,revision:latest.revision}})};
for(const name of ['scan','hold','skip'])$(name).onclick=()=>latest&&request(controllerAdapter.action(latest,name));
$('lockout').onclick=()=>{const c=controllerAdapter.view(latest).channel;if(c)mutate(cfg=>{const x=cfg.channels.find(x=>x.id===c.id);x.lockout=!x.lockout})};
$('threshold-form').onsubmit=e=>{e.preventDefault();const c=controllerAdapter.view(latest).channel, value=Number($('threshold-value').value);if(!c||!Number.isFinite(value)||value< -160||value>0)return;mutate(cfg=>{if($('threshold-scope').value==='mode')cfg.mode_thresholds[c.mode]=value;else cfg.channels.find(x=>x.id===c.id).threshold=value})};
function loadSettings(){if(latest){settingsRevision=latest.revision;for(const [id,key] of [['setting-dwell','dwell'],['setting-min-hold','min_hold'],['setting-hang','hang'],['setting-blank','blank']])$(id).value=latest.config[key]}}
$('settings-menu').querySelector('summary').addEventListener('click',()=>{if(!$('settings-menu').open)loadSettings()});
$('settings-form').onsubmit=e=>{e.preventDefault();mutate(cfg=>{cfg.dwell=Number($('setting-dwell').value);cfg.min_hold=Number($('setting-min-hold').value);cfg.hang=Number($('setting-hang').value);cfg.blank=Number($('setting-blank').value)},settingsRevision,true).then(ok=>{if(ok)settingsRevision=latest.revision})};
function startEdit(ch,revision){editing=ch.id;editRevision=revision;if(!$('settings-menu').open)loadSettings();$('settings-menu').open=true;$('preset-name').value=ch.label||'';$('preset-frequency').value=ch.frequency/1e6;$('preset-mode').value=ch.mode;$('preset-bank').value=ch.bank;$('preset-lockout').checked=ch.lockout;$('save-preset').textContent='Save preset';$('preset-name').focus()}
function resetEdit(){editing=null;editRevision=latest?.revision||null;$('preset-form').reset();$('save-preset').textContent='Add preset'}
$('cancel-edit').onclick=resetEdit;
function newId(){const bytes=new Uint8Array(16);crypto.getRandomValues(bytes);return Array.from(bytes,x=>x.toString(16).padStart(2,'0')).join('')}
$('preset-form').onsubmit=async e=>{e.preventDefault();if(!latest)return;const label=$('preset-name').value.trim(),bank=$('preset-bank').value.trim(), f=Number($('preset-frequency').value)*1e6;if(!label||!bank||Math.abs(f-Math.round(f))>0.00001||f<24000000||f>1700000000){$('settings-message').textContent='Enter a name, bank, and frequency to the nearest Hz';return}const id=editing||newId(), mode=$('preset-mode').value,lockout=$('preset-lockout').checked, revision=editing?editRevision:latest.revision;const ok=await mutate(cfg=>{const old=cfg.channels.find(c=>c.id===id);const channel={...(old||{}),id,label,bank,frequency:Math.round(f),mode,lockout};if(old)cfg.channels[cfg.channels.indexOf(old)]=channel;else cfg.channels.push(channel)},revision,true);if(ok)resetEdit()};
if(new URLSearchParams(location.search).get('local')==='1')$('audio-row').hidden=true;else{const u=new URL(location.href);u.port='8000';u.pathname='/scanner.mp3';u.search='';u.hash='';const a=$('audio');a.src=u.href;a.addEventListener('playing',()=>{$('audio-status').textContent=''});a.play().catch(e=>{$('audio-status').textContent=e.name==='NotAllowedError'?'Tap play to listen':'Audio could not start; press play to retry'})}
poll();setInterval(poll,500);
