import React, { useEffect, useRef, useState } from "react";
import {
  Activity, ArrowDownRight, ArrowRight, ArrowUpRight, BadgeCheck, Bell,
  BookOpen, Check, CheckCheck, ChevronDown, CircleHelp, Clock3, FileImage,
  Fingerprint, HeartHandshake, ImagePlus, MapPin, Menu, Package, Plus,
  Search, ShieldCheck, Sparkles, Upload, X
} from "lucide-react";

const categories = ["Bottle", "Bag", "Electronics", "Keys", "Notebook", "Clothing", "Umbrella", "Sports gear", "Other"];
const locations = ["Engineering Atrium", "Library Steps", "North Cafeteria", "Sports Hall", "Student Commons", "Science Block", "Main Gate"];
const localNow = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
const today = localNow.slice(0, 10);

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json().catch(function () { return {}; });
  if (!response.ok) throw new Error(data.detail || "That request could not be completed.");
  return data;
}

function titleCase(value) {
  return String(value || "").replaceAll("_", " ").replace(/\b\w/g, function (letter) { return letter.toUpperCase(); });
}

function timeLabel(value) {
  if (!value) return "Just now";
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function App() {
  const [page, setPage] = useState("overview");
  const [health, setHealth] = useState(null);
  const [dashboard, setDashboard] = useState({ counts: {}, reports: [] });
  const [claims, setClaims] = useState([]);
  const [trace, setTrace] = useState([]);
  const [matches, setMatches] = useState([]);
  const [activeCase, setActiveCase] = useState(null);
  const [activeKind, setActiveKind] = useState("lost");
  const [activeRun, setActiveRun] = useState("");
  const [runStatus, setRunStatus] = useState("idle");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [claimMatch, setClaimMatch] = useState(null);
  const [claimProof, setClaimProof] = useState("");
  const [mobileNav, setMobileNav] = useState(false);
  const [photoPreview, setPhotoPreview] = useState("");
  const streamRef = useRef(null);

  async function refresh() {
    try {
      const values = await Promise.all([
        api("/api/health"),
        api("/api/dashboard"),
        api("/api/admin/claims"),
        api("/api/trace/recent")
      ]);
      setHealth(values[0]);
      setDashboard(values[1]);
      setClaims(values[2]);
      if (trace.length === 0) setTrace(values[3]);
    } catch (problem) {
      setError(problem.message);
    }
  }

  useEffect(function () {
    refresh();
    return function () {
      if (streamRef.current) streamRef.current.close();
    };
  }, []);

  function startStream(runToken, caseToken, kind) {
    if (streamRef.current) streamRef.current.close();
    setTrace([]);
    setMatches([]);
    setActiveCase(caseToken);
    setActiveKind(kind || "lost");
    setActiveRun(runToken);
    setRunStatus("running");
    const source = new EventSource("/api/runs/" + encodeURIComponent(runToken) + "/events");
    streamRef.current = source;
    source.onmessage = function (event) {
      try {
        const item = JSON.parse(event.data);
        setTrace(function (items) { return items.concat(item); });
      } catch (_) {}
    };
    source.addEventListener("done", async function (event) {
      source.close();
      try {
        const done = JSON.parse(event.data);
        setRunStatus(done.status);
        if (done.status === "complete" && kind !== "ownership_review") {
          const result = await api("/api/runs/" + encodeURIComponent(runToken));
          setMatches(result.matches || []);
        }
        await refresh();
      } catch (problem) {
        setError(problem.message);
        setRunStatus("failed");
      }
    });
    source.onerror = function () {
      if (source.readyState === EventSource.CLOSED && runStatus === "running") {
        setRunStatus("reconnecting");
      }
    };
  }

  async function startDemo() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/api/demo/run", { method: "POST" });
      setNotice("Fictional bottle report added. The three roles are checking it now.");
      startStream(result.run_token, result.case_token, "lost");
      setPage("overview");
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  }

  async function submitReport(event) {
    event.preventDefault();
    const formElement = event.currentTarget;
    setBusy(true);
    setError("");
    setNotice("");
    const form = new FormData(formElement);
    try {
      const result = await api("/api/reports", { method: "POST", body: form });
      const kind = String(form.get("kind") || "lost");
      setNotice("Report saved. Matching will finish in the activity panel.");
      formElement.reset();
      setPhotoPreview("");
      startStream(result.run_token, result.case_token, kind);
      setPage("overview");
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  }

  async function submitOwnerClaim(match, guided) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api(guided ? "/api/demo/claim" : "/api/claims", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(guided
          ? { lost_token: match.lost_token, found_token: match.found_token }
          : { lost_token: match.lost_token, found_token: match.found_token, private_evidence: claimProof })
      });
      setNotice(result.message);
      setClaimMatch(null);
      setClaimProof("");
      startStream(result.run_token, match.lost_token, "ownership_review");
      await refresh();
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  }

  async function staffAction(claimToken, action) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/api/admin/review", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ claim_token: claimToken, action })
      });
      setNotice(result.message);
      await refresh();
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  }

  function navigate(nextPage) {
    setPage(nextPage);
    setMobileNav(false);
    setError("");
  }

  return (
    <div className="app-shell">
      <aside className={"sidebar " + (mobileNav ? "sidebar-open" : "")}>
        <div className="brand">
          <div className="brand-mark"><Search size={20} strokeWidth={2.6} /></div>
          <div><b>findr</b><span>Campus lost &amp; found</span></div>
          <button className="mobile-close icon-button" onClick={function () { setMobileNav(false); }} aria-label="Close menu"><X size={19} /></button>
        </div>
        <div className="workspace-chip"><span className="online-dot"></span> NIAT campus <ChevronDown size={14} /></div>
        <p className="nav-label">WORKSPACE</p>
        <nav className="side-nav" aria-label="Main navigation">
          <button className={page === "overview" ? "nav-item active" : "nav-item"} onClick={function () { navigate("overview"); }}><Package size={18} />Overview<span className="nav-count">{(dashboard.counts.lost || 0) + (dashboard.counts.found || 0)}</span></button>
          <button className={page === "report" ? "nav-item active" : "nav-item"} onClick={function () { navigate("report"); }}><Plus size={18} />Report an item</button>
          <button className={page === "staff" ? "nav-item active" : "nav-item"} onClick={function () { navigate("staff"); }}><ShieldCheck size={18} />Staff review{claims.some(function (claim) { return claim.status === "verified_waiting_staff"; }) && <span className="nav-badge">!</span>}</button>
        </nav>
        <div className="sidebar-bottom">
          <div className="privacy-mini"><ShieldCheck size={16} /><div><b>Careful by design</b><span>Private clues stay private</span></div></div>
          <div className="profile"><div className="avatar">N</div><div className="profile-copy"><b>NIAT demo space</b><span>Fictional sample data</span></div><CircleHelp size={17} className="muted-icon" /></div>
        </div>
      </aside>
      {mobileNav && <button className="scrim" aria-label="Close navigation" onClick={function () { setMobileNav(false); }} />}

      <main className="main-area">
        <header className="topbar">
          <button className="mobile-menu icon-button" onClick={function () { setMobileNav(true); }} aria-label="Open menu"><Menu size={20} /></button>
          <div className="breadcrumb"><span>NIAT campus</span><span className="crumb-slash">/</span><b>{page === "overview" ? "Overview" : page === "report" ? "Report an item" : "Staff review"}</b></div>
          <div className="topbar-right">
            <div className={"ai-pill " + (health && health.ai.available ? "ai-live" : "")}><span className="online-dot"></span>{health && health.ai.available ? "Local vision AI" : "Image match ready"}</div>
            <button className="notification-button icon-button" aria-label="Notifications"><Bell size={18} /><i></i></button>
          </div>
        </header>
        <div className="content">
          {error && <div className="toast toast-error"><span>{error}</span><button onClick={function () { setError(""); }} aria-label="Dismiss"><X size={17} /></button></div>}
          {notice && <div className="toast toast-success"><Check size={17} /><span>{notice}</span><button onClick={function () { setNotice(""); }} aria-label="Dismiss"><X size={17} /></button></div>}

          {page === "overview" && <Overview
            health={health} dashboard={dashboard} claims={claims} trace={trace} matches={matches}
            activeRun={activeRun} activeCase={activeCase} activeKind={activeKind} runStatus={runStatus}
            busy={busy} onDemo={startDemo} onReport={function () { navigate("report"); }}
            onClaim={function (match, guided) { if (guided) submitOwnerClaim(match, true); else setClaimMatch(match); }} onStaff={function () { navigate("staff"); }}
          />}
          {page === "report" && <ReportPage onSubmit={submitReport} busy={busy} photoPreview={photoPreview} setPhotoPreview={setPhotoPreview} />}
          {page === "staff" && <StaffPage claims={claims} busy={busy} onAction={staffAction} />}
        </div>
      </main>
      {claimMatch && <div className="modal-backdrop" role="presentation" onMouseDown={function (event) { if (event.target === event.currentTarget) setClaimMatch(null); }}>
        <div className="claim-modal" role="dialog" aria-modal="true" aria-labelledby="claim-title">
          <button className="modal-close icon-button" onClick={function () { setClaimMatch(null); }} aria-label="Close"><X size={18} /></button>
          <div className="modal-icon"><Fingerprint size={21} /></div>
          <p className="eyebrow">OWNERSHIP CHECK</p>
          <h2 id="claim-title">Tell us one private detail</h2>
          <p className="modal-copy">Share a distinguishing detail that is not in the public description. FINDR checks it on the server. It is never shown to the finder or other students.</p>
          <label className="field-label" htmlFor="claim-proof">Private item detail</label>
          <textarea id="claim-proof" rows="3" maxLength="300" value={claimProof} onChange={function (event) { setClaimProof(event.target.value); }} placeholder="A small scratch, sticker, or other detail you remember…" />
          <div className="modal-footnote"><ShieldCheck size={15} /> Staff approval is required before any handover.</div>
          <button className="button button-primary full-button" disabled={busy || claimProof.trim().length < 4} onClick={function () { submitOwnerClaim(claimMatch, false); }}>{busy ? "Checking…" : "Submit private detail"}<ArrowRight size={16} /></button>
        </div>
      </div>}
    </div>
  );
}

