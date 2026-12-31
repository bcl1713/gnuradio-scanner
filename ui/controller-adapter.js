'use strict';
// The only mapping between the dashboard and scanner.py/api.py's HTTP contract.
const controllerAdapter = (() => {
 function view(s) {
  if (!s || !s.config || !Array.isArray(s.config.channels) || !Array.isArray(s.config.banks) || typeof s.revision !== 'string') throw Error('Unsupported controller status');
  const channel=s.config.channels.find(c=>c.id===s.channel)||null;
  return {channel,threshold:channel?(channel.threshold ?? s.config.mode_thresholds[channel.mode]):null};
 }
 function action(s,name){return {method:'POST',path:'/api/action',body:{action:name,revision:s.revision}};}
 function edit(s,mutate){const config=JSON.parse(JSON.stringify(s.config));mutate(config);return {method:'PUT',path:'/api/config',body:{config,revision:s.revision}};}
 return {view,action,edit};
})();
if(typeof module!=='undefined') module.exports=controllerAdapter;
