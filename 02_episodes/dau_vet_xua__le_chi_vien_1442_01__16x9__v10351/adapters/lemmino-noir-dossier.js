// The dossier retains the paper grain, deckle, shot optics and side lighting.
const register = ["Cáo buộc triều đình","Bạo bệnh","Giả thuyết hậu cung","Dã sử"];
const drawers = LCV.beat >= 14 && LCV.beat <= 18;
const daylight = LCV.beat >= 19 && LCV.beat <= 20;
const frac=(x)=>x-Math.floor(x);
const material=sheet(1050,600);
{
  const g=material.getContext("2d");
  const rgb=g.createLinearGradient(0,0,1050,600);
  rgb.addColorStop(0,"#231b18");
  rgb.addColorStop(.54,"#4d392b");
  rgb.addColorStop(1,"#1d191c");
  g.fillStyle=rgb; g.fillRect(0,0,1050,600);
  for(let i=0;i<460;i++){
    const y=frac(i*.381966)*600;
    g.strokeStyle=i%3 ? "#b5865123":"#120b0742";
    g.lineWidth=i%9 ? .8:2.1;
    g.beginPath();g.moveTo(0,y);
    g.bezierCurveTo(310,y+Math.sin(i)*12,720,y+Math.cos(i)*8,1050,y+Math.sin(i)*7);g.stroke();
  }
}
function panel(x,y,w,h,r,fill) {
  ctx.beginPath();ctx.roundRect(x,y,w,h,r);ctx.fillStyle=fill;ctx.fill();
}
function leaf(x,y,w,h,phase) {
  ctx.save();ctx.translate(x,y);ctx.rotate(-.15);
  for(let i=0;i<6;i++){
    ctx.beginPath();ctx.ellipse(w*.1+i*w*.15,h*.5+Math.sin(i+phase)*h*.18,w*.15,h*.18,(i%2?.5:-.5),0,TAU);
    ctx.fillStyle=i%2?"#756f4d":"#58533b";ctx.fill();
  }
  ctx.strokeStyle="#867758";ctx.lineWidth=3;ctx.beginPath();ctx.moveTo(0,h*.48);ctx.lineTo(w,h*.48);ctx.stroke();ctx.restore();
}
function documentProp(x,y,w,h,variant,p) {
  ctx.save();ctx.translate(x,y);ctx.rotate((variant%5-2)*.065);
  const d=ctx.createLinearGradient(0,0,w,h);
  d.addColorStop(0,"#d9be94");d.addColorStop(.58,"#ae8d63");d.addColorStop(1,"#71604d");
  const edges=[];
  for(let j=0;j<96;j++){
    const side=Math.floor(j/24), u=(j%24)/24, ripple=noise2D(j*.37,variant,11)*5;
    edges.push(side===0?[w*u,ripple]:side===1?[w+ripple,h*u]:side===2?[w*(1-u),h+ripple]:[ripple,h*(1-u)]);
  }
  ctx.shadowColor="#030203";ctx.shadowBlur=26;ctx.shadowOffsetY=14;
  path(edges,null,0,d);ctx.shadowBlur=0;ctx.shadowOffsetY=0;
  ctx.save();ctx.globalAlpha=.19;ctx.fillStyle=grain;ctx.fillRect(4,4,w-8,h-8);ctx.restore();
  ctx.strokeStyle="#765334";ctx.lineWidth=2;ctx.strokeRect(15,19,w-30,h-38);
  if(![9,15,19,21,23].includes(LCV.beat)){
    for(let i=0;i<8;i++){
      const yy=h*.2+i*h*.08;
      ctx.fillStyle=i===2 && LCV.beat===16?"#925048aa":"#64443155";
      ctx.fillRect(w*.12,yy,w*(.49+frac(i*.38)*.26),i===2?7:3);
    }
  }
  if([15,19,20].includes(LCV.beat) || LCV.beat===5){
    ctx.save();ctx.globalAlpha=.86*smoothstep(.12,.33,p);
    const sx=w*.75,sy=h*.69;
    ctx.strokeStyle="#8c2920";ctx.lineWidth=5;ctx.strokeRect(sx-31,sy-31,62,62);
    for(let j=0;j<5;j++){ctx.fillStyle="#8c2920";ctx.fillRect(sx-20+j*8,sy-22,4,21+(j%3)*7);}
    ctx.restore();
  }
  ctx.restore();
}
function scroll(x,y,p,opening) {
  const amount=opening?smoothstep(.06,.64,p):.17;
  const w=100+465*amount;
  ctx.save();ctx.translate(x,y);ctx.rotate(-.095+amount*.035);
  documentProp(-w/2,-107,w,214,0,p);
  for(const side of [-1,1]){
    const sx=side*w/2;
    const roller=ctx.createLinearGradient(sx-13,-120,sx+13,-120);
    roller.addColorStop(0,"#2f1b17");roller.addColorStop(.44,"#b4885a");roller.addColorStop(1,"#40291c");
    panel(sx-13,-123,26,246,11,roller);
  }
  if(!opening){panel(-19,-110,38,220,4,"#764138");panel(-26,-13,52,31,9,"#8c4033");}
  ctx.restore();
}
function inkstone(x,y,pen=true) {
  ctx.save();ctx.translate(x,y);ctx.rotate(-.27);
  ctx.shadowColor="#0b0808";ctx.shadowBlur=21;ctx.shadowOffsetY=9;
  panel(0,0,156,98,29,"#50453f");
  panel(9,8,137,77,25,"#231f21");
  panel(44,19,76,49,21,"#131012");
  if(pen){
    panel(67,-4,279,13,5,"#806343");
    panel(48,-4,47,15,6,"#35231d");
    path([[42,0],[68,-4],[68,11],[39,8]],null,0,"#242020");
  }
  ctx.restore();
}
function cup(x,y) {
  const g=ctx.createRadialGradient(x-7,y-8,5,x,y,51);
  g.addColorStop(0,"#7c6144");g.addColorStop(.67,"#39252a");
  g.addColorStop(.78,"#d5b891");g.addColorStop(1,"#755442");
  ctx.beginPath();ctx.ellipse(x,y,54,42,.18,0,TAU);ctx.fillStyle=g;ctx.fill();
}
function drawerWall(st,p) {
  const {W,H}=st;
  const active=LCV.beat===14?Math.floor(Math.min(.999,p)*4):LCV.beat-15;
  const zoom=LCV.beat===14?1+.06*p:1.04+.16*p;
  ctx.save();ctx.translate(W*.5,H*.50);ctx.scale(zoom,zoom);
  panel(-668,-344,1336,665,16,"#191112");
  ctx.drawImage(material,-651,-329,1302,633);
  for(let i=0;i<4;i++){
    const x=-613+(i%2)*625,y=-293+Math.floor(i/2)*306;
    const selected=i===active;
    const lift=selected?smoothstep(.02,.29,(LCV.beat===14?p*4-i:p)):0;
    panel(x,y,598,272,10,"#100b0c");
    if(selected){
      const color=ctx.createLinearGradient(x,y,x+250,y+250);
      color.addColorStop(0,LCV.beat===18?"#856247":"#54454b");color.addColorStop(1,"#241a21");
      panel(x+18,y+16,558,232,8,color);
      if(LCV.beat===16){documentProp(x+117,y+30,325,188,2,p);leaf(x+365,y+115,170,79,p);}
      if(LCV.beat===15){documentProp(x+119,y+27,279,167,0,p);panel(x+414,y+46,99,146,3,"#a38c71");}
      if(LCV.beat===17)for(let j=0;j<13;j++){
        const dx=x+42+j*37;
        path([[dx,y+12],[dx+21,y+12],[dx+14,y+170],[dx-7,y+204]],null,0,j%2?"#b77a634a":"#af6f5360");
      }
      if(LCV.beat===18){
        ctx.save();ctx.filter="blur(4px)";
        for(let j=0;j<5;j++)path([[x+78+j*91,y+160],[x+123+j*90,y+64],[x+204+j*81,y+166]],null,0,j%2?"#d2a46e50":"#422a2c90");
        ctx.restore();
      }
    }
    const faceY=y+128*lift;
    ctx.drawImage(material,130+i*67,60+i*54,520,200,x+9,faceY+9,580,249-109*lift);
    ctx.strokeStyle=selected?"#be9269":"#776050";ctx.lineWidth=2;
    ctx.strokeRect(x+13,faceY+15,573,235-109*lift);
    const tagX=x+298,tagY=faceY+88*(1-lift)+58;
    panel(tagX-239,tagY-39,478,74,8,selected?"#342425":"#282125");
    label(LCV.beat===18&&selected?"Dã sử":register[i],tagX,tagY,LCV.beat===18&&selected?45:34,444,
      {family:'"DejaVu Sans"',align:"center",weight:600,color:selected?"#f0dab5":"#ceb7a1"});
  }
  ctx.restore();
}
stage.meta.title=LCV.title;
stage.meta.narration="";
stage.start((t,st)=>{
  const {W,H}=st;
  const p=Math.min(1,t/LCV.duration);
  ctx.fillStyle=daylight?"#382f2c":"#171416";ctx.fillRect(0,0,W,H);
  if(drawers) {
    drawerWall(st,p);
  } else {
    const angle=((LCV.beat*11)%5-2)*.021*(1-p);
    ctx.save();ctx.translate(W*.5,H*.49);ctx.scale(1.035+.11*p,1.035+.11*p);
    ctx.rotate(angle);
    ctx.translate(-W*.5,-H*.49);
    ctx.drawImage(material,0,0,W,H);
    const light=ctx.createRadialGradient(W*(.29+.24*p),H*.44,45,W*.49,H*.49,H*.78);
    light.addColorStop(0,daylight?"#ffeac45b":"#dda76542");
    light.addColorStop(.63,"#89725717");light.addColorStop(1,"#08090bc9");
    ctx.fillStyle=light;ctx.fillRect(0,0,W,H);
    if(LCV.beat===19){
      scroll(W*.53,H*.45,p,true);
    } else if(LCV.beat===2){
      for(let i=0;i<3;i++) documentProp(W*(.23+i*.184),H*(.29+.018*i),W*.138,H*.31,i,p);
      scroll(W*.21,H*.58,p,false);
    } else if(LCV.beat===23){
      panel(W*.31,H*.207,W*.38,H*.49,23,"#140f11");
      ctx.strokeStyle="#765540";ctx.lineWidth=7;ctx.strokeRect(W*.33,H*.23,W*.34,H*.44);
      panel(W*.411,H*.416,W*.178,H*.105,8,"#bba080");
    } else {
      documentProp(W*.32,H*.235,W*.28,H*.45,LCV.beat,p);
      if(LCV.beat===5) inkstone(W*.57,H*.49);
      if(LCV.beat===9) {
        documentProp(W*.65,H*.31,W*.16,H*.33,2,p);
        const a=smoothstep(.07,.35,p);
        ctx.fillStyle="rgba(133,55,39,"+a*.54+")";ctx.fillRect(W*.36,H*.402,W*.174,9);
      }
      if(LCV.beat===12) cup(W*.66,H*.42);
      if(LCV.beat===20) documentProp(W*.568,H*.318,W*.18,H*.25,3,p);
    }
    ctx.restore();
  }
  const colors=["#ead1aa","#dbc3a7","#e0aca2","#e1ddcf"];
  const labelStart=drawers && LCV.beat!==14?1:0;
  const count=LCV.labels.length-labelStart;
  if(!drawers || (LCV.beat!==14 && count>0)){
    const index=labelStart+Math.min(count-1,Math.floor(p*count));
    const text=LCV.labels[index];
    if(text) {
      // Keep the drawer caption above the cabinet and the two-line ASS area.
      const y=H*(drawers?.075:.765);
      panel(W*.18,y-40,W*.64,80,10,"#221919ed");
      label(text,W*.5,y,48,W*.59,
        {family:'"DejaVu Sans"',align:"center",weight:650,color:colors[index%colors.length]});
    }
  }
  vignette(daylight?.18:.46);distress(t,.12);
});
