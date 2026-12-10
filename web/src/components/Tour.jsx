/* Guided tour: a targeting reticle that flies between real parts of the console.
   Each step names a route and a [data-tour] anchor; the tour navigates, waits for the anchor,
   scrolls it into view and frames it. Esc ends, arrow keys move, focus stays in the card. */
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";

export const STEPS = [
  {
    route: "/console?run=03_night_loiter", anchor: "summary",
    title: "One sentence for the whole night",
    body: "The agent watched 15 frames around midnight. This is its summary, written from its own memory of who came and what it flagged.",
  },
  {
    route: "/console?run=03_night_loiter", anchor: "plan",
    title: "The property, from above",
    body: "Zones, the drone’s route and where alerts happened. Select any zone to see the frames taken there, or a tick on the timeline to replay from that moment.",
  },
  {
    route: "/console/replay?run=03_night_loiter&at=6", anchor: "frame",
    title: "The moment it decided",
    body: "Frame by frame: what the drone reported, what perception extracted and the telemetry behind it. At 00:01 the same person has been at the gate long enough to matter.",
  },
  {
    route: "/console/alerts?run=03_night_loiter", anchor: "alerts",
    title: "Alerts that explain themselves",
    body: "Each alert carries the rule, the evidence frames, a plain reason, a recommendation and the command it would give the drone. Repeats are merged, not repeated.",
  },
  {
    route: "/console/visitors?run=02_repeat_visitor", anchor: "visitors",
    title: "It remembers who came back",
    body: "The blue Ford F150 is one vehicle with two visits, not two vehicles. Memory across frames is what turns a second visit into an alert.",
  },
  {
    route: "/console/index?run=02_repeat_visitor", anchor: "index",
    title: "Every frame is searchable",
    body: "Search by object, zone, time or words. Switch to “Describe it” to search by meaning, like “someone carrying something”.",
  },
  {
    route: "/console/ask?run=02_repeat_visitor", anchor: "ask",
    title: "Ask in plain words",
    body: "Questions are answered from the frame index and the alert log, with the frames it used. Try “When did the pickup come back?”",
  },
  {
    route: "/console/video", anchor: "video",
    title: "Bring your own footage",
    body: "Upload a clip: a detector trained on drone imagery runs in your browser and the same agent processes the frames. Saved real footage from VisDrone is above.",
  },
  {
    route: "/console/evaluation", anchor: "eval",
    title: "Measured, not claimed",
    body: "Every scenario has hand-written ground truth. Held-out scenarios were written separately, and the same scenarios run without memory to show what memory adds.",
  },
];

const TourCtx = createContext({ start: () => {}, active: false });
export const useTour = () => useContext(TourCtx);

export function TourProvider({ children }) {
  const [step, setStep] = useState(-1);
  const start = useCallback(() => setStep(0), []);
  return (
    <TourCtx.Provider value={{ start, active: step >= 0 }}>
      {children}
      <AnimatePresence>{step >= 0 && <TourOverlay step={step} setStep={setStep} />}</AnimatePresence>
    </TourCtx.Provider>
  );
}

const PAD = 10;

function findRect(anchor) {
  const el = document.querySelector(`[data-tour="${anchor}"]`);
  if (!el) return null;
  const r = el.getBoundingClientRect();
  // very tall anchors (a whole list) are framed at their top part
  const h = Math.min(r.height, window.innerHeight * 0.62);
  return { el, x: r.left - PAD, y: r.top - PAD, w: r.width + PAD * 2, h: h + PAD * 2 };
}

