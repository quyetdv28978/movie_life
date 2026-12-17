const vietnamPoints = {
  "Tuyên Quang":[432,177], "Tam Sơn":[639,263], "Thăng Long":[582,332],
  "Thanh Hóa":[483,606], "Thạch Khê":[528,638],
};
const chart = plate(1200, 900, 1.25, () => {
  g.fillStyle=wash(0,0,1060,880,"#457479","#80a5a0","#a9b9a1");
  g.fillRect(0,0,1200,900);
  const edge="M-100 -110H985Q938 87 862 101L836 150 776 171 790 203 729 230 727 272 695 289 716 333 666 343 640 381 598 386 556 470 549 505 584 575 584 638 621 691 619 740 666 780 667 842 762 906 770 1020H-110Z";
  coast(edge,wash(100,47,670,780,"#e8d5a6","#d4b581","#b99b6c"));
  path("M880 182l22-22 43-3 12 20-35 14z M768 293l29-9 13 17-32 8z","#d4b581","#604e38",2);
  river("M180 150 Q350 167 403 250 T606 340 Q624 357 644 381",9);
  river("M426 151 Q444 229 397 249",5);
  river("M178 567 Q321 608 359 587 Q425 554 465 603 Q505 622 565 645",8);
  const rng=createRng(1696);
  relief(rng,35,144,20,15,12,1.1);
  relief(rng,8,386,21,15,11,.86);
  relief(rng,13,690,19,23,7,.74);
  stipple(1696, .16);
});
const locations = [SHOT.left, SHOT.right];
const endpoints = locations.map(name=>vietnamPoints[name]);
const [va,vb] = endpoints;
const vnRoute=course([ [...va,0], [va[0]-37,va[1]+(vb[1]-va[1])*.36,29],
  [vb[0]+19,vb[1]-(vb[1]-va[1])*.28,39], [...vb,0] ]);
frameShot((t,p,st)=>{
  const {W,H,isPortrait:P}=st;
  g.fillStyle="#253638";g.fillRect(0,0,W,H);
  const scale = Math.min(W/(P?850:1190), H/(P?1010:900))*(1.02+.085*p);
  const cx=(va[0]+vb[0])*.5+45, cy=(va[1]+vb[1])*.5;
  const shiftX=P?W*.5:W*.49, shiftY=H*.47;
  const dx=shiftX-cx*scale, dy=shiftY-cy*scale;
  g.save();g.translate(dx,dy);g.scale(scale,scale);
  g.drawImage(chart,0,0,1200,900);
  crossing(vnRoute,smoothstep(.11,.83,p));
  endpoints.forEach(([x,y],i)=>pin(x,y,1.14,(p*(i+2))%1));
  g.restore();
  endpoints.forEach(([x,y],i)=>{
    const labelX=shiftX+(i ? 1 : -1)*Math.min(W*.20,300);
    const rawY=dy+y*scale + (i ? 65 : -38);
    const labelY=Math.max(H*.25,Math.min(H*.72,rawY));
    g.strokeStyle="#f7dfab";g.lineWidth=2;g.beginPath();g.moveTo(dx+x*scale,dy+y*scale);g.lineTo(labelX,labelY);g.stroke();
    g.fillStyle="#2a2721ef";g.beginPath();g.roundRect(labelX-134,labelY-28,268,56,6);g.fill();
    detailLabel(st,locations[i],labelX,labelY,245,P?25:29);
  });
  detailLabel(st,"Bản đồ minh họa vị trí",W*.5,H*.795,W*.65,24);
});
