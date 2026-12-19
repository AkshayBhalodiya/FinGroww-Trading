const A=require('../js/options-analytics.js');
const assert=require('assert');
// RSI reference (Wilder, 14): 70.46 for classic data
const cl=[44.34,44.09,44.15,43.61,44.33,44.83,45.10,45.42,45.84,46.08,45.89,46.03,45.61,46.28,46.28];
assert(Math.abs(A.rsi(cl,14)-70.46)<0.1,'rsi '+A.rsi(cl,14));
// synthetic session builder (IST 09:15 start)
const T0=Date.UTC(2026,11,18,3,45); // 09:15 IST
function bar(i,o,h,l,c,v){return{t:T0+i*900000,o,h,l,c,v:v||1000}}
// 60 flat bars at 100, then leg up 100->110, then pullback into zone 104.8-105 with bullish close
let c=[];for(let i=0;i<40;i++)c.push(bar(i,100,100.3,99.7,100,1000));
for(let i=0;i<10;i++){const b=100+i;c.push(bar(40+i,b,b+1.2,b-0.1,b+1,1500))}
// peak ~110 at index 49; pullback
c.push(bar(50,110,110.5,108,108.5)); c.push(bar(51,108.5,109,106,106.2)); c.push(bar(52,106.2,106.5,104.5,104.8));
let r=A.replay(c,'long'); console.log('state before entry',r&&r.state,r&&r.leg.zoneLo.toFixed(2),r&&r.leg.zoneHi.toFixed(2));
c.push(bar(53,104.8,105.9,104.6,105.7)); // bullish bar touching zone -> entry
r=A.replay(c,'long'); console.log('entry state',r.state,r.entryAt); assert(r.state==='BUY');
c.push(bar(54,105.7,106.5,105.5,106.2)); r=A.replay(c,'long'); assert(r.state==='IN_PROCESS','inproc '+r.state);
c.push(bar(55,106.2,110.8,106,110.5)); r=A.replay(c,'long'); assert(r.state==='COMPLETED','completed '+r.state);
// cancelled: new path
let d=c.slice(0,54); d.push(bar(54,105.7,105.8,98,99)); r=A.replay(d,'long'); assert(r&&r.state==='CANCELLED','cancel '+(r&&r.state)); assert(A.replay(c.slice(0,53),'long').state==='WAIT');
// analyze + backtest on noisy random walk: must be sane
let seed=7;function rnd(){seed=(seed*16807)%2147483647;return seed/2147483647}
let w=[],p=100;for(let i=0;i<600;i++){const o=p;p=p*(1+(rnd()-0.5)*0.004);const h=Math.max(o,p)*(1+rnd()*0.0015),l=Math.min(o,p)*(1-rnd()*0.0015);w.push(bar(i,o,h,l,p,800+rnd()*600))}
const an=A.analyze(w,'long'); console.log('analyze ok',an.ok,an.ok&&JSON.stringify({score:an.score,bt:an.backtest}));
const bt=A.backtest(w,'short'); console.log('short bt',JSON.stringify(bt)); assert(bt.n===bt.wins+bt.losses);
if(bt.rate!==null) assert(bt.rate>=0&&bt.rate<=100);
// small sample -> rate null
const tiny=A.backtest(c,'long'); assert(tiny.rate===null,'tiny sample must not report a rate'); 
assert(A.analyze(c.slice(0,10),'long').ok===false);
console.log('ALL OK');
// option pricing: put-call parity, IV round-trip, chain stats, level ordering
{const S=100,K=100,T=0.1,r=0.065;const cp=A.bs(S,K,T,0.2,true),pp=A.bs(S,K,T,0.2,false);
assert(Math.abs((cp-pp)-(S-K*Math.exp(-r*T)))<0.05,'parity');
const iv=A.impliedVol(cp,S,K,T,true);assert(Math.abs(iv-0.2)<0.002,'iv '+iv);
const st=A.chainStats([{strikePrice:90,CE:{oi:10},PE:{oi:50}},{strikePrice:110,CE:{oi:40},PE:{oi:10}}],100);
assert(Math.abs(st.pcr-1.2)<1e-9&&st.callWall.strike===110&&st.putWall.strike===90,'chainStats');
const an=A.analyze(c.slice(0,53),'long');
assert(an.ok,'analyze');
const lv=A.premiumLevels(an,'long',{spot:105,strike:105,ltp:3,iv:0.2,T:0.02});
console.log('levels',JSON.stringify(lv));
assert(lv&&lv.stop<lv.trigger&&lv.trigger<lv.t1&&lv.t1<lv.t2&&lv.t2<lv.t3,'ordering');}
console.log('PRICING OK');
