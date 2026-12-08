"use strict";
const $=id=>document.getElementById(id);
const E=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined&&text!==null)n.textContent=String(text);if(cls)n.className=cls;return n};
const put=(node,...children)=>{node.replaceChildren(...children);return node};
const pill=(t,k="neutral")=>E("span",t,"pill "+k);
const box=(...kids)=>{const n=E("div",null,"result-box");n.append(...kids);return n};
const list=(items)=>{const n=E("ul");for(const item of items)n.append(E("li",item));return n};
const pretty=s=>String(s).replaceAll("_"," ").replaceAll("-"," ").toLowerCase().replace(/^./,x=>x.toUpperCase());
const status=s=>pill(pretty(s),["RECORDED_LOCAL_FIT","PASS","HEALTHY","complete"].includes(s)?"good":s==="PARTIAL_MATCH"?"neutral":"hold");
const token=document.querySelector('meta[name="studio-token"]').content;
const names={overview:"Overview",mission:"Mission control",plan:"Engineering desk",apps:"Applications",capabilities:"AWS capabilities",diagnostics:"Diagnostics",build:"Build candidate",activity:"Activity"};
let snapshot=null,selected=new Set(),history=[],busy=false,page="overview",serviceOffset=0,serviceQuery="",lastResult=null;
function error(message){$("error").hidden=!message;$("error").textContent=message||""}
function navigate(id){if(!names[id]||!snapshot)return;page=id;document.querySelectorAll(".page").forEach(n=>n.hidden=n.id!==id);document.querySelectorAll("[data-page]").forEach(n=>{if(n.dataset.page===id)n.setAttribute("aria-current","page");else n.removeAttribute("aria-current")});$("crumb").textContent=names[id];$("main").focus({preventScroll:true});window.scrollTo(0,0);if(id==="capabilities"&&!$("services").children.length)discover(0);if(id==="activity")renderHistory();if(id==="mission")renderMission()}
document.querySelectorAll("[data-page],[data-go]").forEach(n=>n.addEventListener("click",()=>navigate(n.dataset.page||n.dataset.go)));
async function action(name,args,button,fromMission=false){
 if(missionRunning&&!fromMission){error("Pause the mission before running another action.");return null}
 if(busy){error("A local action is already running.");return null}
 busy=true;error("");if(button)button.disabled=true;
 $("announcement").textContent="Running "+pretty(name)+" locally.";
 try{
  const res=await fetch("/api/action",{method:"POST",headers:{"Content-Type":"application/json","X-Studio-Token":token},body:JSON.stringify({action:name,args})});
  const data=await res.json();if(!res.ok)throw Error(data.error||"Action failed");
  history.unshift(data);if(history.length>50)history.pop();lastResult=data;$("activity-count").textContent=history.length;$("export").disabled=false;renderRoles();renderHistory();$("announcement").textContent=pretty(name)+" completed";return data.result;
 }catch(e){error(e.message);return null}finally{busy=false;if(button)button.disabled=false;if(snapshot)renderMission()}
}
const roles=[["AR","Architecture","Requirements and recipe selection"],["EV","Evidence","Archived application assertions"],["QA","QA","Historical fault review"],["BU","Build","Source package validation"],["RG","Release gate","Execution and production parity"]];
function renderRoles(){const events=history.flatMap(x=>x.activity);const rows=roles.map(([icon,role,description])=>{const r=E("div",null,"role-row"),g=E("div",null,"grow"),latest=events.find(x=>x.role===role);g.append(E("strong",role),E("small",latest?latest.label:description));r.append(E("span",icon,"role-icon"),g,latest?status(latest.status):pill(role==="Release gate"?"Hold":"Ready",role==="Release gate"?"hold":"neutral"));return r});put($("roles"),...rows)}
function renderHistory(){const groups=history.map(h=>{const g=E("div",null,"event-group");g.append(E("div",pretty(h.action)+" · "+h.at,"event-title"));for(const e of h.activity){const row=E("div",null,"event"),desc=E("div",null,"grow");desc.append(E("strong",e.role),E("small",e.label));row.append(E("span",e.role.slice(0,2).toUpperCase(),"role-icon"),desc,status(e.status),E("span",e.durationMs+" ms","duration"));g.append(row)}return g});put($("activity-list"),...(groups.length?groups:[E("div","No actions have been run in this session.","empty")]))}
function appCard(a){const n=E("article",null,"app-card");const header=E("div",null,"panel-head");header.append(E("span",a.domain,"eyebrow"),pill("Recorded","good"));const chips=E("div",null,"chips");for(const s of a.services)chips.append(E("span",s,"chip"));const bottom=E("div",null,"card-bottom"),b=E("button","Review evidence →","link");b.addEventListener("click",()=>reviewApp(a.id,b));bottom.append(E("span",a.positiveAssertions+" assertions · "+a.cleanupChecks+" cleanup checks","fine"),b);n.append(header,E("h3",a.title),chips,E("p",a.limits),bottom);return n}
async function reviewApp(id,button){navigate("apps");const r=await action("evidence",{application_id:id},button);if(!r)return;const detail=$("app-detail");detail.hidden=false;const claims=Object.entries(r.claimEvidence).map(([key,v])=>box(E("h3",pretty(key)),E("pre",JSON.stringify(v,null,2))));const b=E("button","Assess this application","btn primary");b.addEventListener("click",()=>{navigate("plan");$("mode").value="business";setMode();$("application").value=id;setApplication()});put(detail,E("h2",r.title),E("p",r.limits,"note"),E("div",r.report,"hash"),E("div","SHA-256 "+r.reportSha256,"hash"),E("h3","Recorded assertions"),...claims,b);detail.scrollIntoView({block:"start"})}
function overview(){const s=snapshot.summary;const metrics=[["Modeled services",s.modeledServices,"SDK model inventory, not parity"],["Observed API responses",s.operationsWithResponse,"Distinct primary operation pairs"],["Recorded workloads",s.recordedWorkloads,"Scoped integration scenarios"],["Business profiles",snapshot.portfolio.applications.length,"Reverified application evidence"]];put($("metrics"),...metrics.map(([label,v,detail])=>{const m=E("article",null,"metric");m.append(E("div",label,"fine"),E("div",v,"value"),E("div",detail,"fine"));return m}));const stages=[["Architecture","Match mandatory requirements.","Available"],["Application design","Review business application evidence.","Available"],["Evidence & QA","Inspect recorded failure decisions.","Available"],["Source candidate","Validate package and infrastructure.","Available"],["Live agents & execution","External agent connection not configured.","Not connected"]];put($("workflow"),...stages.map(([title,detail,state],i)=>{const n=E("div",null,"workflow-row"),g=E("div",null,"grow");g.append(E("strong",title),E("small",detail));n.append(E("span",String(i+1).padStart(2,"0"),"step"),g,pill(state,state==="Available"?"good":"hold"));return n}));put($("overview-apps"),...snapshot.portfolio.applications.slice(0,3).map(appCard));put($("all-apps"),...snapshot.portfolio.applications.map(appCard));renderRoles()}
let mission=null,missionRunning=false,pauseRequested=false;
function missionTask(role,label,action,args){return {role,label,action,args,state:"ready",result:null}}
function setupMission(){
 if(missionRunning||busy){error("Finish or pause the active request first.");return}
 const app=snapshot.portfolio.applications.find(a=>a.id===$("mission-app").value);
 if(!app){error("Choose a reviewed application.");return}
 const target=$("mission-target").value,allowHost=$("mission-host").checked;
 const tasks=[missionTask("Architecture","Assess mandatory business requirements","assess",{requirements:Object.keys(app.claims).join(","),application_id:app.id,target,allow_host:allowHost}),
 missionTask("Evidence","Review exact recorded business assertions","evidence",{application_id:app.id})];
 if(app.id==="order-intake")tasks.push(missionTask("Build","Validate portable order source candidate","candidate",{}));
 if(app.id==="sales-analytics"){const d=snapshot.diagnostics.cases.find(x=>x.evidenceKind==="closed_loop_report_only");if(d)tasks.push(missionTask("QA","Replay recorded analytics failure","diagnose",{run_id:d.run}))}
 mission={title:app.title,app:app.id,target,allowHost,createdAt:new Date().toISOString(),state:"ready",tasks};
 pauseRequested=false;$("mission-output").hidden=true;error("");renderMission()
}
function renderMission(){
 const m=mission,steps=m?.tasks||[],completed=steps.filter(t=>t.state==="complete").length;
 $("mission-title").textContent=m?.title||"No active mission";
 const state=m?.state||"idle";
 const label={idle:"Idle",ready:"Ready",running:"Running",paused:"Paused",hold:"HOLD",complete:"Review complete",error:"HOLD · error"}[state];
 const p=$("mission-state");p.textContent=label;p.className="pill "+(state==="complete"?"good":["hold","error"].includes(state)?"hold":"neutral");
 const progress=E("progress");progress.max=Math.max(1,steps.length);progress.value=completed;progress.setAttribute("aria-label","Mission steps completed");put($("mission-progress"),progress);
 $("mission-summary").textContent=m?completed+" of "+steps.length+" review steps complete · "+(m.target==="production"?"Production review":"Local development")+" · Deployment HOLD":"Choose an application and create a mission.";
 put($("mission-tasks"),...steps.map((t,i)=>{const row=E("div",null,"mission-task"),g=E("div",null,"grow");
 g.append(E("strong",t.role),E("small",t.label));
 const states={ready:"Queued",running:"Running",complete:"Complete",blocked:"HOLD",skipped:"Skipped",error:"Error"};
 row.append(E("span",String(i+1),"step"),g,pill(states[t.state],t.state==="complete"?"good":t.state==="blocked"||t.state==="error"?"hold":"neutral"));
 if(t.result){const b=E("button","Output","link");b.addEventListener("click",()=>showMissionOutput(t));row.append(b)}return row}));
 const available=!!m&&!missionRunning&&!busy&&steps.some(t=>t.state==="ready")&&["ready","paused"].includes(state);
 $("mission-next").disabled=!available;$("mission-all").disabled=!available;
 $("mission-create").disabled=missionRunning||busy;$("mission-pause").disabled=!missionRunning||pauseRequested;
}
function showMissionOutput(t){
 const n=E("div",null,"mission-output"),r=t.result;
 n.append(E("h3",t.label));
 if(r.verdict||r.status)n.append(status(r.verdict||r.status));
 if(r.selectedApplication)n.append(E("p","Selected historical application: "+pretty(r.selectedApplication)));
 if(r.report)n.append(E("div",r.report,"hash"));
 if(r.limits&&typeof r.limits==="string")n.append(E("p",r.limits));
 if(r.claimEvidence)n.append(E("p",Object.keys(r.claimEvidence).length+" requirement bindings reviewed."));
 if(r.nextTests?.length)n.append(box(E("h3","Verification backlog"),list(r.nextTests.map(x=>x.test))));
 if(r.candidates?.[0]?.missing?.length)n.append(box(E("h3","Missing requirements"),list(r.candidates[0].missing.map(pretty))));
 if(r.gate?.required)n.append(box(E("h3","Release requirements"),list(r.gate.required)));
 if(r.decisions)n.append(...r.decisions.map(x=>box(E("h3",pretty(x.stage)),status(x.decision),E("p",x.reason))));
 const details=E("details"),sum=E("summary","Raw response JSON");details.append(sum,E("pre",JSON.stringify(r,null,2)));n.append(details);
 $("mission-output").hidden=false;put($("mission-output-body"),n)
}