function TourOverlay({ step, setStep }) {
  const nav = useNavigate();
  const loc = useLocation();
  const s = STEPS[step];
  const [rect, setRect] = useState(null);
  const card = useRef(null);
  const end = useCallback(() => setStep(-1), [setStep]);
  const go = useCallback((n) => (n < 0 || n >= STEPS.length ? end() : setStep(n)), [end, setStep]);

  // navigate to the step's page if needed
  useEffect(() => {
    const target = s.route;
    if (loc.pathname + loc.search !== target) nav(target);
  }, [step]); // eslint-disable-line react-hooks/exhaustive-deps

  // wait for the anchor, scroll to it, then keep the frame in sync with scroll and resize
  useEffect(() => {
    let alive = true, tries = 0, scrolled = false;
    setRect(null);
    const tick = () => {
      if (!alive) return;
      const r = findRect(s.anchor);
      if (!r) { if (tries++ < 60) setTimeout(tick, 100); return; }
      if (!scrolled) {
        scrolled = true;
        const top = r.el.getBoundingClientRect().top + window.scrollY - Math.max(90, window.innerHeight * 0.16);
        window.scrollTo({ top: Math.max(0, top), behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
        setTimeout(tick, 420);
        return;
      }
      setRect(r);
    };
    // page transitions fade in over ~0.25 s
    const t = setTimeout(tick, 280);
    const sync = () => { const r = findRect(s.anchor); if (r) setRect(r); };
    window.addEventListener("scroll", sync, { passive: true });
    window.addEventListener("resize", sync);
    return () => { alive = false; clearTimeout(t); window.removeEventListener("scroll", sync); window.removeEventListener("resize", sync); };
  }, [step, s.anchor]);

  useEffect(() => {
    const k = (e) => {
      if (e.key === "Escape") end();
      else if (e.key === "ArrowRight") go(step + 1);
      else if (e.key === "ArrowLeft" && step > 0) go(step - 1);
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [step, go, end]);

  useEffect(() => { card.current?.focus({ preventScroll: true }); }, [step, rect != null]);

  // place the card beside the frame: below if there is room, else above, else right side
  const [pos, setPos] = useState({ left: 24, top: 24 });
  useLayoutEffect(() => {
    const cw = Math.min(380, window.innerWidth - 32), ch = card.current?.offsetHeight || 220;
    const vw = window.innerWidth, vh = window.innerHeight;
    if (!rect) { setPos({ left: (vw - cw) / 2, top: vh / 2 - ch / 2 }); return; }
    let left = Math.min(Math.max(16, rect.x), vw - cw - 16), top;
    if (rect.y + rect.h + ch + 28 < vh) top = rect.y + rect.h + 14;
    else if (rect.y - ch - 14 > 16) top = rect.y - ch - 14;
    else if (rect.x + rect.w + cw + 28 < vw) { left = rect.x + rect.w + 14; top = Math.min(Math.max(16, rect.y), vh - ch - 16); }
    else top = vh - ch - 16;
    setPos({ left, top });
  }, [rect, step]);

  const frame = rect || { x: window.innerWidth / 2, y: window.innerHeight / 2, w: 0, h: 0 };
  const spring = { type: "spring", stiffness: 210, damping: 30 };
  return (
    <motion.div className="tour" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }}>
      <div className="tour-catch" onClick={end} aria-hidden="true" />
      <motion.div className="tour-frame" aria-hidden="true" initial={false} transition={spring}
        animate={{ left: frame.x, top: frame.y, width: frame.w, height: frame.h, opacity: rect ? 1 : 0 }}>
        <i /><i /><i /><i />
      </motion.div>
      <motion.div ref={card} className="tour-card" role="dialog" aria-modal="true" aria-labelledby="tour-title" tabIndex={-1}
        initial={false} animate={{ left: pos.left, top: pos.top }} transition={spring}>
        <AnimatePresence mode="wait">
          <motion.div key={step} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.16 }}>
            <div className="tour-steps" aria-label={`Step ${step + 1} of ${STEPS.length}`}>
              {STEPS.map((_, i) => <button key={i} className={i === step ? "on" : i < step ? "done" : ""} onClick={() => go(i)} aria-label={`Go to step ${i + 1}`} />)}
            </div>
            <h2 id="tour-title" className="d-4">{s.title}</h2>
            <p>{s.body}</p>
          </motion.div>
        </AnimatePresence>
        <div className="tour-actions">
          <button className="link-btn" onClick={end}>End tour</button>
          <span style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
            {step > 0 && <button className="btn small ghost" onClick={() => go(step - 1)}>Back</button>}
            <button className="btn small" onClick={() => go(step + 1)}>{step === STEPS.length - 1 ? "Finish" : "Next"}</button>
          </span>
        </div>
      </motion.div>
    </motion.div>
  );
}
