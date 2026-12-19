import React from "react";
import { Composition, registerRoot } from "remotion";
import { CourtTest as DioramaTest, COURT_FRAMES as DIORAMA_FRAMES } from "./videos/diorama/Court";
import { CourtTest as PbrCourtTest, COURT_FRAMES as COURT_FRAMES } from "./videos/court/Court";
import { NauruShort, NAURU_FRAMES } from "./videos/nauru_dkt/NauruShort";
import { QueVanPhongShort, QVP_FPS, QVP_FRAMES } from "./videos/que_van_phong/QueVanPhongShort";
import { SachViShort, SACH_FPS, SACH_FRAMES } from "./videos/sach_vi/SachViShort";

const Root: React.FC = () => (
  <>
    <Composition id="QueVanPhong" component={QueVanPhongShort} durationInFrames={QVP_FRAMES} fps={QVP_FPS} width={1080} height={1920} />
    <Composition id="SachVi" component={SachViShort} durationInFrames={SACH_FRAMES} fps={SACH_FPS} width={1080} height={1920} />
    <Composition id="NauruDKT" component={NauruShort} durationInFrames={NAURU_FRAMES} fps={30} width={1080} height={1920} />
    <Composition id="Diorama" component={DioramaTest} durationInFrames={DIORAMA_FRAMES} fps={30} width={1080} height={1920} />
    <Composition id="CourtPBR" component={PbrCourtTest} durationInFrames={COURT_FRAMES} fps={30} width={1080} height={1920} />
  </>
);

registerRoot(Root);
