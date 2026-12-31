'use strict';
const assert=require('assert');
const adapter=require('./controller-adapter');
const s={revision:'r',channel:'a',config:{global_threshold:-45,mode_thresholds:{AM:-90,FM:-80},banks:['Legacy'],channels:[{id:'a',mode:'AM',threshold:-46}]}};
assert.equal(adapter.view(s).threshold,-45);
console.log('global adapter ok');
