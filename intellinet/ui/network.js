  const icons={
    topology:'<rect x="9" y="3" width="6" height="5" rx="1"/><path d="M12 8v4H5v4m7-4h7v4"/><rect x="2" y="16" width="6" height="5" rx="1"/><rect x="16" y="16" width="6" height="5" rx="1"/>',
    arrow:'<path d="M4 12h16m-7-7 7 7-7 7"/>',
    back:'<path d="M20 12H4m7-7-7 7 7 7"/>',
    next:'<path d="m9 6 6 6-6 6"/>',
    tick:'<path d="m5 12 4.5 4.5L19 7"/>',
    ok:'<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
    help:'<path d="M4 11h3l3-7 4 16 3-9h3"/>',
    down:'<path d="m3 3 18 18M9 15H7a4 4 0 1 1 0-8h.5m7.5 0h2a4 4 0 0 1 4 4 4 4 0 0 1-1.5 3M9 11h2m5 4h-1"/>',
    wire:'<path d="M9 16H7a4 4 0 0 1 0-8h2m6 0h2a4 4 0 0 1 0 8h-2m-7-4h8"/>',
    meter:'<path d="M3 17a10 10 0 1 1 18 0H3ZM12 14l5-6"/><circle cx="12" cy="14" r="1.2"/>',
    cpu:'<rect x="5" y="5" width="14" height="14" rx="2"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3M9 9h6v6H9z"/>',
    loss:'<path d="M3 7h17l-4-4M21 17H4l4 4m4-11v4"/>',
    chart:'<path d="M4 20V10m6 10V4m6 16v-8m5 8H2"/>',
    lab:'<path d="M9 3h6m-5 0v7l-6 9q-1.2 2 2 2h12q3 0 2-2l-6-9V3M7 14h10"/>',
    log:'<path d="M6 4h12q2 0 2 2v14H6q-2 0-2-2V6q0-2 2-2ZM8 9h8m-8 4h8m-8 4h4"/>',
    queue:'<path d="M4 6h16m-16 6h16m-16 6h16"/>',
    play:'<path d="M6 4q0-1 1-.5l13 8q1 .5 0 1l-13 8q-1 .5-1-.5Z"/>',
    pause:'<circle cx="12" cy="12" r="9"/><path d="M10 9v6m4-6v6"/>',
    replay:'<path d="M3 10A9 9 0 1 1 6.5 19M3 4v6h6"/><path d="m11 9 4 3-4 3Z"/>',
    guard:'<path d="M12 2 4 5v6c0 5 4 9 8 11 4-2 8-6 8-11V5ZM8.5 12l2.5 2.5 5-5"/>',
    risk:'<path d="M12 3 2 20h20ZM12 9v4m0 3v.3"/>',
    time:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l4 2"/>',
    alert:'<circle cx="12" cy="12" r="9"/><path d="M12 7v6m0 3v.1"/>',
    restore:'<path d="M4 5v6h6M4 11a8 8 0 1 1 3 8"/>',
    sim:'<path d="m13 2-9 12h7l-1 8 10-12h-8l1-8Z"/>',
    x:'<path d="m6 6 12 12M6 18 18 6"/>',
    external:'<path d="M5 19 18 6M6 6h12v12"/>',
    shield:'<path d="M12 2 4 5v6c0 5 4 9 8 11 4-2 8-6 8-11V5ZM12 7v5m0 3v.1"/>',
    box:'<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.4m-.4 9h.4"/>'
  };
  function ico(key) {
    return '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+icons[key]+'</svg>';
  }
  const symbol='<span class="symbol"><svg width="23" height="23" viewBox="0 0 26 26" fill="none" aria-hidden="true"><path d="M5 19V7l16 12V7" stroke="currentColor" stroke-width="2.8" stroke-linejoin="round"/><g fill="currentColor"><circle cx="5" cy="19" r="2.6"/><circle cx="5" cy="7" r="2.6"/><circle cx="21" cy="19" r="2.6"/><circle cx="21" cy="7" r="2.6"/></g></svg></span>';
  function rack(large,selected) {
    const w=large?129:103;
    let ports='';
    for(let k=0;k<(large?16:12);k++) {
      const x=8+6*k+Math.floor(k/4)*3;
      ports+='<rect x="'+x+'" y="17" width="4.7" height="5.8" rx=".7" fill="var(--slot)"/><path d="M'+(x+.85)+' 21.5h3" stroke="'+(k%5===2?'var(--front)':'currentColor')+'" stroke-width="1.2"/>';
    }
    return '<svg class="box" viewBox="0 0 '+w+' 30" aria-hidden="true"><path d="M2 13 12 3h'+(w-24)+'l10 10v12H2Z" stroke="'+(selected?'currentColor':'var(--steel)')+'" stroke-width="1.25" fill="var(--front)" stroke-linejoin="round"/><path d="M3 12 12 3h'+(w-24)+'l9 9Z" fill="'+(selected?'color-mix(in srgb,currentColor 48%,var(--deck))':'var(--steel)')+'"/><path d="M19 6h15m-17 2h15m-17 2h15" opacity=".44" stroke="var(--deck)"/><rect x="2" y="13" width="'+(w-4)+'" height="13" rx="2" fill="var(--deck)" stroke="'+(selected?'currentColor':'var(--steel)')+'" stroke-width="1.3"/>'+ports+'<circle cx="'+(w-9)+'" cy="19.7" r="2.4" fill="currentColor"/></svg>';
  }