async function runMission(all){
 if(!mission||missionRunning||busy||!["ready","paused"].includes(mission.state))return;
 missionRunning=true;pauseRequested=false;mission.state="running";renderMission();
 try{
  while(!pauseRequested){
   const t=mission.tasks.find(t=>t.state==="ready");if(!t){mission.state="complete";break}
   t.state="running";renderMission();
   const result=await action(t.action,t.args,null,true);
   if(!result){t.state="error";mission.state="error";for(const x of mission.tasks)if(x.state==="ready")x.state="skipped";break}
   t.result=result;showMissionOutput(t);
   if(t.action==="assess"&&result.verdict!=="RECORDED_LOCAL_FIT"){
    t.state="blocked";mission.state="hold";for(const x of mission.tasks)if(x.state==="ready")x.state="skipped";break
   }
   t.state="complete";renderMission();
   if(!mission.tasks.some(t=>t.state==="ready")){mission.state="complete";break}
   if(!all||pauseRequested){mission.state="paused";break}
   // Yield briefly to the UI so pause and navigation can be processed.
   await new Promise(resolve=>setTimeout(resolve,150));
  }
  if(mission.state==="running")mission.state="paused";
 }finally{missionRunning=false;pauseRequested=false;renderMission()}
}
$("mission-create").addEventListener("click",setupMission);
$("mission-next").addEventListener("click",()=>runMission(false));
$("mission-all").addEventListener("click",()=>runMission(true));
$("mission-pause").addEventListener("click",()=>{pauseRequested=true;renderMission()});

