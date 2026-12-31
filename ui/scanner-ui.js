'use strict';
const scannerUI = (() => {
 const confirmed=s=>typeof s.bank==='string' && Number.isInteger(s.index) && s.index>=0 && typeof s.revision==='string';
 function bankRequest(bank){if(typeof bank!=='string'||!bank)throw Error('Select a bank');return ['bank',{bank}];}
 function thresholdRequest(threshold,scope,s){
  if(!Number.isFinite(threshold)||threshold < -250||threshold > 100)throw Error('Threshold must be between -250 and 100 dBFS');
  if(scope==='preset'){if(!confirmed(s))throw Error('No confirmed preset');return ['threshold',{threshold,scope,bank:s.bank,index:s.index,revision:s.revision}];}
  if(scope==='mode' && typeof s.mode==='string' && s.mode)return ['threshold',{threshold,scope,mode:s.mode}];
  throw Error('No confirmed mode');
 }
 function lockoutRequest(s,locked){if(!confirmed(s))throw Error('No confirmed preset');return ['lockout',{bank:s.bank,index:s.index,revision:s.revision,locked}];}
 function db(v){return typeof v==='number'&&Number.isFinite(v)?v.toFixed(1)+' dBFS':'Unavailable';}
 return {confirmed,bankRequest,thresholdRequest,lockoutRequest,db};
})();
if(typeof module!=='undefined')module.exports=scannerUI;
