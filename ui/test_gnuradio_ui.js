const {test}=require('node:test');
const assert=require('node:assert/strict');
const ui=require('./scanner-ui.js');
test('bank changes target only the requested bank',()=>assert.deepEqual(ui.bankRequest('air'),['bank',{bank:'air'}]));
test('threshold identifies its mode or preset scope',()=>{
 assert.deepEqual(ui.thresholdRequest(-44,'mode',{mode:'AM',bank:'air',index:0,revision:'v1'}),['threshold',{threshold:-44,scope:'mode',mode:'AM'}]);
 assert.deepEqual(ui.thresholdRequest(-51,'preset',{mode:'AM',bank:'air',index:0,revision:'v1'}),['threshold',{threshold:-51,scope:'preset',bank:'air',index:0,revision:'v1'}]);
});
test('preset threshold requires confirmed selection',()=>assert.throws(()=>ui.thresholdRequest(-50,'preset',{index:null}),/preset/i));
test('lockout request is versioned and targets current bank and preset',()=>assert.deepEqual(ui.lockoutRequest({bank:'air',index:1,revision:'x'},true),['lockout',{bank:'air',index:1,revision:'x',locked:true}]));
test('unknown signal and threshold are never rendered as zero',()=>assert.equal(ui.db(null),'Unavailable'));
