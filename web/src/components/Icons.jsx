/* Line icons drawn for Vigil: 20px grid, 1.6 stroke, round joins. */
const S = ({ children, size = 20, ...p }) => (
  <svg width={size} height={size} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...p}>{children}</svg>
);

export const IconPlan = (p) => <S {...p}><path d="M2.5 4.5l5-2 5 2 5-2v13l-5 2-5-2-5 2z" /><path d="M7.5 2.5v13M12.5 4.5v13" /></S>;
export const IconReplay = (p) => <S {...p}><circle cx="10" cy="10" r="7.5" /><path d="M8.3 6.8l4.6 3.2-4.6 3.2z" fill="currentColor" stroke="none" /></S>;
export const IconAlert = (p) => <S {...p}><path d="M10 2.8c2.6 3 4.6 5.4 4.6 8.4a4.6 4.6 0 01-9.2 0c0-1.7.8-3 1.8-4.2.3 1.4 1 2.1 1.8 2.3-.4-2.2.1-4.4 1-6.5z" /></S>;
export const IconVisitors = (p) => <S {...p}><circle cx="6.5" cy="6.5" r="2.5" /><path d="M2.5 16c.4-2.6 2-4 4-4s3.6 1.4 4 4" /><rect x="11" y="9" width="7" height="4.5" rx="1.2" /><path d="M12.5 13.5v1.2M16.5 13.5v1.2" /></S>;
export const IconIndex = (p) => <S {...p}><rect x="3" y="5" width="11" height="8" rx="1" /><path d="M6 15.5h11V8.5" /><circle cx="15.5" cy="15.5" r="0.1" /></S>;
export const IconAsk = (p) => <S {...p}><path d="M3.5 4.5h13v8.5h-7l-4 3v-3h-2z" /><path d="M7 8.5h6M7 11h3.5" /></S>;
export const IconFilm = (p) => <S {...p}><rect x="2.5" y="4" width="15" height="12" rx="1.2" /><path d="M6 4v12M14 4v12M2.5 8h3.5M2.5 12h3.5M14 8h3.5M14 12h3.5" /></S>;
export const IconChart = (p) => <S {...p}><path d="M3 16.5h14" /><path d="M5.5 13.5v-4M10 13.5V5M14.5 13.5V8" /></S>;
export const IconSettings = (p) => <S {...p}><path d="M3 6h8M15 6h2M3 14h2M9 14h8" /><circle cx="13" cy="6" r="2" /><circle cx="7" cy="14" r="2" /></S>;
export const IconFlow = (p) => <S {...p}><rect x="2.5" y="3" width="5" height="4" rx="1" /><rect x="12.5" y="3" width="5" height="4" rx="1" /><rect x="7.5" y="13" width="5" height="4" rx="1" /><path d="M7.5 5h5M5 7v3h10V7M10 10v3" /></S>;
export const IconRules = (p) => <S {...p}><path d="M5 3.5h10v13H5z" /><path d="M7.5 7h5M7.5 10h5M7.5 13h3" /></S>;
export const IconPlay = (p) => <S {...p}><path d="M6 4l10 6-10 6z" fill="currentColor" /></S>;
export const IconPause = (p) => <S {...p}><path d="M6.5 4v12M13.5 4v12" strokeWidth="2.4" /></S>;
export const IconBack = (p) => <S {...p}><path d="M15 15L9 10l6-5M5 5v10" /></S>;
export const IconClose = (p) => <S {...p}><path d="M5 5l10 10M15 5L5 15" /></S>;
export const IconSend = (p) => <S {...p}><path d="M3 10l14-6-5 13-2.5-5z" /></S>;
export const IconCheck = (p) => <S {...p}><path d="M4 10.5l4 4 8-9" /></S>;

export function Mark({ size = 26 }) {
  // Vigil mark: a quadcopter seen from above, inside the sensor footprint.
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <ellipse cx="16" cy="16" rx="15" ry="10.5" fill="none" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2 3" />
      <path d="M9 9l14 14M23 9L9 23" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
      {[[9, 9], [23, 9], [9, 23], [23, 23]].map(([x, y]) => <circle key={`${x}${y}`} cx={x} cy={y} r="3.6" fill="var(--mark-fill, #0f1a1e)" stroke="currentColor" strokeWidth="1.6" />)}
      <circle cx="16" cy="16" r="2.6" fill="var(--heat-high)" />
    </svg>
  );
}
