/* Web / Map area radius (REPLIT (MAIN) 10, component 1792:27340): the ring
 * around a live fire on the console's maps, under its marker. A 1 px edge
 * round a 10 % tint on dark tiles; on light tiles a deeper fill and a brown
 * edge, so it still reads on pale streets. The fire's pulse is drawn on top
 * of it by FirePulse.jsx. */
export const AREA_RING = {
  dark: { color: '#ff9066', weight: 1, fillColor: '#ff9066', fillOpacity: 0.1 },
  light: { color: '#8c4f38', weight: 1, fillColor: '#d2560a', fillOpacity: 0.16 },
};

/* Figma draws it 120 px across, edge included, at any zoom (the live map). */
export const AREA_RING_RADIUS_PX = 59.5;
