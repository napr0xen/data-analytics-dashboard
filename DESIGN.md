# DataLens design

Product: a local analyst for people who have a data file and questions, where every number traces to a calculation.
Character: exact, quiet, tactile.
World: optics and measuring instruments: graphite neutrals, one lens-blue accent, fine hairlines.
Moments: the column profiler (every column drawn and inspectable) and the lead trend chart.
Signature: the reticle: four corner ticks that frame whatever is being inspected; the lens mark turns while an answer is computed.
Tools: Impeccable, Unslop; skipped: Hallmark (existing app), Astryx and 21st (React, this UI has no build step), Hairline (dense operational app, small SVG figures are drawn by hand).

## System
- Type: system sans; monospace only for analysis identifiers. Sizes 12 / 13 / 14 / 15 / 16 / 24.
- Colour: tokens in `style.css` (`light-dark()`); chart slots in `charts.js`. Accent marks action, selection and inspection.
- Spacing on a 4px grid. Radius 8 for controls, 12 for panels.
- Icons: authored line SVG, stroke 1.75.
- Motion: 150ms feedback, 320ms arrival, `cubic-bezier(0.16,1,0.3,1)`; all of it off under reduced motion. No loops except while work is running.
- Responsive: one column under 720px; column profiles stack name above plot.
- CSP: no inline scripts, no external assets.
