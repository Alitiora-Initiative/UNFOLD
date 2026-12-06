const extState = { authRequired:false, supabase:null, session:null, packages:[], owned:[], installed:new Set(), canReview:false };
const el = (id) => document.getElementById(id);
const node = (tag, cls, text) => { const item=document.createElement(tag); if(cls)item.className=cls; if(text!==undefined)item.textContent=String(text); return item; };
let toastTimer=null;

function showToast(message) {
  const target=el("ext-toast");
  target.textContent=String(message || "");
  target.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>target.classList.remove("visible"),3600);
}
async function api(path, options={}) {
  const headers=new Headers(options.headers || {});
  if(typeof window.__UNFOLD_LOCAL_TOKEN==="string" && window.__UNFOLD_LOCAL_TOKEN) headers.set("X-UNFOLD-Local-Token",window.__UNFOLD_LOCAL_TOKEN);
  if(extState.authRequired && extState.session?.access_token) headers.set("Authorization","Bearer "+extState.session.access_token);
  const response=await fetch(path,{...options,headers});
  const payload=await response.json().catch(()=>({}));
  if(!response.ok) throw new Error(payload.detail || ("Request failed ("+response.status+")."));
  return payload;
}
function payloadExample(kind) {
  const examples={
    formula:{expression:"revenue - costs",inputs:["revenue","costs"]},
    command:{operation:"project.run_checks",inputs:[{name:"project_id",type:"string"}]},
    template:{template_type:"code_project",project:{name:"C++ starter",summary:"A package-free native C++ starter template.",stack:"C++20",files:[{path:"main.cpp",content:"#include <iostream>\nint main() { std::cout << \"Hello from UNFOLD\\n\"; return 0; }\n"},{path:"README.md",content:"# C++ starter\n\nBuild with the UNFOLD native runner.\n"}]}},
    mechanic:{trigger:"project.build.completed",conditions:[{field:"status",operator:"equals",value:"succeeded"}],actions:[{type:"notify_owner",value:"Your build completed successfully."}]}
  };
  return JSON.stringify(examples[kind] || examples.formula,null,2);
}
function packageCard(pkg, context) {
  const card=node("article","ext-item");
  const head=node("div","ext-item-head");
  const title=node("h3","",pkg.manifest?.name || pkg.name || "Untitled extension");
  const status=node("span","ext-step",String(pkg.status||"").toUpperCase());
  head.append(title,status);card.append(head);
  card.append(node("p","",pkg.manifest?.summary || pkg.summary || ""));
  const meta=node("div","ext-meta");
  [pkg.manifest?.kind || pkg.kind,pkg.manifest?.version || pkg.version,pkg.manifest?.slug || pkg.slug].filter(Boolean).forEach(v=>meta.append(node("span","",v)));
  card.append(meta);
  const actions=node("div","ext-item-actions");
  const owned = context==="mine" || extState.owned.some(item=>item.id===pkg.id);
  const installed=extState.installed.has(pkg.id);
  if(owned && ["draft","rejected"].includes(pkg.status)) {
    const submit=node("button","","Submit for review");
    submit.addEventListener("click",()=>act(submit,async()=>{
      await api("/api/extensions/"+encodeURIComponent(pkg.id)+"/submit",{method:"POST"});
      await refresh();showToast("Extension submitted for review.");
    }));
    actions.append(submit);
    const remove=node("button","danger","Delete draft");
    remove.addEventListener("click",()=>act(remove,async()=>{
      await api("/api/extensions/"+encodeURIComponent(pkg.id),{method:"DELETE"});
      await refresh();showToast("Draft deleted.");
    }));
    actions.append(remove);
  }
  if(pkg.status==="published" && !installed) {
    const install=node("button","","Install");
    install.addEventListener("click",()=>act(install,async()=>{
      await api("/api/extensions/"+encodeURIComponent(pkg.id)+"/install",{method:"POST"});
      await refresh();showToast("Extension installed.");
    }));
    actions.append(install);
  }
  if(installed) {
    const uninstall=node("button","danger","Uninstall");
    uninstall.addEventListener("click",()=>act(uninstall,async()=>{
      await api("/api/extensions/"+encodeURIComponent(pkg.id)+"/uninstall",{method:"POST"});
      await refresh();showToast("Extension uninstalled.");
    }));
    actions.append(uninstall);
  }
  if((installed || owned) && pkg.manifest?.kind==="formula") {
    const evaluate=node("button","","Evaluate formula");
    evaluate.addEventListener("click",()=>evaluateFormula(pkg));
    actions.append(evaluate);
  }
  if((installed || owned) && pkg.manifest?.kind==="template") {
    const instantiate=node("button","","Create project from template");
    instantiate.addEventListener("click",()=>act(instantiate,async()=>{
      const result=await api("/api/extensions/"+encodeURIComponent(pkg.id)+"/instantiate",{method:"POST"});
      showToast("Project created: "+result.name+" (v"+result.version_number+").");
      window.location.href="/";
    }));
    actions.append(instantiate);
  }
  if((installed || owned) && pkg.manifest?.kind==="command") {
    const run=node("button","","Run command");
    run.addEventListener("click",()=>runCommand(pkg));
    actions.append(run);
  }
  if(actions.childNodes.length) card.append(actions);
  return card;
}
async function act(button, operation) {
  button.disabled=true;
  try { await operation(); }
  catch(error) { showToast(error.message); }
  finally { button.disabled=false; }
}
async function evaluateFormula(pkg) {
  const raw=window.prompt("Enter formula inputs as JSON, for example: {\"revenue\": 120, \"costs\": 75}");
  if(raw===null)return;
  let values;
  try { values=JSON.parse(raw); }
  catch(_){showToast("That is not valid JSON.");return;}
  try {
    const result=await api("/api/extensions/"+encodeURIComponent(pkg.id)+"/evaluate",{
      method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({values})
    });
    showToast("Formula result: "+result.result);
  } catch(error) { showToast(error.message); }
}
async function runCommand(pkg) {
  const projectId=window.prompt("Enter the ID of the Code Studio project to check:");
  if(!projectId)return;
  try {
    const job=await api("/api/extensions/"+encodeURIComponent(pkg.id)+"/run",{
      method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({inputs:{project_id:projectId.trim()}})
    });
    showToast("Build queued: "+job.id+" · "+job.status);
  } catch(error) { showToast(error.message); }
}
function appendPackages(targetId, list, context) {
  const target=el(targetId);target.replaceChildren();
  if(!list.length){target.append(node("p","ext-empty",context==="mine"?"You have not created any packages yet.":"No published extensions are available yet."));return;}
  list.forEach(pkg=>target.append(packageCard(pkg,context)));
}
async function refresh() {
  const result=await api("/api/extensions");
  extState.packages=result.items || [];
  extState.owned=result.owned || [];
  extState.installed=new Set((result.installed||[]).map(item=>item.id));
  extState.canReview=Boolean(result.can_review);
  const published=extState.packages.filter(pkg=>pkg.status==="published");
  appendPackages("ext-library",published,"library");
  appendPackages("ext-mine",extState.owned,"mine");
  el("ext-review-section").classList.toggle("hidden",!extState.canReview);
  if(extState.canReview) {
    const queue=await api("/api/extensions/review-queue");
    const target=el("ext-review-queue");target.replaceChildren();
    if(!queue.items?.length) target.append(node("p","ext-empty","No extension submissions are waiting."));
    (queue.items||[]).forEach(pkg=>{
      const card=packageCard(pkg,"review");
      const actions=node("div","ext-item-actions");
      for(const [decision,label] of [["publish","Publish"],["reject","Reject"]]) {
        const button=node("button",decision==="reject"?"danger":"",label);
        button.addEventListener("click",()=>act(button,async()=>{
          await api("/api/extensions/"+encodeURIComponent(pkg.id)+"/review",{
            method:"POST",headers:{"Content-Type":"application/json"},
            body:JSON.stringify({decision,note:window.prompt("Optional review note:")||""})
          });
          await refresh();showToast("Review saved.");
        }));
        actions.append(button);
      }
      card.append(actions);target.append(card);
    });
  }
}
async function load() {
  try {
    const config=await api("/api/config");
    extState.authRequired=Boolean(config.auth?.required);
    if(extState.authRequired) {
      if(!window.supabase?.createClient) throw new Error("The authentication client did not load. Open the main workspace and retry.");
      extState.supabase=window.supabase.createClient(config.auth.supabase_url,config.auth.publishable_key,{
        auth:{autoRefreshToken:true,persistSession:true,detectSessionInUrl:true}
      });
      const session=await extState.supabase.auth.getSession();
      if(session.error)throw session.error;
      extState.session=session.data.session||null;
      if(!extState.session) {
        el("ext-auth-warning").classList.remove("hidden");
        el("ext-auth-status").textContent="SIGN IN REQUIRED";
        return;
      }
      extState.supabase.auth.onAuthStateChange((_event,sessionUpdate)=>{
        extState.session=sessionUpdate||null;
        if(extState.session)refresh().catch(error=>showToast(error.message));
        else {el("ext-auth-warning").classList.remove("hidden");el("ext-auth-status").textContent="SIGN IN REQUIRED";}
      });
    }
    el("ext-auth-status").textContent=extState.authRequired?"ACCOUNT CONNECTED":"LOCAL · SINGLE USER";
    await refresh();
  } catch(error) {
    el("ext-auth-status").textContent="CONNECTION ERROR";
    showToast(error.message);
  }
}
el("ext-kind").addEventListener("change",()=>{el("ext-payload").value=payloadExample(el("ext-kind").value);});
el("ext-name").addEventListener("input",()=>{
  el("ext-slug").value=el("ext-name").value.toLowerCase().trim().replace(/[^a-z0-9]+/g,"-").replace(/^-|-$/g,"").slice(0,48);
});
el("extension-form").addEventListener("submit",async(event)=>{
  event.preventDefault();
  const button=el("ext-create-button");
  button.disabled=true;
  try {
    const payload=JSON.parse(el("ext-payload").value);
    const manifest={
      schema_version:1,slug:el("ext-slug").value.trim(),name:el("ext-name").value.trim(),
      version:el("ext-version").value.trim(),summary:el("ext-summary").value.trim(),
      kind:el("ext-kind").value,payload
    };
    await api("/api/extensions",{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({manifest})
    });
    el("ext-message").textContent="Draft saved. Review it below and submit when it is ready.";
    await refresh();
    showToast("Extension draft created.");
  } catch(error) {
    el("ext-message").textContent=error.message;
    showToast(error.message);
  } finally {button.disabled=false;}
});
el("ext-refresh").addEventListener("click",()=>refresh().catch(error=>showToast(error.message)));
el("ext-payload").value=payloadExample("formula");
load();
