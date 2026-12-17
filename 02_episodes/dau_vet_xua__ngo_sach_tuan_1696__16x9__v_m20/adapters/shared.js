function titlePlate(t, st) {
  const { W, H, ctx, safe } = st;
  const p = Math.min(1, t / SHOT.duration);
  const y = safe.top + (st.isPortrait ? 84 : 50);
  const w = Math.min(safe.w - 20, st.isPortrait ? 860 : 1120);
  const x = (W - w) / 2;
  ctx.save();
  ctx.fillStyle = "#221815ed";
  ctx.beginPath();
  ctx.roundRect(x, y - 31, w, 66, 8);
  ctx.fill();
  ctx.fillStyle = "#c19357";
  ctx.fillRect(x+21, y+31, (w-42)*p, 3);
  ctx.restore();
  st.drawText(SHOT.title, W/2, y, {
    family: '"DejaVu Sans"', weight: 600, align: "center", baseline: "middle",
    size: st.isPortrait ? 31 : 36, maxWidth: w-58, color: "#fbebcf", role: "title",
  });
}
function detailLabel(st, value, x, y, width, size=34, color="#f8e6c7") {
  st.drawText(value, x, y, { family: '"DejaVu Serif"', weight: 600,
    align: "center", baseline: "middle", maxWidth: width, size, color, role: "label" });
}
function frameShot(draw) {
  stage.meta.title = SHOT.title;
  stage.meta.duration = SHOT.duration;
  stage.meta.chapters = [];
  stage.meta.events = [];
  stage.meta.captions = [];
  stage.meta.narration = "";
  stage.start((time, st) => {
    const t = Math.max(0, Math.min(time, SHOT.duration));
    draw(t, t/SHOT.duration, st);
    titlePlate(t, st);
  });
}