function setMode(){const business=$("mode").value==="business";$("application").disabled=!business;selected=new Set();$("requirement-filter").value="";if(business)setApplication();else renderRequirements()}
function setApplication(){const a=snapshot.portfolio.applications.find(a=>a.id===$("application").value);selected=new Set(a?Object.keys(a.claims):[]);$("requirement-filter").value="";renderRequirements()}
function renderRequirements(){const business=$("mode").value==="business",reqs=business?snapshot.portfolio.requirements:snapshot.architecture.requirements,q=$("requirement-filter").value.toLowerCase().trim();const entries=Object.entries(reqs).sort(([a],[b])=>Number(selected.has(b))-Number(selected.has(a)));const items=entries.filter(([k,v])=>!q||(k+" "+v).toLowerCase().includes(q)).map(([key,desc])=>{const l=E("label",null,"check-label"),cb=E("input"),text=E("span");cb.type="checkbox";cb.checked=selected.has(key);cb.addEventListener("change",()=>{if(cb.checked&&selected.size>=8){cb.checked=false;error("Choose at most eight requirements.");return}if(cb.checked)selected.add(key);else selected.delete(key);$("selected-count").textContent=selected.size+" selected · 8 maximum";$("assess").disabled=!selected.size});text.append(E("strong",pretty(key)),E("small",desc));l.append(cb,text);return l});put($("requirements"),...(items.length?items:[E("p","No matching requirements.","note")]));$("selected-count").textContent=selected.size+" selected · 8 maximum";$("assess").disabled=!selected.size}
$("mode").addEventListener("change",setMode);$("application").addEventListener("change",setApplication);$("requirement-filter").addEventListener("input",renderRequirements);
$("assess").addEventListener("click",async()=>{const business=$("mode").value==="business",reqs=[...selected].join(","),args={requirements:reqs,allow_host:$("allow-host").checked,target:$("target").value};if(business&&$("application").value)args.application_id=$("application").value;const r=await action(business?"assess":"plan",args,$("assess"));if(!r)return;const out=E("div",null,"result");const selectedName=r.selectedApplication||r.selectedRecipe;out.append(status(r.verdict),E("h3",selectedName?pretty(selectedName):"No approved selection","result-title"),E("p",r.scope));for(const c of (r.candidates||[])){const e=c.evidence||{},row=box(E("h3",c.title||pretty(c.id)),status(c.status),E("p","Matched: "+(c.matched.map(pretty).join(", ")||"none")),E("p","Missing: "+(c.missing.map(pretty).join(", ")||"none")));if(e.limits)row.append(E("p",e.limits));if(e.report)row.append(E("div",e.report,"hash"));if(c.notes)row.append(E("p",c.notes));if(c.blockers?.length)row.append(list(c.blockers.map(b=>b.detail||pretty(b.status))));if(c.nextTests?.length)row.append(E("h3","Next tests"),list(c.nextTests.map(t=>t.test||pretty(t.requirement))));out.append(row)}if(r.nextTests?.length)out.append(box(E("h3","Verification backlog"),list(r.nextTests.map(t=>t.test||pretty(t.requirement)))));out.append(box(pill("HOLD deployment","hold"),E("p","Historical planning does not grant permission to execute or establish production compatibility.")));put($("plan-result"),out);$("plan-result").className=""});
async function discover(offset){const q=$("service-query").value.trim();const r=await action("discover",{query:q,offset,limit:20},$("search"));if(!r)return;serviceOffset=offset;serviceQuery=q;const table=E("table"),head=E("thead"),tr=E("tr");["Service","Modeled operations","Recorded","Responses","Unprobed"].forEach(s=>tr.append(E("th",s)));head.append(tr);const body=E("tbody");for(const s of r.results){const row=E("tr"),first=E("td");first.append(E("strong",s.name),E("small",s.id));row.append(first,...[s.modeledOperations,s.observedOperations,s.operationsWithResponse,s.unprobedOperations].map(v=>E("td",v)));body.append(row)}table.append(head,body);put($("services"),table);const back=E("button","← Previous","btn secondary"),next=E("button","Next →","btn secondary");back.disabled=offset===0;next.disabled=r.nextOffset==null;back.addEventListener("click",()=>{$("service-query").value=serviceQuery;discover(Math.max(0,serviceOffset-20))});next.addEventListener("click",()=>{$("service-query").value=serviceQuery;discover(r.nextOffset)});put($("pages"),back,E("span",r.totalMatches+" matches · "+(r.totalMatches?offset+1:0)+"–"+(offset+r.results.length),"fine"),next)}
$("search").addEventListener("click",()=>discover(0));$("service-query").addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();discover(0)}});
$("review").addEventListener("click",async()=>{const r=await action("diagnose",{run_id:$("diagnostic-run").value},$("review"));if(!r)return;const node=E("div",null,"result");node.append(E("h3","Historical observation review"),E("div",r.report,"hash"),E("div","SHA-256 "+r.reportSha256,"hash"));for(const x of r.decisions||[]){node.append(box(E("h3",pretty(x.stage)),status(x.decision),E("p",x.reason),...(x.recommendation?[E("p","Recommendation: "+pretty(x.recommendation))]:[])))}node.append(box(pill("Advisory only","hold"),E("p","No live repair authority, current health check, signature verification or ledger acceptance.")));put($("diagnostic-result"),node);$("diagnostic-result").className=""});
$("candidate").addEventListener("click",async()=>{const r=await action("candidate",{},$("candidate"));if(!r)return;const node=E("div",null,"result");node.append(status(r.status),E("h3","Portable order intake","result-title"),E("p",r.templateStructure.resources+" infrastructure resources · Source-only package · Dependencies not packaged."));for(const [key,val] of Object.entries(r.files)){node.append(box(E("h3",key),E("div",val,"hash")))}node.append(box(E("h3","Release requirements"),list(r.gate.required)),E("p","Validation recomputed the candidate manifest. No package uploaded or deployment started."));put($("build-result"),node);$("build-result").className=""});
$("export").addEventListener("click",()=>{if(!lastResult)return;const report={schemaVersion:1,scope:"Local Studio handoff, not authority to execute",loadedAt:snapshot.loadedAt,exportedAt:new Date().toISOString(),actions:history,mission:mission};const blob=new Blob([JSON.stringify(report,null,2)],{type:"application/json"}),url=URL.createObjectURL(blob),a=E("a");a.href=url;a.download="studio-handoff.json";document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000)});
async function init(){try{const res=await fetch("/api/snapshot");if(!res.ok)throw Error("Evidence validation unavailable");snapshot=await res.json();$("loading").hidden=true;overview();const opt=(v,t)=>{const o=E("option",t);o.value=v;return o};put($("application"),opt("","Any reviewed application"),...snapshot.portfolio.applications.map(a=>opt(a.id,a.title)));$("application").value="order-intake";setMode();put($("mission-app"),...snapshot.portfolio.applications.map(a=>opt(a.id,a.title)));$("mission-app").value="order-intake";renderMission();put($("diagnostic-run"),...snapshot.diagnostics.cases.map(x=>opt(x.run,x.evidenceKind+" · "+x.run.slice(-8))));$("loaded").textContent="Evidence loaded "+snapshot.loadedAt;navigate("overview")}catch(e){$("loading").hidden=true;error("Studio could not initialize: "+e.message)}}
init();
