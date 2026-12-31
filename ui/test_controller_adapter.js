'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const adapter=require('./controller-adapter.js');
const status={revision:'r1',scanning:true,channel:'a',signal:-70,signal_hold:false,blanking:false,error:null,config:{channels:[{id:'a',label:'Tower',frequency:123700000,mode:'AM',bank:'Air',lockout:false}],banks:['Air'],mode_thresholds:{AM:-80,FM:-85},global_threshold:-80,hang:2,min_hold:60,dwell:.5,blank:.25}};
test('maps actual controller state and applies versioned config edits without losing fields',()=>{
 const view=adapter.view(status);
 assert.equal(view.channel.label,'Tower'); assert.equal(view.threshold,-80);
 const request=adapter.edit(status,c=>{c.channels[0].lockout=true});
 assert.equal(request.method,'PUT');assert.equal(request.path,'/api/config');assert.equal(request.body.revision,'r1');
 assert.equal(request.body.config.channels[0].lockout,true);assert.equal(status.config.channels[0].lockout,false);
 assert.equal(request.body.config.hang,2);
});
test('action requests carry the current revision',()=>assert.deepEqual(adapter.action(status,'skip'),{method:'POST',path:'/api/action',body:{action:'skip',revision:'r1'}}));
test('unknown channel does not invent receiver state',()=>assert.equal(adapter.view({...status,channel:'missing'}).channel,null));
