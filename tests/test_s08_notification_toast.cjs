const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('servicios/consola-s08/ui/static/app.js','utf8');
const from=source.indexOf('/* Avisos de transiciones autorizadas.');
const to=source.indexOf('const themeKey = "netlab360.theme.v1";',from);
assert(from>=0&&to>from);const context={setTimeout,clearTimeout};vm.createContext(context);vm.runInContext(source.slice(from,to),context);
const {select,ledgerClaim,patternFor,tone}=context.NetlabToast;const now=Date.parse('2026-12-15T02:45:00Z'),stamp=new Date(now-10000).toISOString(),old=new Date(now-300000).toISOString();
const a={rule:'TEST',resource:'HQ',title:'Dato de prueba',severity:'warning',started_at_utc:stamp,state:'firing'};
const current={transport:'OK',queried_at_utc:stamp,records:[a],truncated:false};
const hist={transport:'OK',records:[{...a,event:'firing',received_at_utc:stamp}]};
let n=0;function check(fn){fn();n++;}
check(()=>assert.equal(select({current,history:hist},now).events.length,1));
check(()=>assert.equal(select({current:{...current,records:[{...a,severity:'unknown'}]}},now).events.length,0));
check(()=>assert.equal(select({current:{...current,records:[{...a,severity:'info'}]}},now).events.length,0));
check(()=>assert.equal(select({current:{...current,queried_at_utc:old}},now).events.length,0));
check(()=>assert.equal(select({current:{...current,transport:'UNAVAILABLE'}},now).events.length,0));
check(()=>assert.equal(select({history:{...hist,records:[{...hist.records[0],received_at_utc:old}]}},now).events.length,0));
const resolved={transport:'OK',records:[{...a,event:'resolved',ended_at_utc:stamp,received_at_utc:stamp}]};
check(()=>assert.equal(select({current,history:resolved},now).events.filter(x=>x.kind==='resolved').length,0));
check(()=>assert.equal(select({current:{...current,records:[],truncated:true},history:resolved},now).events.length,0));
check(()=>assert.equal(select({history:resolved},now).events.length,0));
check(()=>assert.equal(select({current:{...current,records:[]},history:resolved},now).events[0].kind,'resolved'));
check(()=>assert.equal(select({security:{transport:'OK',records:[{...a,event:'security'}]}},now).events[0].kind,'security'));
check(()=>assert.equal(select({security:{transport:'INVALID',records:[{...a,event:'security'}]}},now).events.length,0));
const pending=select({current:{...current,records:[{...a,state:'pending',started_at_utc:old}]}},now);
check(()=>assert.equal(select({current:{...current,records:[{...a,started_at_utc:old}]}},now,pending.observed).events[0].kind,'firing'));
const s='a'.repeat(64),other='b'.repeat(64),keys=['1','2','3','4'].map(x=>x.repeat(64));let log=[];
check(()=>{let x=ledgerClaim(log,s,keys[0],now);assert(x.show);log=x.entries;});
check(()=>assert.equal(ledgerClaim(log,s,keys[0],now).show,false));
check(()=>{for(const k of keys.slice(1,3)){const x=ledgerClaim(log,s,k,now);assert(x.show);log=x.entries;}assert.equal(ledgerClaim(log,s,keys[3],now).show,false);});
check(()=>assert.equal(ledgerClaim(log,other,keys[0],now).show,true));
check(()=>assert.equal(ledgerClaim(log,s,keys[0],now+300001).show,true));
// Comprobamos las señales originales elegidas y el umbral sin emitir sonido ni usar datos reales.
check(()=>assert.equal(patternFor({kind:'resolved',row:{severity:'critical'}}),'A'));
check(()=>assert.equal(patternFor({kind:'firing',row:{severity:'critical'}}),'D'));
check(()=>assert.equal(patternFor({kind:'firing',row:{severity:'warning'}}),'C'));
function fakeAudio(){
  const notes=[],peak=[];
  const ctx={currentTime:0,destination:{},createOscillator(){const item={};notes.push(item);return {frequency:{setValueAtTime(v){item.from=v;},linearRampToValueAtTime(v){item.to=v;}},connect(){},disconnect(){},start(t){item.start=t;},stop(t){item.stop=t;}};},createGain(){return {gain:{setValueAtTime(){},linearRampToValueAtTime(v){peak.push(v);},exponentialRampToValueAtTime(){}},connect(){},disconnect(){}};}};
  return {ctx,notes,peak};
}
check(()=>{const {ctx,notes,peak}=fakeAudio();assert(tone(ctx,'C'));assert.deepEqual(notes.map(n=>n.from),[950,660,950,660]);assert.equal(notes.length,4);assert(peak.every(v=>v<=.35));});
check(()=>{const {ctx,notes}=fakeAudio();assert(tone(ctx,'D'));assert.deepEqual(notes.map(n=>[n.from,n.to]),[[600,1250],[600,1250]]);});
check(()=>{const {ctx,notes}=fakeAudio();assert(tone(ctx,'A'));assert.deepEqual(notes.map(n=>n.from),[880,1100]);assert.equal(tone(ctx,'X'),false);});
check(()=>{const {ctx}=fakeAudio();assert(tone(ctx,'C'));assert(tone(ctx,'C'));assert.equal(tone(ctx,'C'),false);});
check(()=>{const d={dataset:{}};const paint=context.NetlabIdleWarning.paint;assert.equal(paint(d,11,true),false);assert.equal(d.dataset.countdown,'normal');assert.equal(paint(d,10,true),true);assert.equal(d.dataset.countdown,'urgent');assert.equal(paint(d,0,true),true);assert.equal(paint(d,50,true),false);assert.equal(paint(d,5,false),false);});
// Contrastamos la contención y liberación sin abrir un navegador ni usar almacenamiento persistente.
(async()=>{
  const occupied=new Set();
  const locks={request(name,options,callback){
    assert.equal(options.ifAvailable,true);
    if(occupied.has(name))return Promise.resolve(callback(null));
    occupied.add(name);return Promise.resolve().then(()=>callback({name})).finally(()=>occupied.delete(name));
  }};
  const {holdLock,reset}=context.NetlabToast;
  assert.equal(await holdLock('event',10000,()=>true,locks),true);n++;
  assert.equal(await holdLock('event',10000,()=>true,locks),false);n++;
  assert.equal(await holdLock('denied',10000,()=>false,locks),false);n++;
  await assert.rejects(holdLock('failure',10000,()=>true,{request(){throw Error('LOCK_ERROR');}}));n++;
  reset();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(occupied.size,0);n++;
  assert.equal(await holdLock('event',10000,()=>true,locks),true);n++;
  reset();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(occupied.size,0);n++;
  // Simulamos la activación de audio sin reproducir señales ni afirmar que el navegador real las permita.
  const {armAudio}=context.NetlabToast;
  let created=0,resumed=0;
  context.AudioContext=class {
    constructor(){created++;this.state="suspended";}
    async resume(){resumed++;this.state="running";}
    async close(){this.state="closed";}
  };
  assert.equal(await armAudio(()=>true,false),false);n++;
  assert.equal(await armAudio(()=>false,true),false);n++;
  assert.equal(created,0);n++;
  assert.equal(await armAudio(()=>true,true),true);n++;
  assert.equal(await armAudio(()=>true,true),true);n++;
  assert.equal(created,1);assert.equal(resumed,1);n++;
  reset();
  context.AudioContext=class {constructor(){this.state="suspended";}async resume(){throw Error("BLOCKED");}async close(){}};
  assert.equal(await armAudio(()=>true,true),false);n++;
  reset();
  console.log('TOAST_UNIT='+n+'/'+n+' | DATOS_SINTETICOS=SOLO_TEST');
})().catch(error=>{context.NetlabToast.reset();console.error(error);process.exitCode=1;});