function Overview(props) {
  const counts = props.dashboard.counts || {};
  return (
    <>
      <section className="hero">
        <div className="hero-copy">
          <div className="hero-kicker"><Sparkles size={15} /> A calmer way to reunite with your stuff</div>
          <h1>Lost something?<br /><em>Let’s find its way back.</em></h1>
          <p>FINDR compares item photos, descriptions, time and campus zones, then keeps every return in human hands.</p>
          <div className="hero-actions">
            <button className="button button-primary" onClick={props.onReport}><Plus size={17} />Report an item</button>
            <button className="button button-quiet" onClick={props.onDemo} disabled={props.busy}><Sparkles size={16} />{props.busy ? "Starting…" : "Run guided demo"}</button>
          </div>
          <div className="hero-note"><ShieldCheck size={15} /><span>Private details stay server-side · Staff must approve every return</span></div>
        </div>
        <div className="hero-art" aria-hidden="true">
          <div className="orbit orbit-one"></div><div className="orbit orbit-two"></div>
          <div className="art-card art-card-back"><span className="art-chip"><MapPin size={13} />Library steps</span><div className="art-scribble"></div><div className="art-mini-lines"></div></div>
          <div className="art-card art-card-front"><div className="art-object bottle-object"><span></span></div><div className="art-caption"><div><b>Forest green bottle</b><span>Possible match</span></div><strong>94%</strong></div></div>
          <div className="match-burst"><Check size={17} /></div>
          <div className="art-float"><Sparkles size={14} />visual clue found</div>
        </div>
      </section>

      <section className="metrics-grid" aria-label="Campus item totals">
        <Metric label="Items reported lost" value={counts.lost || 0} icon={<Search size={17} />} color="lavender" trend="Looking for their way home" />
        <Metric label="Items handed in" value={counts.found || 0} icon={<Package size={17} />} color="mint" trend="Safely with campus staff" />
        <Metric label="Claims to review" value={counts.claims_waiting || 0} icon={<ShieldCheck size={17} />} color="peach" trend="A human check comes next" />
        <Metric label="Items reunited" value={counts.returned || 0} icon={<HeartHandshake size={17} />} color="blue" trend="Handover recorded by staff" />
      </section>

      <div className="section-heading"><div><p className="eyebrow">THE MATCH DESK</p><h2>Find the right connection</h2></div><span className="section-caption"><Activity size={15} />{props.runStatus === "running" ? "Agents are working" : "Ready for a new report"}</span></div>
      <div className="work-grid">
        <section className="panel match-panel">
          <div className="panel-head"><div><div className="panel-icon mint"><Search size={18} /></div></div><div className="panel-head-copy"><h3>Ranked possibilities</h3><p>Every score comes with a reason.</p></div><span className="panel-live"><i></i>{props.matches.length ? props.matches.length + " found" : "LIVE"}</span></div>
          {props.activeCase && props.runStatus === "running" && <div className="running-banner"><span className="spinner"></span><div><b>Checking a new report</b><span>Image, description, campus zone and time are being compared.</span></div></div>}
          {props.matches.length > 0 ? <div className="match-list">
            {props.matches.map(function (match, index) {
              const canClaim = props.activeKind === "lost";
              return <div className="match-card" key={index}>
                <div className="match-photo">{match.report.photo_url ? <img src={match.report.photo_url} alt="Fictional item photo" /> : <div className="photo-empty"><FileImage size={22} /></div>}<span className="match-number">0{index + 1}</span></div>
                <div className="match-main">
                  <div className="match-title-row"><div><span className="category-label">{match.report.category}</span><h4>{match.report.description}</h4></div><div className="score"><b>{match.score}%</b><span>match</span></div></div>
                  <div className="match-meta"><span><MapPin size={13} />{match.report.location}</span><span><Clock3 size={13} />{timeLabel(match.report.occurred_at)}</span></div>
                  <div className="reason-row">{match.reasons.map(function (reason) { return <span className="reason-chip" key={reason}><Check size={12} />{reason}</span>; })}</div>
                  <div className="match-actions">
                    {canClaim && match.report.is_demo
                      ? <button className="button button-primary button-small" disabled={props.busy} onClick={function () { props.onClaim(match, true); }}>Verify fictional owner <ArrowRight size={14} /></button>
                      : canClaim
                        ? <button className="button button-primary button-small" disabled={props.busy} onClick={function () { props.onClaim(match); }}>I think this is mine <ArrowRight size={14} /></button>
                        : <span className="pending-note"><ShieldCheck size={14} />Owner claim and staff check required</span>}
                    <span className="safe-match"><ShieldCheck size={13} />No auto-release</span>
                  </div>
                </div>
              </div>;
            })}
          </div> : <div className="empty-matches">
            {props.runStatus === "running" ? <div className="empty-orbit"><span className="spinner"></span></div> : <div className="empty-orbit"><Search size={22} /></div>}
            <h4>{props.activeCase ? (props.runStatus === "running" ? "Looking across the campus…" : "No close matches yet") : "Your next match starts here"}</h4>
            <p>{props.activeCase ? "If the right item is in the database, it will appear here with a short explanation." : "Report a lost or found item to compare images, time, description and location."}</p>
            {!props.activeCase && <button className="text-button" onClick={props.onReport}>Create a report <ArrowRight size={15} /></button>}
          </div>}
          <div className="panel-foot"><span><span className="foot-dot"></span>Powered by {props.health && props.health.ai.available ? "local Qwen vision + FINDR scoring" : "FINDR image and text scoring"}</span><button className="plain-link" onClick={props.onStaff}>Review process <ArrowRight size={14} /></button></div>
        </section>

        <section className="panel trace-panel">
          <div className="panel-head"><div className="panel-icon lavender"><Activity size={18} /></div><div className="panel-head-copy"><h3>Agent activity</h3><p>Structured handoffs, visible as they happen.</p></div><span className={"trace-state " + (props.runStatus === "running" ? "trace-active" : "")}>{props.runStatus === "running" ? "RUNNING" : props.trace.length ? "RECENT" : "IDLE"}</span></div>
          <div className="agent-stack">
            <AgentCard icon={<ImagePlus size={15} />} title="Vision Extractor" subtitle="Reads item-only image cues" state={agentState(props.trace, "Vision Extractor", props.runStatus)} tint="mint" />
            <div className="handoff-line"><span>attributes →</span></div>
            <AgentCard icon={<Search size={15} />} title="Matching Agent" subtitle="Queries SQLite and scores candidates" state={agentState(props.trace, "Matching Agent", props.runStatus)} tint="lavender" />
            <div className="handoff-line"><span>private claim →</span></div>
            <AgentCard icon={<Fingerprint size={15} />} title="Ownership Reviewer" subtitle="Checks evidence without exposing clues" state={agentState(props.trace, "Ownership Reviewer", props.runStatus)} tint="peach" />
          </div>
          <div className="trace-log">
            <div className="trace-log-head"><b>LIVE TRACE</b><span>{props.trace.length} events</span></div>
            {props.trace.length ? props.trace.slice(-5).map(function (item, index) {
              return <div className="trace-event" key={index}><span className={"trace-mark " + item.status}></span><div><b>{item.agent}</b><span>{item.action}</span></div><time>{timeLabel(item.created_at)}</time></div>;
            }) : <div className="trace-placeholder"><span className="trace-mark idle"></span><span>Run a match to watch each handoff.</span></div>}
          </div>
        </section>
      </div>

      <div className="section-heading recent-heading"><div><p className="eyebrow">CAMPUS BOARD</p><h2>Recently reported</h2></div><button className="text-button" onClick={props.onReport}>Add a report <Plus size={15} /></button></div>
      <section className="recent-grid">
        {(props.dashboard.reports || []).slice(0, 4).map(function (item, index) {
          return <div className="recent-card" key={index}>
            <div className="recent-photo">{item.photo_url ? <img src={item.photo_url} alt="Fictional item" /> : <Package size={21} />}</div>
            <div className="recent-copy"><div><span className={"type-pill " + item.kind}>{item.kind}</span>{item.is_demo && <span className="fiction-pill">FICTIONAL</span>}</div><h4>{item.category}</h4><p><MapPin size={12} />{item.location}</p><span className="recent-status">{titleCase(item.status)}</span></div>
          </div>;
        })}
      </section>
      <div className="demo-disclaimer"><span className="demo-stamp">DEMO</span><span>All starter reports are fictional. Do not add student names, contact details, serial numbers, or sensitive identifiers.</span><span className="disclaimer-separator"></span><span>{props.health && props.health.ai.available ? "Photos stay on this Mac for local vision analysis." : "Local deterministic image matching is active."}</span></div>
    </>
  );
}

