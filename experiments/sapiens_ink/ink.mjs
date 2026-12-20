import {circle,poly,curve,line,roundRect,arrow} from './wb.mjs';
const drawings=[],A='#ffd577',C='#fff1ce',M='#81e0c1',O='#ff996f';
const options={w:3,jitter:.31,head:11};
const L=(...p)=>poly(p,options), K=(...p)=>curve(p,options), R=(...p)=>roundRect(...p,options), B=(...p)=>circle(...p,options);
const person=(x,y,r=11)=>[B(x,y,r),K(x-r*1.65,y+r*3,x-r*1.5,y+r*1.3,x+r*1.5,y+r*1.3,x+r*1.65,y+r*3)];
const mark=(x,y)=>L(x-9,y,x-2,y+7,x+10,y-8);
const group=(color,...paths)=>paths.flat(Infinity).map(s=>({color,pts:[...s.pts]}));
const gold=(...p)=>group(A,...p), chalk=(...p)=>group(C,...p), mint=(...p)=>group(M,...p), coral=(...p)=>group(O,...p);
const add=(...p)=>drawings.push(p.flat());
const link=(x,y,a,b)=>arrow(x,y,a,b,options);
// Coordinates relative to the inset, in logical pixels.
add(mint(R(34,37,132,72,8),R(42,45,116,56,5)),gold(B(100,73,18)),mint(B(61,73,4),B(139,73,4)),chalk(person(31,152),person(169,152)),gold(link(61,157,139,157)),coral(mark(31,127),mark(169,127)));
const nodes=Array.from({length:6},(_,j)=>[100+72*Math.cos(j*Math.PI/3),100+72*Math.sin(j*Math.PI/3)]);
add(chalk(nodes.map(([x,y])=>person(x,y-9,7))),mint(nodes.map(([x,y])=>L(100+(x-100)*.39,100+(y-100)*.39,100+(x-100)*.76,100+(y-100)*.76))),gold(B(100,100,25),mark(100,100)));
add(chalk(person(41,88,12),person(159,88,12)),gold(L(17,134,183,134),K(40,173,67,134,133,134,160,173),L(18,134,18,173),L(182,134,182,173)),mint(link(55,53,145,53),link(145,68,55,68)));
console.log(JSON.stringify({money:drawings[0],network:drawings[1],bridge:drawings[2]}));
