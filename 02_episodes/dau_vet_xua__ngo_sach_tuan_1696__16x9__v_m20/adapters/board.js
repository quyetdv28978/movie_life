function caseCard(position, width=1000, height=910) {
  const g=surface(width,height);
  rect(g,0,0,width,height,"#dec69c");
  grain(g,1696+SHOT.beat*23+position,23);
  const margin=width*.095;
  const label=[SHOT.left,SHOT.right,SHOT.title,SHOT.left,SHOT.right][position%5];
  const y=height*.19;
  rule(g,margin,y+52,width-margin,y+52,"#7b4e37",5);
  type(g,label,width*.5,y,Math.min(width*.075,76),serif,"#40281f","center",700,width*.79);
  for(let i=0;i<9;i++){
    const yy=height*(.34+i*.046);
    const x1=margin+(i%3)*width*.034;
    rule(g,x1,yy,width-margin-((i*17)%7)*width*.061,yy,"#8562457d",i%3?6:8);
  }
  rule(g,margin,height*.84,width-margin,height*.84,"#9a5037",2);
  if(position%3!==1) imprint(g,"HỒ SƠ",width*.69,height*.73,width*.29,height*.11,-.115,.51);
  return g;
}
function boardShot(time,p,st) {
  const span=SHOT.beat%3;
  const t=(span===0?5.55:span===1?6.20:5.06)+p*(span===1?6.25:5.89);
  direct(t,st);
  for (const update of inkTracks) update(t);
  trace(Math.min(12.4,1.1+p*11.3));
  expose(t,st);
  const y=st.H*.763;
  const split=st.isPortrait?.235:.247;
  detailLabel(st,SHOT.left,st.W*split,y,st.W*.41,st.isPortrait?27:32);
  detailLabel(st,SHOT.right,st.W*(1-split),y,st.W*.41,st.isPortrait?27:32);
}
frameShot(boardShot);