// Database text can include device descriptions or model output. Only static
// icons and templates are trusted markup. Escape all variable text at the edge.
function esc(value) {
  const chars = {"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"};
  return String(value ?? "—").replace(/[&<>"']/g, ch => chars[ch]);
}
function action(id, title, icon="", style="") {
  return `<button class="action ${style}" data-act="${id}">${icon ? ico(icon) : ""}${esc(title)}</button>`;
}
function link(id, title) {
  return `<button class="text-link" data-act="${id}">${esc(title)}${ico("next")}</button>`;
}
function pair(key, html) {
  return `<div class="split"><span class="sub">${esc(key)}</span>${html}</div>`;
}
function mono(text) {return `<span class="mono">${esc(text)}</span>`;}
function ref(t) {return "INC-"+String(t.id).padStart(3,"0");}
function state(t) {
  const known = {
    AWAITING_APPROVAL: ["wait","time","Needs approval"],
    ESCALATED: ["fail","external","Escalated"],
    VERIFYING: ["verify","help","Verifying"],
    RESOLVED: ["done","ok","Resolved"],
    ROLLED_BACK: ["fail","restore","Rolled back"],
    ALERTED: ["wait","alert","Alerted"]
  };
  return known[t.status] || ["verify","time",t.status.replaceAll("_"," ").toLowerCase()];
}
function tag(t) {
  const [color,icon,label] = state(t);
  return `<span class="tag s-${color}">${ico(icon)}${esc(label)}</span>`;
}
function risk(t) {
  const high=t.risk==="High";
  return `<span class="risk ${high?"warn":"sub"}">${ico(high?"shield":"guard")}${esc(t.risk)}</span>`;
}
function reading(d, value) {
  if(value == null) return "—";
  if(d.binary) return value ? "Up":"Down";
  return Number(value.toFixed(value < 10 ? 2 : 1))+"%";
}
function label(t) {
  return `<span class="item-name">${ico(t.kind)}${esc(t.name)}</span>`;
}

function header(data) {
  const tabs=[["home","Network","topology"],["replay","Replay","play"],["benchmark","Benchmark","chart"],["audit","Audit log","log"]];
  const nav=tabs.map(([id,name,icon])=>`<button data-act="${id}" aria-pressed="${data.page===id}">${ico(icon)}${name}</button>`).join("");
  return `<header class="menu"><span class="brand">${symbol}Intelli-Net</span>
    <nav class="navs" aria-label="Main">${nav}</nav>
    <span class="sim">${ico(data.sim?"lab":"guard")}${esc(data.target)}</span></header>`;
}
function heading(data, title) {
  const controls = data.page==="home" ?
    (data.sim ? action("faults","Simulate fault","sim","main") : action("refresh","Refresh","replay")) :
    action("home","Network","back");
  return `<div class="headline"><div><h1>${esc(title)}</h1>
    <div class="modes"><span><i class="dot ${data.ready?"good":"warn"}"></i>${data.ready?"Engine ready":"Check services"}</span>
    <span class="loop">${esc(data.mode)}</span><span class="mode-rules">${esc(data.diagnosis)}</span></div>
    </div>${controls}</div>`;
}

function topology(data) {
  const {devices,device}=data;
  if (!data.sim) {
    return `<section class="panel inventory"><h2>Managed devices</h2>
      ${devices.map((n,i)=>`<button class="case-choice" data-act="node-${i}" aria-pressed="${device===i}">
      <strong>${esc(n.name)}</strong><span class="sub">${esc(n.reach)} · CPU ${esc(n.cpu)}%</span></button>`).join("") || '<p class="sub">Waiting for the first service poll.</p>'}</section>`;
  }
  const switches=devices.slice(0,4),dist=devices[4];
  const up=switches.filter(n=>["Link up","Congested"].includes(n.state)).length;
  let wires="",nodes="";
  switches.forEach((n,i)=>{
    const left=12.5+25*i, start=44+4*i, turn=i===0||i===3?35:49, dir=i<2?-1:1;
    const down=n.state==="Link down", unknown=n.state==="Unknown";
    const hue=down?"var(--down)":unknown?"var(--ink2)":n.state==="Congested"?"var(--over)":"var(--live)";
    const path=`M${start} 0 V${turn-9} Q${start} ${turn} ${start+dir*3.3} ${turn} H${left-dir*3.3} Q${left} ${turn} ${left} ${turn+9} V100`;
    wires+=`<g style="color:${hue}"><path class="lay" d="${path}"/><path class="edge ${down||unknown?"broken":""}" d="${path}"/></g>`;
    if(down) nodes+=`<span class="wire-alert" style="left:${left}%;color:${hue}">${ico("down")}</span>`;
    nodes+=`<button class="node" style="left:${left}%;color:${hue}" data-act="node-${i}" aria-pressed="${device===i}">
       ${rack(false,device===i)}<span class="n-name">${esc(n.name)}</span><span class="n-state"><b class="dot"></b>${esc(n.state)}</span></button>`;
  });
  const n=devices[device];
  const caption=n?.peer ? `${esc(n.name)} Gi1/0/1 &nbsp; ↔ &nbsp; DIST1 ${esc(n.peer)}` : "DIST1 · Distribution switch";
  return `<figure class="network" aria-label="Campus uplinks">
    <div class="split map-title"><h2>Campus topology</h2><span class="sub">${up} of 4 uplinks up</span></div>
    <div class="plot-net"><svg class="wires" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${wires}</svg>
    <button class="node dist" data-act="node-4" style="color:var(--${dist.reach==="REACHABLE"?"live":"ink2"})" aria-pressed="${device===4}">
    <span class="n-name">DIST1</span>${rack(true,device===4)}</button>${nodes}</div>
    <figcaption class="map-foot">${ico("wire")}${caption}</figcaption></figure>`;
}
function list(data) {
  const {tickets,selected}=data;
  const count=tickets.filter(t=>t.verified).length;
  const rows=tickets.map(t=>`<button class="ticket" data-act="case-${t.id}" aria-pressed="${selected===t.id}">
    <span class="ref mono">${ref(t)}</span>${label(t)}<span class="device mono">${esc(t.dev)} <span class="port">${esc(t.port)}</span></span>
    <span class="risk-col">${risk(t)}</span><span class="status">${tag(t)}</span>${ico("next")}</button>`).join("");
  return `<section class="panel ticket-list"><div class="split panel-title">
    <div class="row"><h2>Incidents</h2><span class="qty">${tickets.length}</span></div>
    <span class="sub">${count} verified ${count===1?"fix":"fixes"}</span></div>
    <div class="ticket head"><span class="ref">ID</span><span>Fault</span><span>Device</span><span class="risk-col">Fix risk</span><span>Status</span><span></span></div>
    ${rows || '<p class="empty sub">No incidents recorded yet.</p>'}</section>`;
}
function controls(data,t) {
  if (t.status==="AWAITING_APPROVAL" && data.detail.approval==="PENDING") {
    return data.canApprove ? action("approve","Approve fix","tick","main")+action("reject","Reject")
      : '<span class="sub">Operator sign-in required in the sidebar</span>';
  }
  if (t.status==="ESCALATED" && data.sim && data.canApprove) {
    return action("resolve_escalation","Resolve escalation","tick","main");
  }
  if (t.status==="VERIFYING" && data.embedded) return action("verify","Run verification","help","main");
  if (!data.embedded && ["VERIFYING","AWAITING_APPROVAL"].includes(t.status)) return action("refresh","Refresh","replay");
  return "";
}
function outcome(t,d) {
  if (d.rollback!==null) return d.rollback?"Rollback verified":"Rollback unconfirmed";
  if (d.approval==="REJECTED") return "Change rejected";
  if (d.approval==="EXPIRED") return "Approval expired";
  if (t.verified) return ({cpu:"CPU recovered",down:t.name==="Uplink down"?"Uplink restored":"Port restored",loss:"Packet loss cleared",meter:"Congestion cleared"})[t.kind] || "Recovery verified";
  return state(t)[2];
}
function inspector(data,t) {
  const n=data.devices[data.device],d=data.detail;
  if (!t) {
    const pct=v=>v==null?"—":v+"%";
    return `<section class="panel inspector"><span class="mini">Device overview</span><div>
      <h2>${esc(n?.name || "Awaiting telemetry")}</h2>
      <p class="desc">${esc(n?.reach || "Refresh after the engine polls.")}</p></div>
      <div class="details">${pair("Health",mono(n?.health==null?"—":n.health+" / 100"))}
      ${pair("CPU utilization",mono(pct(n?.cpu)))}${pair("Memory usage",mono(pct(n?.memory)))}</div>
      <div class="commands">${action("telemetry","View telemetry","chart")}</div></section>`;
  }
  let title=outcome(t,d),text=d.outcome||d.cause;
  let lines=pair(d.measure,mono(reading(d,d.before)+(d.after!=null?" → "+reading(d,d.after):"")));
  const buttons=controls(data,t);
  if(t.status==="AWAITING_APPROVAL") {
    const trunk=t.name==="Uplink down"&&d.plan==="PB_INTF_NO_SHUT"&&n?.peer;
    title=trunk?"Restore "+t.dev+" uplink":t.dev+" · "+t.name;
    text=trunk?"This trunk connects "+t.dev+" to DIST1. Re-enabling the port requires operator approval.":d.cause+" "+d.riskReason;
    if(d.admin==="DOWN") lines=pair("Port state",mono("Admin down"));
    lines+=pair("Change risk",risk(t));
  } else if(t.status==="VERIFYING") {
    title="Verifying the change";
    text=data.embedded?"Run a fresh poll to verify recovery. Virtual time will advance for all switches.":"Waiting for a fresh poll from the service engine.";
    lines+=pair("Backup",mono(d.backup?d.backup.slice(0,12)+"…":"Not recorded"));
  } else if(d.rollback!==null) {
    lines+=pair("Rollback",`<strong class="${d.rollback?"good":"bad"}">${d.rollback?"Hash matched":"Review required"}</strong>`);
  } else if(t.verified) lines+=pair("Verification",'<strong class="good">Passed</strong>');
  else lines+=pair("Change risk",risk(t));
  return `<section class="panel inspector" aria-live="polite">
    <div class="split">${tag(t)}<span class="mono sub">${ref(t)}</span></div>
    <div><h2>${esc(title)}</h2><p class="desc">${esc(text)}</p></div>
    <div class="details">${lines}${pair("Playbook",mono(d.plan || "None"))}</div>
    <div class="commands">${link("evidence","Evidence")}${buttons || action("replay","Recovery replay","play")}</div></section>`;
}

// Scale both axes from the incident's own sample window. A configuration
// rollback never substitutes for a measured recovery.
function chart(d, stage, virtual) {
  const {series,binary,limit}=d;
  const samples=series.filter(p=>p[2]<=stage);
  const end=series.at(-1)?.[0] || 1;
  const max=Math.max(...series.map(p=>p[1]), limit||0);
  const top=binary ? 1 : d.measure==="CPU utilization"?100:max>10?Math.ceil(max/10)*10:Math.max(2,Math.ceil(max/2)*2);
  const y=v=>100-100*v/top;
  const x=t=>100*t/end;
  const ticks=binary?["Down","Up"]:["0%",top/2+"%",top+"%"];
  const grid=ticks.map((v,i)=>`<div class="guide" style="bottom:${i*100/(ticks.length-1)}%"><span class="yt">${v}</span></div>`).join("");
  const threshold=limit!=null?`<div class="limit" style="bottom:${100*limit/top}%"><span>${limit}% trigger</span></div>`:"";
  const times=[...new Set(series.map(p=>p[0]))];
  let prev=-100;
  const labels=times.map((t,i)=>{
    const pos=x(t),last=i===times.length-1;
    if(!last && (pos-prev<18 || pos>82)) return "";
    prev=pos;
    return `<span class="xt" style="left:${pos}%;${last?'transform:translateX(-75%)':''}">${+t.toFixed(1)}s</span>`;
  }).join("");
  const path=samples.map(([t,v],i)=> (binary&&i?`${x(t)},${y(samples[i-1][1])} `:"")+`${x(t)},${y(v)}`).join(" ");
  const dots=samples.map(([t,v],i)=>{
    const here=i===samples.length-1;
    return `<i class="pt ${here?"here":""} ${here && d.passed && stage===4?"last":""}" style="top:${y(v)}%;left:${x(t)}%" title="${t}s · ${reading(d,v)}"></i>`;
  }).join("");
  const graph=samples.length?`<div class="trace" role="img" aria-label="${esc(d.measure)} by elapsed time">
    ${grid}${threshold}
    <svg class="g" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--graph)" stop-opacity=".25"/><stop offset="1" stop-color="var(--graph)" stop-opacity=".02"/></linearGradient></defs>
    <polygon points="${x(samples[0][0])},100 ${path} ${x(samples.at(-1)[0])},100" fill="url(#area)"/>
    <polyline points="${path}" fill="none" stroke="var(--graph)" vector-effect="non-scaling-stroke" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
    ${dots}${labels}</div>`:'<p class="sub">No measurements recorded for this stage.</p>';
  return `<figure class="readings"><div class="split"><h2>${esc(d.measure)}</h2><span class="sub">${virtual?"Virtual":"Elapsed"} time</span></div>
    <div class="peak">${reading(d,d.before)}${stage===4 && d.after!=null?ico("arrow")+`<span class="${d.passed?"good":"bad"}">${reading(d,d.after)}</span>`:""}</div>${graph}</figure>`;
}
function replay(data,t,step) {
  if(!t) return '<div class="panel empty">Select a recorded incident to replay.</div>';
  const d=data.detail;
  const events=[
    ["Detect",t.name,`${d.measure} · ${reading(d,d.before)}`,"Observed on",t.dev+" · "+t.port],
    ["Diagnose",d.category,d.cause,"Selected playbook",d.plan],
    ["Decide",d.approval ? "Approval "+d.approval.toLowerCase() : t.risk+" risk",d.riskReason||"No automatic change selected.",d.actor?"Operator":"Playbook",d.actor||d.plan],
    ["Apply",d.applied?"Playbook applied":"Change pending",d.plan,"Backup SHA-256",d.backup?d.backup.slice(0,20)+"…":"Not recorded"],
    ["Verify",outcome(t,d),d.outcome||"Awaiting the next observation.",t.verified?"Resolution time":"Outcome",t.verified && d.duration!=null? +d.duration.toFixed(1)+" s · verified":state(t)[2]]
  ];
  const verification=d.passed!=null;
  const last=verification?4:d.applied||d.backup?3:d.plan||d.riskReason||d.approval?2:d.category!=="Diagnosis pending"?1:0;
  const current=Math.min(step,last);
  const [title,summary,info,field,value]=events[current];
  const chapters=events.map(([name],i)=>`<button class="chapter" data-act="step-${i}" aria-pressed="${current===i}" ${i>last?"disabled":""}>
    <span class="step-n ${i<current?"past":""}">${i<current?ico("tick"):i+1}</span>${name}</button>`).join("");
  const choices=data.tickets.slice(0,4);
  if(!choices.includes(t)) choices[3]=t;
  const chips=choices.map(c=>`<button class="case-choice" data-act="case-${c.id}" aria-pressed="${t===c}">
    <span class="split row"><span class="sub mono">${esc(c.dev)} · ${ref(c)}</span>${tag(c)}</span>${label(c)}</button>`).join("");
  const buttons=current<last?action("step-"+(current+1),"Next event","arrow","main"):controls(data,t)||action("step-0","From start","replay");
  return `<div class="replay-list">${chips}</div><div class="panel replay-panel"><div class="player">${chapters}</div>
    <div class="chart-layout">${chart(d,current,data.embedded)}<div class="run-detail" aria-live="polite">
    <div class="split"><span class="mini">${title}</span>${current===last?tag(t):""}</div>
    <h2>${esc(summary)}</h2><p>${esc(info)}</p><div class="fact"><span class="sub">${esc(field)}</span>${mono(value)}</div>
    ${link("evidence","View evidence")}</div></div>
    <div class="player-foot"><span class="sub">${ico("time")}Event ${current+1} of ${last+1} · ${esc(t.dev)}</span>
    <div class="commands">${buttons}</div></div></div>`;
}

function simulator(data) {
  const devices=data.devices.map((d,i)=>`<option value="${i}" ${i===data.device?"selected":""}>${esc(d.name)}</option>`).join("");
  const presets=data.presets.map((p,i)=>`<option value="${i}">${esc(p)}</option>`).join("");
  return `<div class="panel simulate"><h2>Campus switch scenarios</h2>
    <div class="sim-options">
      <label>Target switch<select id="device">${devices}</select></label>
      <label>Fault scenario<select id="preset">${presets}</select></label>
    </div>
    ${data.embedded?'<label class="row"><input id="pause" type="checkbox" checked> Pause before verification</label>':""}
    <div class="split"><span class="sub">Simulation only · No physical devices</span>${action("inject","Inject fault","sim","main")}</div>
  </div>`;
}

let busyTimer=null, pollTimer=null;
function clearTimers() {
  if(busyTimer) {clearTimeout(busyTimer); busyTimer=null;}
  if(pollTimer) {clearTimeout(pollTimer); pollTimer=null;}
}

export default function({parentElement,data,setTriggerValue}) {
  clearTimers();
  const root=parentElement.querySelector(".in-app");
  const {page,tickets,selected}=data;
  const t=tickets.find(c=>c.id===selected);
  const titles={home:"Network overview", replay:"Recovery replay", faults:"Simulate fault",
    audit:"Audit log", benchmark:"Benchmark", evidence:"Incident evidence", telemetry:"Device telemetry"};
  root.classList.toggle("replay-app",page==="replay");
  const body=page==="home" ? `<div class="workspace">${topology(data)}${inspector(data,t)}</div>${list(data)}`
    :page==="replay"?`<div id="player">${replay(data,t,4)}</div>`
    :page==="faults"?simulator(data)
    :page==="benchmark"?benchmark(data.comparison)
    :page==="audit"?audit(data,t)
    :page==="evidence"?evidence(data,t):"";
  const foot=`<footer class="foot">
    <span class="row">${ico(data.sim?"lab":"guard")}${data.sim?"Simulated data · No physical devices":esc(data.target)} · ${data.embedded?"Virtual time":"Service mode"}</span>
    <div class="row">${link("telemetry","Telemetry")} ${!data.embedded?link("refresh","Refresh"):""}</div></footer>`;
  root.innerHTML=`<div class="shell">${header(data)}<main class="body">${heading(data,titles[page])}${body}${body?foot:""}</main></div>`;
  root.removeAttribute("aria-busy");

  function sendEvent(request) {
    clearTimers();
    root.setAttribute("aria-busy","true");
    busyTimer=setTimeout(()=>root.removeAttribute("aria-busy"), 2000);
    setTriggerValue("event",request);
  }

  root.onclick=event=>{
    const btn=event.target.closest("button[data-act]");
    if(!btn || btn.disabled || root.hasAttribute("aria-busy")) return;
    const action=btn.dataset.act;
    if(action.startsWith("step-")) {
      root.querySelector("#player").innerHTML=replay(data,t,Number(action.slice(5)));
      if(!event.detail)root.querySelector('[data-act="'+action+'"]').focus();
      return;
    }
    if(action===page && action!=="refresh") return;
    const request={action,id:selected};
    if(action==="inject") {
      request.device=Number(root.querySelector("#device").value);
      request.preset=Number(root.querySelector("#preset").value);
      request.pause=!!root.querySelector("#pause")?.checked;
    }
    sendEvent(request);
  };

  if(!data.embedded && page!=="faults" && page!=="replay") {
    pollTimer=setTimeout(()=>{
      if(!document.hidden && !root.hasAttribute("aria-busy")) {
        sendEvent({action:"refresh",id:selected});
      }
    }, 4000);
  }

  return ()=>{clearTimers(); root.onclick=null;};
}

function benchmark(rows) {
  if(!rows.length) return '<div class="panel empty">No trials recorded. Run the 12-scenario benchmark from the sidebar.</div>';
  const name=r=>r.mode==="baseline"?"Monitoring only":"Closed loop";
  const blocks=rows.map(r=>{
    const ratio=100*r.detected/r.trials;
    const cells=Array.from({length:r.trials},(_,i)=>`<span class="${i<r.detected?"hit":""}"></span>`).join("");
    return `<section class="compare"><h3>${name(r)}</h3><div class="big">${r.detected} <em>/ ${r.trials} detected</em></div>
      <div class="squares" aria-hidden="true">${cells}</div><span class="sub">${+ratio.toFixed(1)}% coverage</span></section>`;
  }).join("");
  const fields=[["Mean detection","detection"],["Unattended repairs","unattended"],["Approved repairs","approved"],["Verified rollbacks","restored"],["Mean time to resolve","resolution"]];
  const table=fields.map(([label,key])=>{
    const seconds=["detection","resolution"].includes(key);
    return `<tr><td>${label}</td>${rows.map(row=>`<td>${esc(row[key])}${seconds&&row[key]!=null?" s":""}</td>`).join("")}</tr>`;
  }).join("");
  return `<section class="panel drill"><div><h2>Fault detection</h2><p>Simulated scenarios · Latest benchmark</p></div>
    <div class="bench">${blocks}</div><table class="stat-table"><thead><tr><th>Measure</th>${rows.map(r=>"<th>"+name(r)+"</th>").join("")}</tr></thead>
    <tbody>${table}</tbody></table><p>Virtual time assumes 480 seconds for manual closure and 15 seconds for scripted approval. Detection averages cover detected trials. Resolution averages cover resolved trials.</p></section>`;
}
function context(t) {
  return `<div class="split"><div class="row"><span class="sub mono">${ref(t)}</span><h2>${esc(t.dev)} · ${esc(t.name)}</h2></div>${tag(t)}</div>`;
}
function audit(data,t) {
  if(!t)return "";
  const names={detect:"help",evidence:"log",diagnose:"queue",risk_gate:"shield",backup:"box",remediate:"sim",verify:"ok",rollback:"restore",escalate:"external"};
  const items=data.timeline.map(e=>{
    const label=e.action.replaceAll("_"," ");
    return `<li><span class="mini-icon ${e.ok?"good":"bad"}">${ico(e.ok?(names[e.stage]||"tick"):"alert")}</span>
      <div><div class="event-title">${esc(label.charAt(0).toUpperCase()+label.slice(1))}</div>
      <span class="sub">${esc(e.actor)} · ${esc(e.stage.replaceAll("_"," "))} · ${e.ok?"OK":"Review"}</span></div>
      <time>+${esc(e.elapsed)}s</time></li>`;
  }).join("");
  return `<section class="panel drill">${context(t)}<ol class="story">${items||'<li>No recorded events</li>'}</ol></section>`;
}
function evidence(data,t) {
  if(!t) return "";
  const d=data.detail;
  const approval=d.approval ? [d.approval,d.actor].filter(Boolean).join(" · ") : t.risk==="Low"?"Not required":"—";
  const summary=(key,value)=>pair(key,`<span class="long mono">${esc(value)}</span>`);
  return `<section class="panel drill">${context(t)}
    <div><h3>${esc(d.category)}</h3><p>${esc(d.cause)}</p></div>
    <div class="details">${summary("Target",t.dev+" · "+t.port)}
    ${summary("Detection",d.measure+" · "+reading(d,d.before))}
    ${pair("Change risk",risk(t))}${d.riskReason?summary("Decision basis",d.riskReason):""}
    ${summary("Playbook",d.plan)}${summary("Approval",approval)}
    ${summary("Backup SHA-256",d.backup||"No backup recorded")}
    ${d.passed!==null?summary("Verification",d.passed?"Passed":"Failed"):""}
    ${d.rollback!==null?summary("Rollback",d.rollback?"Hash matched":"Unconfirmed"):""}
    </div>${d.outcome?"<p>"+esc(d.outcome)+"</p>":""}
    <div class="commands">${link("audit","Response timeline")}${action("replay","Replay","play")}${controls(data,t)}</div></section>`;
}
