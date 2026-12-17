const dossierWood=sheet(1280,820);
{
  const g=dossierWood.getContext("2d");
  const rng=createRng(1696);
  g.fillStyle="#372720";g.fillRect(0,0,1280,820);
  for(let i=0;i<760;i++){
    const y=rng()*820;
    g.strokeStyle=i%2?"#9a6f452f":"#110c0d4a";
    g.lineWidth=.5+rng()*2;
    g.beginPath();g.moveTo(0,y);g.bezierCurveTo(467,y+rng()*35,829,y-rng()*20,1280,y+4);g.stroke();
  }
}
function paperLeaf(x,y,w,h,seed,marked) {
  const rng=createRng(seed);
  const deckle=Array.from({length:100},(_,i)=>{
    const v=(i%25)/25, j=rng()*4-2;
    return i<25?[v*w,j]:i<50?[w+j,v*h]:i<75?[(1-v)*w,h+j]:[j,(1-v)*h];
  });
  ctx.save();ctx.translate(x,y);
  const color=ctx.createLinearGradient(0,0,w,h);
  color.addColorStop(0,"#ecd7aa");color.addColorStop(.55,"#bfa077");color.addColorStop(1,"#8d6950");
  ctx.shadowColor="#10080adb";ctx.shadowBlur=20;ctx.shadowOffsetY=11;
  path(deckle,null,0,color);
  ctx.shadowBlur=ctx.shadowOffsetY=0;
  ctx.strokeStyle="#704930af";ctx.lineWidth=2;ctx.strokeRect(14,18,w-28,h-36);
  for(let col=0;col<12;col++){
    const xx=w*(.13+.067*col), n=5+Math.floor(rng()*11);
    for(let i=0;i<n;i++){
      const yy=h*(.20+i*.044)+rng()*4;
      ctx.strokeStyle=marked&&col===2?"#8f3125c0":"#583c2b85";
      ctx.lineWidth=1.3+rng()*2.4;ctx.beginPath();
      ctx.moveTo(xx-6,yy-6);ctx.lineTo(xx+6,yy-2);ctx.moveTo(xx,yy-10);ctx.lineTo(xx-3,yy+8);ctx.stroke();
    }
  }
  if(marked){
    ctx.strokeStyle="#993924bb";ctx.lineWidth=5;ctx.strokeRect(w*.72,h*.66,52,52);
    ctx.strokeRect(w*.72+8,h*.66+8,36,36);
  }
  ctx.restore();
}
function renderingLamp(x,y){
  ctx.save();ctx.translate(x,y);
  ctx.fillStyle="#4e392d";ctx.beginPath();ctx.ellipse(0,13,43,21,0,0,TAU);ctx.fill();
  ctx.fillStyle="#b47b47";ctx.beginPath();ctx.ellipse(0,7,36,16,0,0,TAU);ctx.fill();
  ctx.fillStyle="#ffe8a5";ctx.beginPath();ctx.ellipse(0,-6,5,16,-.11,0,TAU);ctx.fill();
  ctx.restore();
}
frameShot((t,p,st)=>{
  const {W,H,isPortrait:P}=st;
  ctx.drawImage(dossierWood,0,0,W,H);
  const zoom=1+.105*p, lift=smoothstep(.12,.82,p);
  const mode=SHOT.left;
  const end=SHOT.beat===38 ? 1-lift*.75 : 1;
  st.useCamera({zoom,x:(SHOT.beat%3-1)*11,y:12*p},()=>{
    ctx.save();
    ctx.translate(W*.50,H*.455);
    ctx.scale(Math.min(W/1430,H/880),Math.min(W/1430,H/880));ctx.rotate(-.10+.12*p);
    ctx.globalAlpha=end;
    const book=mode==="sử biên niên", note=mode==="lời phê", sentence=mode==="án thư";
    if (book || note || SHOT.beat===37) {
      paperLeaf(-360,-252,352,493,1696+SHOT.beat,note);
      const width=225+143*lift;
      paperLeaf(-9,-252,width,493,1700+SHOT.beat,note);
      ctx.strokeStyle="#4c3424";ctx.lineWidth=5;
      for(let i=0;i<5;i++){
        ctx.beginPath();ctx.moveTo(-27,-190+i*96);ctx.quadraticCurveTo(-8,-207+i*96,10,-191+i*96);ctx.stroke();
      }
    } else {
      paperLeaf(-211,-258,422,514,1697+SHOT.beat,sentence);
      paperLeaf(240,-117-20*lift,170,228,1688+SHOT.beat,SHOT.beat===28);
      ctx.fillStyle="#302723";ctx.beginPath();ctx.ellipse(-333,129,69,55,-.16,0,TAU);ctx.fill();
      ctx.fillStyle="#493b35";ctx.beginPath();ctx.ellipse(-337,109,53,31,-.16,0,TAU);ctx.fill();
      ctx.strokeStyle="#674833";ctx.lineCap="round";ctx.lineWidth=13;
      ctx.beginPath();ctx.moveTo(-310,100);ctx.lineTo(-157-14*lift,13-43*lift);ctx.stroke();
    }
    renderingLamp(415,-193);
    ctx.restore();
  });
  const spill=ctx.createRadialGradient(W*(.63-.13*p),H*.36,10,W*.54,H*.43,H*.77);
  spill.addColorStop(0,"#ffe0a42b");spill.addColorStop(.56,"#bb7b2e12");spill.addColorStop(1,"#0d0a0bd1");
  ctx.fillStyle=spill;ctx.fillRect(0,0,W,H);
  vignette(.47);distress(t,.095);
  detailLabel(st,SHOT.right,W*.5,H*.765,W*.70,P?31:42);
});
