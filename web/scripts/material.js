/* SFOL surface detail. The caller clips to a cut face before painting.
 * Geometry is seeded per piece, with independent streams for anatomy and heat.
 * Optical coefficients below are illustrative, not calibrated tissue data. */
window.SFOLMaterial = (() => {
  const tau = 2 * Math.PI;
  const unit = n => Math.min(1, Math.max(0, n || 0));
  function stream(seed) {
    let v = Math.imul((seed | 0) ^ 0x5da83b, 0x45d9f3b);
    return () => {
      v = (Math.imul(v, 1664525) + 1013904223) >>> 0;
      return v / 4294967296;
    };
  }

  function paint(c, p, W, H) {
    if (!(W > 0 && H > 0)) return;
    const {key, noise, assay, shape} = p;
    const heat = unit(p.browning), oil = unit(p.oil);
    const loss = unit(p.loss), done = unit(p.s?.done);
    const rand = stream(noise), D = Math.sqrt(W * H);
    const strip = shape === 'strip';
    const meat = /^(pork|beef|chicken|lamb)/.test(key);
    const protein = unit((assay?.protein_g ?? 16) / 30);
    const fat = unit((assay?.fat_g ?? (key === 'pork_belly' ? 42 : 7)) / 50);
    const alpha = c.globalAlpha;
    function oval(x,y,rx,ry,angle,color,opacity) {
      const path = new Path2D();
      path.ellipse(x,y,rx,ry,angle,0,tau);
      c.fillStyle = color;
      c.globalAlpha = alpha * unit(opacity);
      c.fill(path);
    }
    function stroke(path,color,width,opacity) {
      c.strokeStyle = color;
      c.lineWidth = width;
      c.globalAlpha = alpha * unit(opacity);
      c.stroke(path);
    }

    c.save();
    try {
      c.lineCap = 'round';
      if (meat) {
        // Adjacent fibers follow the same cut, with small offsets and fat seams.
        const lean = key.startsWith('chicken') ? '#ffe4ba' : '#dc9868';
        oval(0,0,W,H,0,lean,.24*done);
        const slope = (rand()-.5)*.8, bow = (rand()-.5)*(.55+loss);
        const count = Math.round((strip ? 12 : 25) * (.8 + protein*.6));
        for (let i=0;i<count;i++) {
          const y = H*((i+rand()*.45)/count*1.6-.8);
          const f = new Path2D();
          f.moveTo(-.56*W,y-slope*H);
          f.bezierCurveTo(-.17*W,y+H*(bow+.08*rand()),.2*W,y-H*bow*.53,.56*W,y+slope*H);
          stroke(f,'#662517',D*(.005+rand()*.014),.11+.15*loss);
          if (i%6 === 2 || key === 'pork_belly' && i%5 === 0) {
            stroke(f,'#fff0cc',H*(.008+fat*.12)*(.65+rand()*.65),.74-.29*done);
          } else {
            stroke(f,'#ffe7c0',D*.005,.28);
          }
        }
      } else if (key.includes('tofu')) {
        const firm = key !== 'tofu';
        for (let i=0;i<(strip?36:78);i++) {
          const x=(rand()-.5)*W, y=(rand()-.5)*H;
          const r=D*(.003+.017*rand()**3)*(firm?.8:1)*(1+loss*.4);
          const a=rand()*tau;
          oval(x,y+r*.48,r*1.2,r*.92,a,'#fffdec',.47);
          oval(x,y,r,r*.75,a,'#804011',.13+.25*heat+.12*loss);
        }
      } else if (['cucumber','zucchini','eggplant','pumpkin'].includes(key)) {
        const phase = rand()*tau, dark = key === 'eggplant';
        for (let sector=0;sector<3;sector++) {
          const a=phase+tau*sector/3;
          const x=W*.185*Math.cos(a),y=H*.185*Math.sin(a);
          oval(x,y,W*.13,H*.14,0,dark?'#a56e2b':'#9bbc4b',.15);
          for (let j=0;j<7;j++) {
            const t=a+tau*j/7;
            const X=x+W*.085*Math.cos(t),Y=y+H*.09*Math.sin(t);
            oval(X,Y,D*.035,D*.016,t,'#82501a',.36);
            oval(X-D*.004,Y-D*.005,D*.028,D*.012,t,'#fff9ce',.84-.38*heat);
          }
        }
      } else if (strip) {
        for(let i=0;i<8;i++){
          const y=(rand()-.5)*H, f=new Path2D();
          f.moveTo(-W*.49,y);
          f.quadraticCurveTo(0,y+H*(rand()-.5)*.55,W*.49,y);
          stroke(f,i%2?'#fff6b8':'#80370b',D*.009,.13);
        }
      } else {
        const carrot=key==='carrot',x=W*(rand()-.5)*.14,y=H*(rand()-.5)*.14;
        const radius=carrot?.21:.32;
        oval(x,y,W*radius,H*radius,0,carrot?'#ffcd56':'#ffd67d',carrot?.62:.17);
        const rays = new Path2D();
        for(let i=0;i<55;i++){
          const a=tau*(i+rand())/55,u=W*Math.cos(a),v=H*Math.sin(a);
          const start=radius*(.72+rand()*.35),end=.32+rand()*.16;
          rays.moveTo(x+u*start,y+v*start);
          rays.lineTo(x+u*end,y+v*end);
        }
        stroke(rays,'#fff5b7',D*.009,carrot?.26:.11);
      }

      // Fixed spatial samples prevent crawling texture when state changes.
      const spot = stream(noise ^ 314159);
      for (let i=0;i<(strip?38:80);i++) {
        const x=(spot()-.5)*W,y=(spot()-.5)*H,n=spot(),a=spot()*tau;
        const r=D*(.004+n*n*.012);
        oval(x,y,r,r*.68,a,i%2?'#fff8da':'#77340d',.09+.13*heat);
        if(n < heat*.36) {
          const R=D*(.035+.08*heat)*(.74+.32*Math.sin(i));
          const g=c.createRadialGradient(x,y,0,x,y,R);
          g.addColorStop(0,'#742405');g.addColorStop(.52,'#a43e0d70');g.addColorStop(1,'#b0541500');
          oval(x,y,R,R,0,g,.21+.52*heat);
        }
      }
      const glint=stream(noise ^ 883);
      for(let i=0;i<7;i++){
        const x=W*(glint()-.55)*.76,y=H*(glint()-.68)*.57;
        oval(x,y,W*(.012+glint()*.043),D*.009,-.15,'#fffef1',(.09+.65*oil)*(1-.5*loss));
      }
    } finally {
      c.restore();
    }
  }
  return {paint};
})();
