import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,readFileSync,writeFileSync,copyFileSync,symlinkSync,rmSync,existsSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {resolve,join} from 'node:path';
import {spawnSync} from 'node:child_process';
import {loadProfile,verifyCommand,dashboard} from '../scripts/reliability_verify.mjs';
const root=resolve(new URL('..',import.meta.url).pathname);const native=resolve('reliability-profiles/self-healing-order.json');const trusted=resolve('reliability-profiles/trusted-handler/verify-fixed.json');
const temp=fn=>{let p=mkdtempSync(join(tmpdir(),'reliability-verify-'));try{return fn(p)}finally{rmSync(p,{recursive:true,force:true})}};
function nativeBad(fn){return temp(p=>{let r=JSON.parse(readFileSync(native));fn(r);let f=join(p,'profile.json');writeFileSync(f,JSON.stringify(r));assert.throws(()=>loadProfile(f))})}
function withTrusted(fn){return temp(p=>{for(let f of ['fixed.py','sqs-idempotency.json','verify-fixed.json'])copyFileSync(resolve('reliability-profiles/trusted-handler',f),join(p,f));return fn(p,join(p,'verify-fixed.json'))})}
test('native read-only plan retains stable contract ID and byte revision',()=>{let r=verifyCommand([native]);assert.equal(r.code,0);let x=JSON.parse(r.text);assert.equal(x.contractId,'order-self-heal.v1');assert.equal(x.decision,'PLAN_ONLY');assert.equal(x.executionApproved,false);assert.equal(x.invariants.length,7)});
test('actual CLI exposes verify help',()=>{let p=spawnSync(process.execPath,['bin/aws-emulator-mcp.mjs','verify','--help'],{encoding:'utf8'});assert.equal(p.status,0);assert.match(p.stdout,/verify init/)});
test('native rejects hidden invariant',()=>nativeBad(r=>r.invariants.pop()));
test('native rejects source drift',()=>nativeBad(r=>r.sourceSha256['worker.py']='0'.repeat(64)));
test('native rejects unreviewed build',()=>nativeBad(r=>r.engineVersion='Version: 9.9.9'));
test('profile rejects arbitrary command field',()=>nativeBad(r=>r.command='anything'));
test('trusted profile read-only exact bytes',()=>assert.equal(loadProfile(trusted).plan.reviewedInputs.appSha256.length,64));
test('trusted handler changed bytes rejected',()=>withTrusted((p,f)=>{writeFileSync(join(p,'fixed.py'),'print(1)');assert.throws(()=>loadProfile(f))}));
test('trusted profile cannot escape parent',()=>withTrusted((p,f)=>{let r=JSON.parse(readFileSync(f));r.app='../fixed.py';writeFileSync(f,JSON.stringify(r));assert.throws(()=>loadProfile(f))}));
test('trusted profile cannot omit required case check',()=>withTrusted((p,f)=>{let r=JSON.parse(readFileSync(f));r.invariants.pop();writeFileSync(f,JSON.stringify(r));assert.throws(()=>loadProfile(f))}));
test('initializer creates exact reviewed profile without executing app',()=>withTrusted((p)=>{let f=join(p,'new-profile.json'),r=verifyCommand(['init',join(p,'fixed.py'),join(p,'sqs-idempotency.json'),'--contract-id','reviewed-app.v1','--engine-version','1.0.1413','--out',f]);assert.equal(r.code,0);assert.equal(loadProfile(f).plan.contractId,'reviewed-app.v1');assert.equal(verifyCommand(['init',join(p,'fixed.py'),join(p,'sqs-idempotency.json'),'--contract-id','reviewed-app.v1','--engine-version','1.0.1413','--out',f]).code,2)}));
test('trusted app run cannot start without explicit approval and makes HOLD dashboard',()=>temp(p=>{let out=join(p,'run');let r=verifyCommand([trusted,'--run','--out',out]);assert.equal(r.code,1);let d=JSON.parse(readFileSync(join(out,'verification.json')));assert.equal(d.decision,'HOLD');assert.equal(d.executionFresh,false);assert.match(readFileSync(join(out,'dashboard.html'),'utf8'),/HOLD · NOT VERIFIED/)}));
test('native run refuses missing tool paths',()=>temp(p=>{let r=verifyCommand([native,'--run','--out',join(p,'run')]);assert.equal(r.code,1)}));
test('output directory cannot be overwritten',()=>temp(p=>{let r=verifyCommand([native,'--run','--out',p]);assert.equal(r.code,2);assert.equal(existsSync(join(p,'verification.json')),false)}));
test('dashboard escapes injected text and never grants deploy authority',()=>{let d=dashboard({project:'<script>alert(1)</script>',contractId:'x',runner:'trusted-app-case-v1',decision:'HOLD',metrics:{},checks:[{name:'<img src=x>',pass:false}],notes:['<a>'],coverage:'x',profileSha256:'x',engineVersion:'x'});assert(!d.includes('<script>alert'));assert.match(d,/&lt;script&gt;/);assert.match(d,/Deployment authority: none/)});
