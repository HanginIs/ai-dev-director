'use strict';
/* HanginIs family shell for the TRINITY console: dark-only stage, 34px status bar, toast, 3-part error banner,
   작업 비우기 (⇧⌘⌫) and 설정 초기화… (no shortcut), and the About dialog. It reads the model the stage paints
   (event director:model) and never touches the pipeline: the only write is POST /ops/settings/reset. */
(function(){
const root=document.documentElement;
// Dark only (decision 6, option A): the stage surface is fixed and a stored light theme is ignored.
root.dataset.surface='stage';root.removeAttribute('data-theme');

const $=id=>document.getElementById(id);
const shell=()=>window.webkit&&window.webkit.messageHandlers&&window.webkit.messageHandlers.hanginisShell;
function tellShell(message){try{const s=shell();if(s)s.postMessage(message);}catch(_){}}
const RESET_STORAGE_KEYS=['director-dashboard-mode','hanginis:theme'];

// ------------------------------------------------------------------ toast: 3.0 s success, 4.5 s caution, paused on hover
let toastTimer=null,toastLeft=0,toastStarted=0;
function toast(text,kind){
  const t=$('toast');if(!t)return;
  t.textContent=text;t.className='hi-toast is-visible '+(kind==='warn'?'hi-toast-warn':'hi-toast-ok');
  toastLeft=kind==='warn'?4500:3000;armToast();
}
function armToast(){clearTimeout(toastTimer);toastStarted=Date.now();toastTimer=setTimeout(()=>{$('toast').classList.remove('is-visible');},toastLeft);}

// ------------------------------------------------------------------ inline banner: 무엇이 → 왜 → 어떻게, stays until fixed or closed
let errorKey=null;
function showError(e){
  const box=$('shell-error');if(!box)return;
  errorKey=e.key||null;box.classList.toggle('is-warn',e.kind==='warn');box.replaceChildren();
  const row=document.createElement('div');row.className='alert-row';
  const text=document.createElement('div');text.className='alert-text';
  const what=document.createElement('b');what.textContent=e.what;text.append(what,' '+[e.why,e.how].filter(Boolean).join(' '));
  const close=document.createElement('button');close.type='button';close.className='alert-close';close.textContent='×';close.setAttribute('aria-label','닫기');
  close.onclick=()=>{box.hidden=true;errorKey=null;sync();};
  row.append(text,close);box.append(row);
  if(e.detail){const d=document.createElement('details'),s=document.createElement('summary'),pre=document.createElement('pre');s.textContent='자세히 보기';pre.textContent=String(e.detail);d.append(s,pre);box.append(d);}
  box.hidden=false;connectionDown=e.key==='connection';sync();
}
function clearError(key){const box=$('shell-error');if(!box||box.hidden)return;if(key&&errorKey!==key)return;box.hidden=true;errorKey=null;if(key==='connection')connectionDown=false;sync();}

// ------------------------------------------------------------------ status bar: idle · busy · ok · error, always with text
let model=null,connectionDown=false;
const PHASE_WORD={PLANNING:'계획',BUILDING:'구현',VERIFYING:'테스트',REVIEWING:'검수',DECIDING:'판단',BETWEEN:'준비'};
const AI_NAME={ANTHROPIC:'Claude',OPENAI:'Codex',GOOGLE:'Antigravity'};
function statusOf(m){
  if(connectionDown)return ['error','오류 · 로컬 서버에 연결하지 못했습니다'];
  if(!m)return ['idle','연결 중…'];
  if(m.mode==='replay')return ['idle','다시보기 중 · 지난 미션의 실제 기록'];
  const ms=m.mission;
  if(m.working.length||(ms&&ms.live)){const who=m.w?' · '+(AI_NAME[m.w.provider]||m.w.provider):'';return ['busy','진행 중 · '+(PHASE_WORD[m.phase]||'준비')+who];}
  if(ms&&ms.status==='DONE')return ['ok','완료 · 마지막 미션을 마쳤습니다'];
  if(ms&&ms.status==='FAILED')return ['error','오류 · 마지막 미션이 실패했습니다'];
  if(ms&&ms.status==='BLOCKED')return ['error','오류 · 마지막 미션이 사용자 결정을 기다립니다'];
  if(ms&&ms.status==='RUNNING')return ['idle','대기 · 중단된 미션이 재개를 기다립니다'];
  return ['idle','대기 · 세 AI가 지시를 기다립니다'];
}
function paintStatus(){const [state,text]=statusOf(model),dot=$('status-dot'),label=$('status-text');if(!dot)return;dot.dataset.state=state;label.textContent=text;label.title=text;}

// ------------------------------------------------------------------ 작업 비우기
const stage=()=>window.TrinityStage||{};
function running(){const s=stage();return !!(s.live&&s.live());}             // a mission or TRIAD research is running
function draft(){const t=$('chat-text');return t?t.value.trim():'';}
function hasClearable(){
  const s=stage();
  return !!(draft()||($('chat-log')&&!$('chat-log').hidden)||($('role-menu')&&!$('role-menu').hidden)||
    (s.replaying&&s.replaying())||(s.windowChosen&&s.windowChosen())||($('shell-error')&&!$('shell-error').hidden));
}
function canClear(){return !running()&&hasClearable();}
let lastSent=null;
function sync(){
  paintStatus();
  const ok=canClear(),b=$('btn-clear');
  if(b){b.disabled=!ok;b.title=running()?'파이프라인이 실행 중이라 비울 수 없습니다':ok?'입력 중인 지시문과 화면 선택을 처음 상태로 (⇧⌘⌫) · 파일과 기록은 지우지 않습니다':'비울 작업이 없습니다';}
  if(ok!==lastSent){lastSent=ok;tellShell({type:'clearEnabled',enabled:ok});}
}
function doClear(){
  const s=stage();
  const t=$('chat-text');if(t){t.value='';t.dispatchEvent(new Event('input'));}
  if(s.resetView)s.resetView();
  clearError();sync();toast('작업을 비웠습니다');
}
function clearWorkspace(){
  if(!canClear())return false;
  if(draft()){openDialog('clear-dialog');return true;}               // unsent instruction = unsaved change: ask first
  doClear();return true;
}

// ------------------------------------------------------------------ 설정 초기화…
function openResetSettings(){
  for(const li of document.querySelectorAll('#reset-items li[data-scope="app"]'))li.hidden=!shell();   // the window item only exists in the app
  openDialog('reset-dialog');
}
let resetting=false;
async function doReset(){
  if(resetting)return;resetting=true;const b=$('reset-confirm');b.disabled=true;
  try{
    const roles=await fetch('/ops/roles',{cache:'no-store'}).then(r=>r.json());
    const res=await fetch('/ops/settings/reset',{method:'POST',headers:{'Content-Type':'application/json','X-Solomon-Bridge':roles.csrf},body:'{}'});
    const out=await res.json().catch(()=>({}));
    if(!res.ok)throw Error(out.error||('HTTP '+res.status));
    for(const key of RESET_STORAGE_KEYS){try{localStorage.removeItem(key);}catch(_){}}
    tellShell({type:'resetWindow'});
    closeDialog('reset-dialog');
    const s=stage();if(s.pollRoles)s.pollRoles();
    toast('설정을 기본값으로 되돌렸습니다');
  }catch(e){
    closeDialog('reset-dialog');
    showError({what:'설정을 기본값으로 되돌리지 못했습니다.',why:'로컬 서버가 요청을 받지 않았거나 설정 파일을 지울 수 없었습니다.',how:'잠시 뒤 다시 시도하거나 보기 → 콘솔 다시 연결(⌘R)을 선택해 주세요. 지금 작업과 기록은 그대로입니다.',detail:e.message});
  }finally{resetting=false;b.disabled=false;}
}

// ------------------------------------------------------------------ dialogs
function openDialog(id){const d=$(id);if(!d||d.open)return;if(d.showModal)d.showModal();else d.setAttribute('open','');const f=d.querySelector('[data-close]');if(f)f.focus();}
function closeDialog(id){const d=$(id);if(!d)return;if(d.close&&d.open)d.close();else d.removeAttribute('open');}
function openAbout(){openDialog('about-dialog');}

function start(){
  for(const d of document.querySelectorAll('dialog.family-dialog')){
    for(const b of d.querySelectorAll('[data-close]'))b.onclick=()=>closeDialog(d.id);
    d.addEventListener('click',e=>{if(e.target===d)closeDialog(d.id);});           // backdrop click closes
  }
  $('clear-confirm').onclick=()=>{closeDialog('clear-dialog');if(!running())doClear();};
  $('reset-confirm').onclick=doReset;
  $('btn-clear').onclick=clearWorkspace;
  $('btn-reset-settings').onclick=openResetSettings;
  $('btn-about').onclick=openAbout;
  const t=$('toast');t.addEventListener('mouseenter',()=>{clearTimeout(toastTimer);toastLeft-=Date.now()-toastStarted;});t.addEventListener('mouseleave',()=>{if(t.classList.contains('is-visible'))armToast();});
  for(const id of ['chat-text'])$(id).addEventListener('input',sync);
  document.addEventListener('keydown',e=>{     // in a browser; the macOS app routes ⇧⌘⌫ through its 편집 menu
    if(e.metaKey&&e.shiftKey&&(e.key==='Backspace'||e.key==='Delete')&&!shell()){e.preventDefault();clearWorkspace();}
  });
  document.addEventListener('click',()=>setTimeout(sync,0));
  window.addEventListener('director:model',e=>{model=e.detail;sync();});
  setInterval(sync,1000);sync();
}
window.HanginIs={toast,showError,clearError};
window.HanginIsFamily={clearWorkspace,openResetSettings,openAbout,canClear,hasUnsaved:()=>!!draft(),running};
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start);else start();
})();
