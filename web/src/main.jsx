import { StrictMode, lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { MotionConfig } from "framer-motion";
import "./styles.css";
import { DataProvider, useData } from "./lib/data";
import Landing from "./pages/Landing";
import ConsoleLayout from "./pages/console/Layout";
import Overview from "./pages/console/Overview";
import { SpotlightTracker } from "./components/fx";
import { TourProvider } from "./components/Tour";

const Replay = lazy(() => import("./pages/console/Replay"));
const Alerts = lazy(() => import("./pages/console/Alerts"));
const Visitors = lazy(() => import("./pages/console/Visitors"));
const FrameIndex = lazy(() => import("./pages/console/FrameIndex"));
const Ask = lazy(() => import("./pages/console/Ask"));
const Video = lazy(() => import("./pages/console/Video"));
const Evaluation = lazy(() => import("./pages/console/Evaluation"));
const Settings = lazy(() => import("./pages/console/Settings"));
const Rules = lazy(() => import("./pages/console/Rules"));
const How = lazy(() => import("./pages/How"));
const Report = lazy(() => import("./pages/console/Report"));

function Page({ children }) {
  return <Suspense fallback={<div className="page"><div className="skel" style={{ height: 320 }} /></div>}>{children}</Suspense>;
}

function NotFound() {
  return (
    <div className="page" style={{ maxWidth: 640, margin: "10vh auto" }}>
      <h1 className="d-2">This page is outside the geofence</h1>
      <p className="lede">The address doesn’t match any view. Head back to the console or the start page.</p>
      <p style={{ display: "flex", gap: 10 }}><a className="btn" href="/console">Open the console</a><a className="btn ghost" href="/">Start page</a></p>
    </div>
  );
}

function App() {
  const { prefs } = useData();
  return (
    <MotionConfig reducedMotion={prefs.motion === "reduced" ? "always" : "user"}>
      <SpotlightTracker />
      <TourProvider>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/how" element={<Page><How /></Page>} />
        <Route path="/console" element={<ConsoleLayout />}>
          <Route index element={<Overview />} />
          <Route path="replay" element={<Page><Replay /></Page>} />
          <Route path="alerts" element={<Page><Alerts /></Page>} />
          <Route path="visitors" element={<Page><Visitors /></Page>} />
          <Route path="index" element={<Page><FrameIndex /></Page>} />
          <Route path="ask" element={<Page><Ask /></Page>} />
          <Route path="video" element={<Page><Video /></Page>} />
          <Route path="evaluation" element={<Page><Evaluation /></Page>} />
          <Route path="settings" element={<Page><Settings /></Page>} />
          <Route path="rules" element={<Page><Rules /></Page>} />
          <Route path="report" element={<Page><Report /></Page>} />
        </Route>
        <Route path="/dashboard" element={<Navigate to="/console" replace />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
      </TourProvider>
    </MotionConfig>
  );
}

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <BrowserRouter>
      <DataProvider><App /></DataProvider>
    </BrowserRouter>
  </StrictMode>,
);
