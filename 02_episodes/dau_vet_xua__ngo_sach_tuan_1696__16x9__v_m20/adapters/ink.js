frameShot((t,p,st)=>{
  const {W,H,isPortrait:P} = st;
  c.fillStyle=slate;c.fillRect(0,0,W,H);
  const vg=c.createRadialGradient(W*.5,H*.43,10,W*.5,H*.49,W*.6);
  vg.addColorStop(0,"#514136");vg.addColorStop(1,"#231b19");
  c.fillStyle=vg;c.fillRect(0,0,W,H);
  c.fillStyle=grain;c.fillRect(0,0,W,H);
  const zoom=Math.min(W/(P?1120:1570),H/1100)*(1+.065*p);
  place(W*.5,H*.45,zoom,.012*Math.sin(p*PI),()=>{
    if (SHOT.mode === "balance") {
      c.translate(-500,-430);
      scales(Math.min(p*2.6,2.6));
    } else {
      book(0,154,2.02, smoothstep(.24,.79,p));
      c.save();c.translate(280,-35);c.rotate(-.6);
      ink("M-10 -180Q0 -191 11 -180L8 97 1 146-8 97Z",5,"#ebd0a0","#754935");
      c.restore();
    }
  });
  const labelWidth=Math.min(W*.35,450), leftX=W*.28, rightX=W*.72, y=H*.74;
  detailLabel(st,SHOT.left,leftX,y,labelWidth,P?30:36);
  detailLabel(st,SHOT.right,rightX,y,labelWidth,P?30:36);
});