function Metric(props) {
  return <div className="metric-card"><div className={"metric-icon " + props.color}>{props.icon}</div><div className="metric-top"><span>{props.label}</span><ArrowUpRight size={15} /></div><div className="metric-value">{props.value}</div><div className="metric-foot"><span className="metric-trend"></span>{props.trend}</div></div>;
}

function agentState(trace, name, runStatus) {
  const event = trace.slice().reverse().find(function (item) { return item.agent === name; });
  if (event) return event.status === "running" ? "Working" : event.status === "failed" ? "Needs review" : "Complete";
  if (runStatus === "running") return "Queued";
  return "Ready";
}

function AgentCard(props) {
  return <div className="agent-card"><div className={"agent-icon " + props.tint}>{props.icon}</div><div className="agent-copy"><b>{props.title}</b><span>{props.subtitle}</span></div><span className={"agent-status " + (props.state === "Complete" ? "complete" : props.state === "Working" ? "working" : "")}>{props.state === "Complete" && <Check size={11} />}{props.state}</span></div>;
}

function ReportPage(props) {
  return <div className="report-layout">
    <section className="report-intro">
      <div className="eyebrow"><Package size={14} />CAMPUS ITEM REPORT</div>
      <h1>Let’s get it<br /><em>back to you.</em></h1>
      <p>Tell FINDR what happened. We’ll compare item details privately and show you a short list of possible matches.</p>
      <div className="report-steps"><div className="step"><span>01</span><div><b>Share the basics</b><small>Category, time and campus zone.</small></div></div><div className="step"><span>02</span><div><b>Let the agents compare</b><small>Photo cues, words, place and date.</small></div></div><div className="step"><span>03</span><div><b>Keep the return human</b><small>Private proof, then staff approval.</small></div></div></div>
      <div className="privacy-callout"><ShieldCheck size={18} /><div><b>Your private detail won’t be public</b><span>No names or contact details are collected. For found items, add a hidden clue the owner can confirm.</span></div></div>
    </section>
    <section className="panel form-panel">
      <div className="form-title"><div><p className="eyebrow">NEW REPORT</p><h2>Item details</h2></div><span className="required-legend"><i></i>Required</span></div>
      <form onSubmit={props.onSubmit}>
        <div className="field-group"><span className="field-label">I’m reporting a</span><div className="segmented"><label><input type="radio" name="kind" value="lost" defaultChecked /><span><Search size={15} />Lost item</span></label><label><input type="radio" name="kind" value="found" /><span><Package size={15} />Found item</span></label></div></div>
      <div className="form-row">
          <label className="field-group"><span className="field-label">Item category <i>*</i></span><select name="category" defaultValue="Bottle" required>{categories.map(function (item) { return <option key={item}>{item}</option>; })}</select></label>
          <label className="field-group"><span className="field-label">Campus zone <i>*</i></span><select name="location" defaultValue="Engineering Atrium" required>{locations.map(function (item) { return <option key={item}>{item}</option>; })}</select></label>
        </div>
        <label className="field-group"><span className="field-label">When was it lost or found? <i>*</i></span><input type="datetime-local" name="occurred_at" defaultValue={localNow} max={localNow} required /></label>
        <label className="field-group"><span className="field-label">Public description <i>*</i><small> Keep it useful, but leave one detail private.</small></span><textarea name="description" rows="3" minLength="8" maxLength="700" required placeholder="Color, shape, material, and where it was last seen…"></textarea></label>
        <label className="field-group upload-field"><span className="field-label">Item photo <small>Optional · JPG, PNG or WebP, up to 6 MB</small></span><input className="file-input" type="file" name="photo" accept="image/jpeg,image/png,image/webp" onChange={function (event) { const file = event.target.files && event.target.files[0]; props.setPhotoPreview(file ? URL.createObjectURL(file) : ""); }} /><span className="upload-box">{props.photoPreview ? <><img src={props.photoPreview} alt="Selected item preview" /><span><b>Photo ready</b><small>Image stays on this device for local vision.</small></span></> : <><span className="upload-icon"><Upload size={17} /></span><span><b>Choose a photo</b><small>Clear item-only photos work best.</small></span><ImagePlus size={17} className="upload-end" /></>}</span></label>
        <label className="field-group clue-field"><span className="field-label">Private distinguishing detail <small>Only used for found-item ownership review; never shown in public matches.</small></span><input type="text" name="private_clue" maxLength="300" placeholder="Required for found items. Leave blank if reporting a lost item." /><span className="field-hint"><Fingerprint size={13} />Avoid serial numbers, passwords or sensitive information.</span></label>
        <div className="form-consent"><ShieldCheck size={16} /><span>Reports in this local demo are fictional. For a real deployment, campus staff must sign in before reviewing claims.</span></div>
        <button className="button button-primary full-button submit-button" disabled={props.busy}>{props.busy ? <><span className="spinner spinner-light"></span>Saving report…</> : <><Search size={16} />Save &amp; find matches<ArrowRight size={16} /></>}</button>
      </form>
    </section>
  </div>;
}

