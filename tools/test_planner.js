const fs=require('fs'),assert=require('assert'),R=process.env.HOME+'/Projects/expedition-planner/';
const P=require(R+'static/planner.js'); const pr=JSON.parse(fs.readFileSync(R+'data/prices_cache.json')).prices;
const u=n=>{const v=pr[n.toLowerCase()];return v==null?null:(v.div??v)}; const val=l=>l.map(i=>({...i,value:u(i.item)==null?null:u(i.item)*i.qty}));
const rolls=val(JSON.parse(fs.readFileSync(R+'data/verisium_rolls.json')).rolls); const cost=u('Liquid Verisium');
const it=(n,v,k='r')=>({qty:1,item:k+n,value:v,runes:Array.from({length:n},(_,i)=>k+i)});
const rem=(id,items,x={})=>({id,name:'R'+id,x:id*100,y:0,items,carrySlots:[0],...x});
const L=[rem(1,[it(3,.01)]),rem(2,[it(4,.02),it(3,.3,'q')]),rem(3,[it(5,.01),it(4,.1,'z')]),rem(4,[it(6,.01),it(3,.4,'w')]),rem(5,[it(4,1),it(4,.01,'y')]),rem(6,[it(6,.01),it(3,2,'v')]),rem(7,[it(3,.01)],{rerolled:true}),rem(8,[it(3,.01),it(5,.02,'p')],{pinned:0})];
const run=o=>{const p=P.plan(L,null,{rolls,rerollCost:cost,legCost:()=>1,...o},[]);return Object.fromEntries(p.steps.map(s=>[s.id,[s.waves,p.advice.find(a=>a.id===s.id).verdict,p.advice.find(a=>a.id===s.id).why]]))};
const f=run({}); console.log(f); assert.equal(Object.keys(f).length,8);
assert.deepEqual([1,2,3,4,5,6,7,8].map(i=>f[i][0]),[3,4,5,6,4,f[6][0],3,3]); assert.equal(f[1][1],'reroll');assert.equal(f[2][1],'reroll');for(const i of [4,5,6,7,8])assert.equal(f[i][1],'keep');
const v=run({style:'value'}); console.log('value',Object.values(v).map(x=>x[0]+x[1]).join(' '));
const nr=P.plan(L,null,{style:"value",legCost:()=>1},L.map(r=>({owner:r.id,items:r.items}))); assert(nr.advice[0].typical!=null);
// a roll is random: one reward only, so its mean must equal the hand average for a lone remnant
const one=P.plan([rem(1,[it(3,.01)])],null,{rolls,rerollCost:cost,legCost:()=>1,mapLootDiv:1e-9},[]); const m=rolls.reduce((s,r)=>s+(r.value||0),0)/rolls.length; console.log('mean roll',m.toFixed(3),one.advice[0].typical); assert(Math.abs(one.advice[0].typical-m)<.006);
for(const f of fs.readdirSync(R+'data/runs').filter(f=>f.endsWith('.json'))){const d=JSON.parse(fs.readFileSync(R+'data/runs/'+f)),st=d.state||d.layout?.state||d;const ms=(st.markers||[]).filter(m=>m.type==='remnant'&&(m.items||[]).length).map((m,i)=>({id:m.id,name:'R'+i,x:m.x,y:m.y,items:val(m.items),carrySlots:m.carrySlots,pinned:m.pinned??null,rerolled:(m.history||[]).length>0}));if(!ms.length){console.log(f,'no remnants',Object.keys(d));continue}
for(const style of ['fubgun','value']){const t=Date.now(),p=P.plan(ms,null,{style,rolls,rerollCost:cost,legCost:()=>1},[]);console.log(f,style,ms.length,'rem',p.total,'div waves',p.waves,'reroll',p.advice.filter(a=>a.verdict==='reroll').length,'lens',p.steps.map(s=>s.waves).join(','),Date.now()-t+'ms')}}
console.log('OK')
