const timber=PhysicalMaterials.stone("#684330");
const ridgeMat=matte("#443328",.88);
const bamboo=matte("#b4915b",.88);
const tiles=matte("#82503b",.83);
const ceramic=matte("#463b35",.36);
const redInk=matte("#8d291e",.78);
const paperHue=paper("#dbc08b");
const court=SHOT.left==="phủ chúa";
const overviewRoom=["toàn cảnh","tan trường","cửa phủ"].includes(SHOT.right);
const groundBatches=room.children.filter(obj=>tile.includes(obj.material));
for (const obj of room.children) obj.visible=groundBatches.includes(obj);
for (const obj of scene.children) {
  if (obj!==room && !obj.isLight) obj.visible=false;
}
batches.clear();
const periodRoom=group(room);
bevel(periodRoom, ridgeMat,0,-.18,0,11.42,.24,5.90);
bevel(periodRoom, timber,0,-.33,0,11.04,.10,5.54);
sun.color.set("#ffe4bc");rim.color.set("#c68d5b");hemi.color.set("#fff1d9");
rim.intensity=1.2;hemi.intensity=.94;
camera.near=.12;camera.far=180;camera.updateProjectionMatrix();
const candle=new THREE.PointLight(0xffb576,13,5,2);
periodRoom.add(candle);
function hall(x,z,scale,isHall) {
  const g=group(periodRoom,x,0,z);g.scale.setScalar(scale);
  const legs=[-1,1], span=isHall?1.52:1.2;
  for(const a of legs) for(const b of legs){
    cyl(g,ceramic,a*span,.085,b*.89,.16,.17);
    cyl(g,timber,a*span,1.10,b*.89,.093,2.08);
  }
  for(const a of legs){
    bevel(g,timber,0,1.95,a*.89,span*2+.28,.17,.11);
    bevel(g,timber,a*span,1.99,0,.13,.16,2.15);
    for(let k=0;k<5;k++){
      const level=1.97+k*.055;
      bevel(g,timber,a*(span-.12),level,0,.20,.045,1.77-k*.24);
    }
  }
  const back=group(g,0,1.0,-.875);
  for(let i=0;i<49;i++){
    const u=span*(-.97+.04*i);
    cyl(back,i%3?bamboo:timber,u,.013,0,.022,1.71);
  }
  for(let i=0;i<14;i++) bevel(back,i%3?bamboo:timber,0,-.75+i*.118,.019,span*1.94,.022,.036);
  for(const side of legs) {
    const points=[[-1.20,2.06],[-.83,2.14],[-.5,2.32],[0,2.67]]
      .map(([q,y])=>[side*q,y]);
    for(let col=0;col<25;col++){
      const tx=span*(col-12)/11.5;
      for(let row=0;row<3;row++){
        const [a,y]=points[row], [b,v]=points[row+1];
        const beamA=[tx,y,a],beamB=[tx,v,b];
        conduit(g,isHall?tiles:bamboo,isHall?.042:.028,[beamA,beamB]);
        if(isHall && col%2===0) conduit(g,ridgeMat,.025,[[tx-.065,y-.02,a],[tx-.065,v-.02,b]]);
      }
    }
    conduit(g,ridgeMat,.061,[[side*(span+.21),2.83,0],[side*span,2.67,0],[0,2.67,0]]);
    bevel(g,ridgeMat,0,2.14,side*1.11,span*2+.44,.075,.095);
  }
  if(isHall){
    for(const side of legs) {
      const border=group(g,side*span*.52,1.08,.83);
      for(let row=0;row<7;row++) bevel(border,timber,0,-.57+.18*row,.01,.94,.055,.086);
      for(let col=0;col<7;col++) bevel(border,timber,-.48+.16*col,0,.025,.042,1.39,.065);
    }
  }
  return g;
}
function deskTopo(x,z,scale) {
  const desk=group(periodRoom,x,0,z);desk.scale.setScalar(scale);
  bevel(desk,timber,0,.87,0,2.14,.14,1.35);
  for(const a of [-1,1]) for(const b of [-1,1]){
    bevel(desk,timber,a*.91,.42,b*.53,.129,.82,.129);
    bevel(desk,ridgeMat,a*.91,.14,b*.53,.165,.15,.157);
  }
  for(const a of [-1,1]) {
    bevel(desk,timber,0,.71,a*.55,2.05,.14,.085);
    bevel(desk,timber,a*.98,.71,0,.085,.14,1.14);
  }
  return desk;
}
function pageObject(parent,x,z,body=1) {
  const obj=group(parent,x,.945,z);
  for(let i=0;i<6;i++) bevel(obj,paperHue,0,.012*i,0,.56*body,.010,.46,(i%2)*.018);
  for(let i=0;i<7;i++) for(let j=0;j<4;j++){
    const wiggle=.004*((i*3+j*7)%5);
    bevel(obj,ink,-.187+i*.061,.067,-.126+j*.068,.009,.002,.038+wiggle);
  }
  for(let i=0;i<4;i++) cyl(obj,brass,-.245*body,.073,-.15+i*.10,.018,.008);
  return obj;
}
const station=deskTopo(0,.27,court?1.17:1.04);
const leafNow=pageObject(station,-.20,.09);
const leafOld=pageObject(station,.55,-.13,.83);
leafOld.rotation.y=-.12;
const folio=pageObject(station,-.63,-.27,.81);
folio.rotation.y=.18;
const tag=group(station,-.13,1.026,.14);
bevel(tag,paperHue,0,0,0,.18,.014,.355);
for(let i=0;i<5;i++) bevel(tag,ink,0,.009,-.118+i*.048,.086,.002,.009);
const mark=group(leafNow,.07,.073,.047);
conduit(mark,redInk,.014,[[-.09,0,.021],[-.035,0,.099],[.12,0,-.10]]);
const pen=group(station,.34,1.047,.23);
cyl(pen,timber,0,0,0,.018,.41,"x");
conduit(pen,ink,.024,[[-.222,0,0],[-.25,0,0],[-.282,-.009,0]]);
const stonePlate=group(station,-.65,.958,.16);
bevel(stonePlate,ceramic,0,0,0,.30,.055,.21);
cyl(stonePlate,ink,0,.025,0,.071,.014);
const oil=group(station,.71,.985,-.38);
cyl(oil,brass,0,0,0,.095,.05);
cyl(oil,brass,0,.034,0,.073,.049);
const flame=mesh(oil,new THREE.SphereGeometry(.04,14,9),filament,0,.096,0,false);
flame.scale.set(.43,1.26,.45);
candle.position.set(.72,1.58,-.15);
if(court){
  hall(0,-1.45,1.19,true);
  hall(-3.42,-.54,.70,true);hall(3.42,-.54,.70,true);
} else {
  for(const side of [-1,1]) {
    hall(side*3.43,-1.34,.89,false);
    hall(side*3.70,1.44,.72,false);
  }
}
assemble();
function historyCamera(st,p){
  const portrait=st.isPortrait;
  const wideStart=wide(st,portrait?.67:.52,.65,portrait?34:32,false);
  const wideEnd=wide(st,portrait?.53:.30,.51,portrait?34:32,true);
  for(const s of [wideStart,wideEnd]) {s.dx=0;s.dy=st.H*.03;s.d*=.91;}
  const high=SHOT.right==="rọc phách" || SHOT.right==="giấy đóng quyển";
  const cut=SHOT.beat%3;
  const close={a:cut===0?.18:cut===1?-.20:.40,e:high?1.02:.73,
    fov:portrait?34:30,d:portrait?3.8:3.15,
    center:V(.03,.99,.30),dx:0,dy:st.H*.018};
  const reveal=overviewRoom?.31:court?.66:.97;
  const wideShot=blendShot(wideStart,wideEnd,p);
  const shot=blendShot(wideShot,close,reveal*(.29+.71*ease(0,.88,p)));
  const {a,e,fov,d,center,dx,dy}=shot;
  camera.fov=fov;
  camera.position.set(Math.sin(a)*Math.cos(e),Math.sin(e),Math.cos(a)*Math.cos(e)).multiplyScalar(d).add(center);
  camera.lookAt(center);
  camera.setViewOffset(st.W,st.H,dx,dy,st.W,st.H);
  camera.updateProjectionMatrix();
}
room.traverse(obj=>{
  if(!obj.material) return;
  for(const mat of Array.isArray(obj.material)?obj.material:[obj.material]){
    if(mat===ink || mat===paperHue || mat===redInk || mat===brass){
      mat.polygonOffset=true;mat.polygonOffsetFactor=-1;mat.polygonOffsetUnits=-2;
    }
  }
});
frameShot((t,p,st)=>{
  const action=ease(.27,.72,p);
  tag.visible=["rọc phách","giấy đóng quyển"].includes(SHOT.right);
  tag.position.x=-.13-.60*action;
  const changed=SHOT.right==="phê đỗ";
  leafNow.position.x=changed ? -.26+.40*action : -.22;
  leafNow.rotation.y=changed ? -.19+.25*action : -.12;
  mark.visible=changed ? p>.54 : SHOT.right==="đánh hỏng";
  mark.rotation.y=changed?0:Math.PI*.5;
  pen.position.z=.22-.18*action;
  pen.position.x=.34-.20*action;
  pen.rotation.z=-.24+.19*action;
  candle.intensity=12+.49*Math.sin(4*t);
  flame.scale.y=1.26+.1*Math.sin(4*t);
  historyCamera(st,p);
  if(world.canvas.width!==st.W || world.canvas.height!==st.H) renderer.setSize(st.W,st.H,false);
  backdrop(st,8,0);
  renderer.render(scene,camera);
  // Finish ANGLE/EGL drawing before copying this frame into the 2D compositor.
  if (st.captureMode) renderer.getContext().finish();
  st.ctx.drawImage(world.canvas,0,0,st.W,st.H);
  finish(st,8);
  const footer={"phê đỗ":"Quyển thi được phê đỗ","đánh hỏng":"Quyển thi bị đánh hỏng",
    "rọc phách":"Tách phần ghi danh tính","giấy đóng quyển":"Nhận quyển qua hình dáng giấy",
    "cửa phủ":"Phủ chúa Lê–Trịnh","tấu trình":"Tờ tâu về trường thi",
    "toàn cảnh":"Trường thi Hương · Thanh Hóa","tan trường":"Sau kỳ thi"};
  detailLabel(st,footer[SHOT.right],st.W*.5,st.H*.787,st.W*.72,st.isPortrait?27:34);
});