function StaffPage(props) {
  const waiting = props.claims.filter(function (claim) { return claim.status === "verified_waiting_staff"; });
  const approved = props.claims.filter(function (claim) { return claim.status === "approved"; });
  const other = props.claims.filter(function (claim) { return claim.status !== "verified_waiting_staff" && claim.status !== "approved"; });
  return <div className="staff-page">
    <div className="staff-heading"><div><p className="eyebrow">HUMAN CHECKPOINT</p><h1>Staff review desk</h1><p>Evidence can suggest a match. Only a staff decision can approve a claim or record a return.</p></div><div className="staff-shield"><ShieldCheck size={28} /><span>Approval required</span></div></div>
    <div className="staff-warning"><ShieldCheck size={17} /><span><b>Local demo controls.</b> This preview does not authenticate staff accounts. A production campus needs staff sign-in, roles, and audited permissions.</span></div>
    <div className="staff-stats"><div><span>Needs review</span><b>{waiting.length}</b></div><div><span>Ready for handover</span><b>{approved.length}</b></div><div><span>Recorded history</span><b>{other.filter(function (item) { return item.status === "handover_recorded"; }).length}</b></div></div>
    <section className="panel staff-list">
      <div className="staff-list-head"><div><h2>Claim queue</h2><p>Private evidence is never shown in this queue.</p></div><span className="queue-counter">{waiting.length} waiting</span></div>
      {!props.claims.length ? <div className="staff-empty"><div className="staff-empty-icon"><ShieldCheck size={23} /></div><h3>No claims to review</h3><p>When a claimant shares a private detail, the ownership reviewer will place the result here for staff approval.</p></div> :
        <div className="claim-list">{props.claims.map(function (claim, index) {
          return <div className="claim-row" key={claim.claim_token}>
            <div className="claim-symbol"><Fingerprint size={18} /></div>
            <div className="claim-info"><div><span className="claim-category">{claim.category}</span><StatusBadge status={claim.status} /></div><p><MapPin size={13} />{claim.location}<span className="small-separator">·</span>{timeLabel(claim.created_at)}</p><small>Claim reference is kept internal · no owner information collected</small></div>
            <div className="claim-actions">
              {claim.status === "verified_waiting_staff" && <><button className="button button-outline button-small" disabled={props.busy} onClick={function () { props.onAction(claim.claim_token, "reject"); }}>Keep in custody</button><button className="button button-primary button-small" disabled={props.busy} onClick={function () { props.onAction(claim.claim_token, "approve"); }}>Approve claim <ArrowRight size={14} /></button></>}
              {claim.status === "approved" && <button className="button button-primary button-small" disabled={props.busy} onClick={function () { props.onAction(claim.claim_token, "handover"); }}><CheckCheck size={14} />Record handover</button>}
              {claim.status === "handover_recorded" && <span className="handover-note"><CheckCheck size={15} />Returned {timeLabel(claim.handover_at)}</span>}
              {claim.status === "not_verified" && <span className="status-muted">Evidence did not verify</span>}
              {claim.status === "rejected" && <span className="status-muted">Item remains with staff</span>}
            </div>
          </div>;
        })}</div>}
      <div className="handover-rule"><div className="rule-icon"><BookOpen size={17} /></div><div><b>Approval and handover are separate steps</b><p>Approving a claim does not release an item. Staff record an in-person handover only after checking the claimant.</p></div></div>
    </section>
    <div className="history-note"><Clock3 size={15} />Every staff decision is appended to the run trace with its status and timestamp.</div>
  </div>;
}

function StatusBadge(props) {
  return <span className={"status-badge status-" + props.status}>{titleCase(props.status)}</span>;
}

export default App;
