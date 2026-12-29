/* SFOL · Canvas projection of the evaluator's before/after states. */
window.foodLab = (() => {
const cells={shrimp:[0,1],broccoli:[2,3],tofu:[4,5],firm_tofu:[4,5],pork:[6,7],eggplant:[8,9],tomato:[10,11],bok_choy:[12,13],egg:[19,14],duojiao:[15,15],chicken:[16,17],chicken_breast:[16,17],peanut:[18,18],beef:[20,21],potato:[22,23],green_pepper:[24,25],carrot:[26,27],button_mushroom:[28,29],mushroom:[28,29]};
const label={Slice:'切片',Dice:'切丁',Beat:'打蛋',Marinate:'腌制',Coat:'上浆',Dust:'拍粉',Blanch:'焯水',Base:'底味',Aromatics:'炝锅',StirFry_high:'爆炒',StirFry_slide:'滑炒',StirFry_dry:'煸炒',DoubleFry:'复炸',PanFry:'煎制',Sauce:'调汁',Thicken:'勾芡',Finish:'收尾',OilFinish:'淋油',DustFinish:'撒料',Plate:'装盘'};
const photos=[],ready=Promise.all(['a','b'].map((file,i)=>new Promise((resolve,reject)=>{
 const im=new Image(); im.onload=()=>{photos[i]=im;resolve()};im.onerror=reject;im.src=window.atlasData?.[i]||'/scripts/'+file+'.webp'
})));
const circle=(c,x,y,r,fill)=>{c.fillStyle=fill;c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fill()};
function piece(c,id,x,y,w,h,angle,filter,s){
 c.save(); c.translate(x,y);c.rotate(angle);
 c.shadowColor='#210d0366';c.shadowBlur=w*.046;c.shadowOffsetY=w*.042;
 if(id!=null){
 const im=photos[Math.floor(id/16)],u=im.width/4,v=im.height/4;
 c.filter=filter;c.drawImage(im,id%4*u,Math.floor(id%16/4)*v,u,v,-w/2,-h/2,w,h)
 }else{
 const [l,a,b]=s.color;let g=c.createLinearGradient(0,-h*.35,0,h*.35);
 g.addColorStop(0,'lab('+Math.min(l+12,95)+'% '+a+' '+b+')');g.addColorStop(1,'lab('+Math.max(5,l-15)+'% '+a+' '+b+')');
 c.beginPath();c.roundRect(-w*.36,-h*.31,w*.72,h*.62,Math.min(w,h)*.15);c.fillStyle=g;c.fill()
 }
 c.restore()
}
// Cut faces stay in local coordinates. Moisture and heat deform their boundaries.
const flesh={
 potato:['#fff1ba','#a87436'],sweet_potato:['#ffbb51','#953c3c'],
 carrot:['#ff8b21','#dd5315'],radish:['#fffdea','#dfdeca'],
 pumpkin:['#ffae32','#48653c'],yam:['#fffbe6','#ceac81'],
 eggplant:['#fff2bf','#401e46'],zucchini:['#e8efae','#41712d'],
 cucumber:['#e5f6b6','#42762c'],tofu:['#fff6dc','#ebd9b4'],firm_tofu:['#ffefcc','#e2c499']
};
// The first two channels are uncooked and cooked RGB reference colours.
// The cut itself keeps the same seed while the food changes state.
const muscle={
 pork:[[231,140,130],[213,174,144]],
 beef:[[170,63,59],[159,110,84]],
 chicken:[[243,178,156],[242,218,176]]
};
const familyOf={pork:'pork',pork_neck:'pork',pork_belly:'pork',
 beef:'beef',beef_slice:'beef',chicken:'chicken',chicken_breast:'chicken',chicken_thigh:'chicken'};
function meatPalette(family,done){
 const [raw,cooked]=muscle[family];
 const t=Math.max(0,Math.min(1,done));
 const rgb=raw.map((v,i)=>Math.round(v+(cooked[i]-v)*t*(2-t)));
 return ['rgb('+rgb.join(',')+')','rgb('+rgb.map(v=>Math.round(v*.78)).join(',')+')']
}
function cutFace(c,p){
 const {x,y,w,angle,s,key,shape,loss,noise,initial}=p;
 const strip=shape==='strip',dice=shape==='dice',bean=key.includes('tofu');
 const browning=Math.min(1,Math.max(0,s.flavor.maillard-initial.flavor.maillard)*1.5+s.flavor.burnt);
 const oil=Math.min(1,s.surface_oil+s.gloss*.6);
 const family=familyOf[key];
 const [base,skin]=family?meatPalette(family,s.done):flesh[key];
 const W=w*(strip?1.35:dice?.62:.87),H=strip?W*.14:dice?W*.82:W*(bean?.62:.73);
 const depth=dice?W*.26:Math.min(H*.52,Math.max(4,s.thickness_mm*1.6));
 const bend=(noise%2?1:-1)*W*(strip?.26:.09)*(loss+s.done*.22);
 const path=new Path2D();
 if(family){
  // Rounded profiles with stable, multi-scale irregularities along the grain.
  const power=dice?.39:strip?.44:.83;
  const curve=v=>Math.sign(v)*Math.abs(v)**power;
  for(let i=0;i<80;i++){
   const a=i*Math.PI/40,u=curve(Math.cos(a)),v=curve(Math.sin(a));
   const ripple=.032*Math.sin(5*a+noise)+.022*Math.cos(9*a-noise)+.011*Math.sin(17*a+noise);
   const taper=dice?0:.075*u*Math.sin(noise);
   path.lineTo(W*u*(.5+ripple),H*v*(.5+ripple+taper)+bend*(1-u*u)*.6)
  }
 }else if(strip||dice||bean){
  path.moveTo(-W/2,-H/2);
  path.quadraticCurveTo(0,-H/2+bend,W/2,-H/2);
  path.lineTo(W/2,H/2);
  path.quadraticCurveTo(0,H/2+bend*1.24,-W/2,H/2);
 }else{
  for(let i=0;i<80;i++){
   const a=i*Math.PI/40,r=.5+.023*Math.sin(3*a+noise)+.016*Math.cos(5*a+noise);
   path.lineTo(W*r*Math.cos(a),H*r*Math.sin(a)+bend*Math.cos(a)**2)
  }
 }
 path.closePath();
 c.save();c.translate(x,y);c.rotate(angle);
 c.lineJoin='round';
 c.save();c.translate(depth*Math.sin(angle),depth*Math.cos(angle));c.shadowColor='#220e0099';c.shadowBlur=12;c.shadowOffsetY=6;
 c.fillStyle=skin;c.fill(path);c.restore();
 for(let d=Math.ceil(depth);d>0;d-=1){
  c.save();c.translate(d*Math.sin(angle),d*Math.cos(angle));c.fillStyle=dice||strip?base:skin;c.fill(path);
  c.fillStyle='rgba(69,29,4,'+(.15+.28*d/depth+browning*.16)+')';c.fill(path);c.restore()
 }
 c.fillStyle=base;c.fill(path);c.clip(path);
 const g=c.createLinearGradient(-W/3,-H/2,W/4,H/2);
 g.addColorStop(0,'#ffffff60');g.addColorStop(.58,'#ffd1740a');g.addColorStop(1,'#984d173a');
 c.fillStyle=g;c.fill(path);
 c.fillStyle='rgba(186,79,6,'+Math.min(.8,browning*.54+loss*.42)+')';c.fill(path);
 c.lineWidth=Math.max(2,depth*.34);c.strokeStyle='rgba(132,49,6,'+(.1+.58*browning)+')';c.stroke(path);
 window.SFOLMaterial.paint(c,{...p,browning,oil},W,H);
 c.restore()
}

// New snapshots already contain the resolved cut. Historical traces only
// record the operator, so derive their shape once per displayed ingredient.
function cutShape(state,history,key){
 if(state.entity?.shape)return state.entity.shape;
 const cut=history.filter(t=>!t.skipped&&['Slice','Dice'].includes(t.symbol)&&
   (!t.ingredients.length||t.ingredients.includes(key))).at(-1);
 return !cut?'whole':cut.symbol==='Dice'?'dice':cut.params.shape||'slice'
}
function draw(canvas,traces,n,only,assays={}){
 const c=canvas.getContext('2d'),N=traces.length, final=n>N,history=traces.slice(0,n).filter(t=>!t.skipped);
 const states=n?traces[Math.min(n,N)-1].after:traces[0].before;
 const now=history.at(-1);
 const keys=only?[only]:!final&&now?.phase==='C'&&now.ingredients.length?now.ingredients:Object.keys(states),primary=keys.filter(k=>!['peanut','duojiao'].includes(k));
 const hot=history.some(t=>t.phase==='C'),pan=hot&&!final&&!only;
 const sauce=history.find(t=>t.symbol==='Sauce'),thick=history.some(t=>t.symbol==='Thicken');
 let seed=341,rand=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
 c.save();c.scale(canvas.width/1000,canvas.height/800);
 let bg=c.createLinearGradient(0,0,850,800);bg.addColorStop(0,'#44483e');bg.addColorStop(1,'#151c19');c.fillStyle=bg;c.fillRect(0,0,1000,800);
 for(let i=0;i<(only?80:2700);i++)circle(c,1000*rand(),800*rand(),rand()*1.5,'#fff1');
 c.save();c.shadowBlur=42;c.shadowOffsetY=25;c.shadowColor='#0009';circle(c,500,395,364,pan?'#63625e':'#dadad1');c.restore();
 let g=c.createRadialGradient(500,395,210,500,395,361);
 [pan?['#242527','#323235','#19191a','#606065']:['#fffdf3','#dfdecf','#faf9f2','#e1dfd1']][0].forEach((a,i)=>g.addColorStop([0,.42,.8,1][i],a));
 circle(c,500,395,360,g);
 if(!pan)for(let r of [340,345]){c.beginPath();c.arc(500,395,r,0,Math.PI*2);c.strokeStyle='#295a58';c.lineWidth=r===340?2:5;c.stroke()}
 if(sauce){
 const juice=c.createRadialGradient(500,395,124,500,395,262);
 juice.addColorStop(0,thick?'#7b320a9a':'#a55b1c75');juice.addColorStop(.8,'#ba6c223e');juice.addColorStop(1,'#a55b1c00');
 circle(c,500,395,265,juice);
 }
 const pieces=[];
 keys.forEach((k,i)=>{
 const s=states[k],own=history.filter(t=>!t.ingredients.length||t.ingredients.includes(k)),op=x=>own.find(t=>t.symbol===x);
 const heated=own.some(t=>t.phase==='C'),cooked=heated||!!op('Blanch'), pair=cells[k];
 const initial=traces[0].before[k];
 // Texture identity belongs to the ingredient, independent of pan membership.
 const grainSeed=Array.from(k).reduce((hash,letter)=>
   Math.imul(hash ^ letter.codePointAt(0),16777619)>>>0,2166136261) % 1000003;
 const loss=Math.max(0,Math.min(1,1-s.water/Math.max(.01,initial.water)));
 const shape=cutShape(s,own,k),cut=shape!=='whole';
 const geometry=!!(cut&&(flesh[k]||familyOf[k]));
 const small=['peanut','duojiao'].includes(k);
 const id=pair?.[cooked?1:0];
 const phase=hot&&!only,ct=small?(phase?13:1):phase?Math.ceil((geometry&&shape!=='slice'?42:29)/Math.max(1,primary.length)):cut?5:1;
 const a=i*2*Math.PI/keys.length+Math.PI,offset=keys.length===1?0:keys.length===2?143:168;
 const heat=own.filter(t=>t.phase==='C').at(-1)?.symbol;
 const brown=({DoubleFry:.25,StirFry_dry:.2,PanFry:.13,StirFry_high:.06})[heat]||0;
 const light=Math.max(.47,1.04-brown*.33-s.done*.04-.27*s.flavor.maillard-.48*s.flavor.burnt-(sauce?.params.concentration||0)*.06+.05*s.gloss);
 const filter='brightness('+light+') saturate('+(1+s.surface_oil*.55+s.gloss*.19)+') sepia('+Math.min(.85,s.flavor.maillard*.45+brown+(sauce?.params.kind==='soy_paste'?.22:0))+')';
 for(let j=0;j<ct;j++){
 let ang=j*2.39996+i*1.52,rad=phase?Math.sqrt((j+.4)/ct)*226:Math.sqrt(j/ct)*85;
 let x=500+(phase?0:offset*Math.cos(a))+rad*Math.cos(ang), y=395+(phase?0:offset*Math.sin(a))+rad*Math.sin(ang);
 let w=phase?(small?70:179)*(rand()*.28+.85):ct>1?185:keys.length===1?525:273;
 if(phase&&k==='egg')w*=1.13;
 if(k==='peanut'&&phase)w*=1.44;
 if(cut)w*=Math.max(.7,Math.min(1.16,.85+s.thickness_mm/55));
 w*=1-.28*loss-.045*Math.max(0,s.done-initial.done);
 const h=w*(cut?(shape==='strip'?.24:shape==='slice'?(cooked?.74:.51):.91):1);
 pieces.push({x,y,w,h,id,s,filter,geometry,key:k,assay:s.entity??assays[k],loss,shape,initial,noise:(j+1)*137+grainSeed,angle:ct===1?0:rand()*6.28,z:small&&phase?2:rand(),coated:op('Dust')||op('Coat'),beaten:k==='egg'&&op('Beat')&&!heated})
 }
 });
 for(const p of pieces.sort((a,b)=>a.z-b.z)){
 const {x,y,w,h,s}=p;
 if(p.geometry)cutFace(c,p);
 else if(p.beaten){circle(c,x,y,w*.32,'#f3a515');circle(c,x-12,y-11,w*.28,'#ffbe29')}
 else piece(c,p.id,x,y,w,h,p.angle,p.filter,s);
 if(p.coated&&!hot)for(let j=0;j<80;j++)circle(c,x+(rand()-.5)*w*.36,y+(rand()-.5)*h*.37,rand()*3,'#fff9');
 if(!p.geometry&&hot&&s.gloss>.18&&w>100){c.fillStyle='rgba(255,255,255,'+Math.min(.64,s.gloss*.7)+')';c.beginPath();c.ellipse(x-w*.1,y-h*.09,w*.055,h*.013,p.angle,0,6.29);c.fill()}
 }
 if(!only&&hot)for(const t of history){
 const tags=t.params.kinds||[t.params.kind||t.params.oil_type];
 for(const item of Array.isArray(tags)?tags:[tags]){
 let id=({scallion:30,garlic:31,ginger:31,dried_chili:15,duojiao:15,douban:15,sesame:99})[item];if(id==null||t.symbol==='OilFinish')continue;
 for(let j=0;j<(id===99?54:10);j++){let a=rand()*6.283,r=rand()**.5*230,x=500+r*Math.cos(a),y=395+r*Math.sin(a);
 if(id===99){c.beginPath();c.ellipse(x,y,5,2.4,a,0,6.29);c.fillStyle='#ffeab9';c.fill()}else piece(c,id,x,y,35,35,a,'none')}
 }}
 c.restore();
}
async function mount(el,{name,traces,specs,assays={}}){
 const token=el.dataset.token=String(Math.random());
 if(!traces.length){el.replaceChildren();return}
 try{await ready}catch{el.textContent='素材加载失败，请检查图集。';return}
 if(el.dataset.token!==token)return;
 el.innerHTML='<div class="pd-grid"><canvas width="1200" height="960" class="pd-dish"></canvas><div class="pd-side"><small>SFOL　/　食材状态投影</small><h2></h2><strong></strong><p></p><div class="pd-food"></div><button data-save>保存当前图片 ↓</button><em>模拟效果图 · 非实拍</em></div></div><div class="pd-steps"></div>';
 const q=s=>el.querySelector(s),N=traces.length,steps=q('.pd-steps'),hero=q('.pd-dish'),cn=k=>specs[k]?.name_zh||k;
 q('h2').textContent=name;
 let current=N+1;
 function show(n){
 current=n;draw(hero,traces,n,null,assays);
 const t=traces[n-1],s=n?traces[Math.min(n,N)-1].after:traces[0].before;
 q('strong').textContent=n===0?'原始食材':n>N?'成品装盘':String(n).padStart(2,'0')+'　'+(t.skipped?'已跳过':(t.symbol==='Slice'&&t.params.shape==='strip'?'切条':label[t.symbol])||t.symbol);
 q('p').textContent=t? (t.ingredients.map(cn).join('、')+' '+t.summary):n?'根据全部有效步骤合成。':'点击下方工序，观察食材变化。';
 q('.pd-food').replaceChildren();
 for(const [k,v] of Object.entries(s)){
 const row=document.createElement('div'), pic=document.createElement('canvas'),info=document.createElement('span');
 pic.width=200;pic.height=160;draw(pic,traces,n,k,assays);
 const cut=cutShape(v,traces.slice(0,n),k)!=='whole';
 const batch=v.entity;
 const portion=batch?'\n投料 '+batch.mass_g+' 克'+(cut?'　估算 '+batch.piece_count+' 件':''):'';
 info.textContent=cn(k)+(cells[k]?'':(flesh[k]||familyOf[k])&&cut?' · 几何示意':' · 色块示意')+portion+'\n熟度 '+Math.round(v.done*100)+'%　水分 '+Math.round(v.water*100)+'%　褐变 '+Math.round(v.flavor.maillard*100)+'%';
 row.append(pic,info);q('.pd-food').append(row)
 }
 [...steps.children].forEach((b,i)=>b.setAttribute('aria-pressed',String(n===i)))
 }
 for(let i=0;i<N+2;i++){
 const b=document.createElement('button'),t=traces[i-1];
 b.textContent=i===0?'原料':i>N?'装盘':i+' '+((t.symbol==='Slice'&&t.params.shape==='strip'?'切条':label[t.symbol])||t.symbol);
 b.onclick=()=>show(i);steps.append(b)
 }
 q('[data-save]').onclick=()=>{const a=document.createElement('a');a.download=name+'-'+current+'.png';a.href=hero.toDataURL();a.click()};
 show(N+1)
}
return {mount,ready,draw}
})();
