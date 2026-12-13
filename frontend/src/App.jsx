import React, { useState } from "react";
import Overview from "./views/Overview.jsx";
import Knowledge from "./views/Knowledge.jsx";
import Inbox from "./views/Inbox.jsx";
import Scope from "./views/Scope.jsx";
import Evals from "./views/Evals.jsx";
import Review from "./views/Review.jsx";
import Settings from "./views/Settings.jsx";

const VIEWS = [["Overview", Overview], ["Knowledge Brain", Knowledge], ["Inbox Agent", Inbox], ["Meeting to Scope", Scope], ["Evaluations", Evals], ["Human Review", Review], ["Settings", Settings]];
export default function App() {
  const [view, setView] = useState(VIEWS[0][0]);
  const View = VIEWS.find((v) => v[0] === view)[1];
  return (
    <div className="app">
      <aside><div className="brand">AI Tech Consultant</div>
        <nav>{VIEWS.map(([n]) => <button key={n} className={n === view ? "nav active" : "nav"} onClick={() => setView(n)}>{n}</button>)}</nav></aside>
      <main><h1>{view}</h1><View /></main>
    </div>
  );
}
