import net from 'node:net';
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const dir=path.join(process.env.XDG_STATE_HOME||path.join(process.env.HOME,'.local/state'),'noctalia-grok-bridge');
const socketPath=path.join(dir,'bridge.sock');
fs.mkdirSync(dir,{recursive:true,mode:0o700}); fs.chmodSync(dir,0o700);

function sendRequest(req,timeoutMs=25000){
 return new Promise(resolve=>{
  const socket=net.createConnection(socketPath);let text='';
  socket.setEncoding('utf8');
  socket.setTimeout(timeoutMs);
  socket.on('connect',()=>socket.end(JSON.stringify(req)+'\n'));
  socket.on('data',chunk=>text+=chunk);
  socket.on('end',()=>resolve({ok:true,text}));
  socket.on('timeout',()=>socket.destroy(Error('Bridge request timed out; do not resend automatically')));
  socket.on('error',e=>resolve({ok:false,error:e.message}));
 });
}

if(process.argv[2]==='request'){
 const req=process.argv[3]==='--file'?JSON.parse(fs.readFileSync(process.argv[4],'utf8')):{method:process.argv[3]||'health'};
 const res=await sendRequest(req);
 if(res.ok)process.stdout.write(res.text);
 else console.log(JSON.stringify({ok:false,error:res.error}));
 process.exit();
}

const ensure=process.argv[2]==='ensure';
const forwardArgs=process.argv.slice(3);
if(!ensure&&process.argv[2]!=='serve')throw Error('Use serve, ensure, or request');

if(fs.existsSync(socketPath)){
 let health=null;
 for(let attempt=0;attempt<45;attempt++){
  const res=await sendRequest({method:'health'},3000);
  if(!res.ok){health=null;break;}
  try{health=JSON.parse(res.text);}catch{health={ok:true};}
  if(!health?.recovering||ensure)break;
  await new Promise(r=>setTimeout(r,300));
 }
 if(health?.ok){
  if(!ensure)spawn('/usr/bin/grok-bot',forwardArgs,{detached:true,stdio:'ignore'}).unref();
  process.exit(0);
 }
 try{fs.unlinkSync(socketPath);}catch{}
}

const lockPath=path.join(dir,'owner.lock');
try{fs.writeFileSync(lockPath,String(process.pid),{flag:'wx',mode:0o600});}
catch(e){
 if(e.code!=='EEXIST')throw e;
 let live=false;try{process.kill(Number(fs.readFileSync(lockPath,'utf8')),0);live=true;}catch{}
 if(live)process.exit(0);
 fs.unlinkSync(lockPath);fs.writeFileSync(lockPath,String(process.pid),{flag:'wx',mode:0o600});
}
process.on('exit',()=>{try{if(fs.readFileSync(lockPath,'utf8')===String(process.pid))fs.unlinkSync(lockPath);}catch{}});

const hiddenArgs=forwardArgs.includes('--opened-at-login')?forwardArgs:['--opened-at-login',...forwardArgs];
const runDir=path.join(process.env.XDG_RUNTIME_DIR||`/run/user/${process.getuid()}`,'grok-bot-strip');
let app=null,buffer='',seq=0,closed=false,session=null,pollBusy=false,pollAgain=false,pollTimer=null;
let hadRenderer=false,noPageStreak=0,recovering=false,inFlightSends=0,lastRecoveryAt=0;
let lastSendAt=0,lastDiskSig='',lastDiskAt=0,needDisposeChat=false;
const pending=new Map(),sends=new Map();

function rejectAllPending(message){
 for(const [id,call] of pending){pending.delete(id);clearTimeout(call.timer);call.reject(Error(message));}
}

function attachApp(extraArgs){
 const child=spawn('/usr/bin/grok-bot',['--remote-debugging-pipe',...extraArgs],{stdio:['ignore','ignore','ignore','pipe','pipe']});
 app=child;buffer='';session=null;
 child.stdio[3].on('error',()=>{});
 child.stdio[4].on('error',()=>{});
 child.stdio[4].on('data',chunk=>{
  if(child!==app)return;
  buffer+=chunk.toString();let i;
  while((i=buffer.indexOf('\0'))>=0){
   const line=buffer.slice(0,i);buffer=buffer.slice(i+1);if(!line)continue;
   let reply;try{reply=JSON.parse(line);}catch{continue;}
   const call=pending.get(reply.id);
   if(call){pending.delete(reply.id);clearTimeout(call.timer);reply.error?call.reject(Error(reply.error.message)):call.resolve(reply.result);}
  }
 });
 child.on('exit',()=>{
  if(child!==app||recovering)return;
  rejectAllPending('Application exited');
  cleanup();process.exitCode=0;
 });
 child.on('error',e=>{
  if(child!==app||recovering)return;
  rejectAllPending(e.message);
  cleanup();console.error(e.message);process.exitCode=1;
 });
 return child;
}

attachApp(ensure?hiddenArgs:forwardArgs);

function rpc(method,params={},sessionId){
 if(recovering||!app||!app.stdio[3]||app.stdio[3].destroyed)return Promise.reject(Error('Renderer restarting'));
 return new Promise((resolve,reject)=>{
  const id=++seq;const timer=setTimeout(()=>{pending.delete(id);reject(Error('CDP timeout'))},20000);
  pending.set(id,{resolve,reject,timer});
  try{app.stdio[3].write(JSON.stringify({id,method,params,...sessionId?{sessionId}:{}})+'\0');}
  catch(e){pending.delete(id);clearTimeout(timer);reject(e);}
 });
}

const findClient=`function findClient(){
 const c=window.__archipelClient;
 if(c&&c.sendJournal&&c.roster&&c.transcript){try{if(c.roster.snapshots?.get())return c;}catch{window.__archipelClient=null;}}
 const pending=[],seen=new Set();
 for(const el of document.querySelectorAll('body,#root,#app,body > div'))for(const key of Object.keys(el))if(key.startsWith('__reactContainer$')||key.startsWith('__reactFiber$')){const root=el[key];if(root)pending.push(root.stateNode?.current||root);}
 while(pending.length&&seen.size<12000){const f=pending.pop();if(!f||seen.has(f))continue;seen.add(f);const v=f.memoizedProps?.value;if(v&&v.sendJournal&&v.roster&&v.transcript){window.__archipelClient=v;return v;}if(f.child)pending.push(f.child);if(f.sibling)pending.push(f.sibling);}
 throw Error('Application client not ready');
}`;

async function evaluate(body){
 if(recovering)throw Error('Renderer restarting');
 if(!session){
  const targets=await rpc('Target.getTargets');
  const infos=targets.targetInfos||[];
  const target=infos.find(t=>t.type==='page'&&t.url.includes('/renderer/')&&t.url.startsWith('file:'));
  if(!target){
   const err=Error('Renderer not ready');
   err.code=infos.some(t=>t.type==='page')?'NO_RENDERER':'NO_PAGES';
   throw err;
  }
  session=(await rpc('Target.attachToTarget',{targetId:target.targetId,flatten:true})).sessionId;
  hadRenderer=true;noPageStreak=0;
 }
 try{
  const result=await rpc('Runtime.evaluate',{expression:`(async()=>{${findClient}\nconst client=findClient();${body}})()`,awaitPromise:true,returnByValue:true,timeout:18000},session);
  if(result.exceptionDetails)throw Error(result.exceptionDetails.exception?.description||'Application operation failed');
  hadRenderer=true;noPageStreak=0;
  return result.result?.value;
 }catch(e){session=null;throw e;}
}

async function recoverHiddenRenderer(){
 if(recovering||closed||inFlightSends>0)return false;
 recovering=true;lastRecoveryAt=Date.now();noPageStreak=0;session=null;
 rejectAllPending('Recovering hidden renderer');
 const old=app;
 await new Promise(resolve=>{
  if(!old||old.exitCode!==null||old.signalCode!==null)return resolve();
  let done=false;
  const finish=()=>{if(done)return;done=true;clearTimeout(t1);clearTimeout(t2);resolve();};
  old.once('exit',finish);
  old.once('error',finish);
  const t1=setTimeout(()=>{try{old.kill('SIGKILL');}catch{}},10000);
  const t2=setTimeout(finish,12000);
  try{old.kill('SIGTERM');}catch{finish();}
 });
 if(closed){recovering=false;return false;}
 await new Promise(r=>setTimeout(r,200));
 if(closed){recovering=false;return false;}
 hadRenderer=false;
 attachApp(['--opened-at-login']);
 recovering=false;
 return true;
}

const statusExpr=`const s=client.roster.snapshots.get(),rows=(s.agents?.rows||[]).filter(a=>!a.isHiddenFromSidebar&&!a.isRemovedFromSidebar);const st={ok:true,complete:s.hasCompleteRoster,loadState:s.loadState,updated:Date.now(),rows:rows.map(a=>({id:a.id,name:a.name,avatarShape:a.avatarShape,avatarColor:a.avatarColor,unreadCount:a.unreadCount,hasUnread:a.hasUnread,awaitingUserResponse:a.awaitingUserResponse?{reason:a.awaitingUserResponse.reason,reasonCopy:a.awaitingUserResponse.reasonCopy}:null,lastEntry:a.lastEntry?{text:a.lastEntry.text}:null,lastActivityAt:a.lastActivityAt,notifyOnUpdatesEnabled:a.notifyOnUpdatesEnabled,notificationsEnabled:a.notificationsEnabled})),agents:rows.map(a=>({id:a.id,name:a.name,isRunning:!!a.isRunning,isComposingMessage:!!a.isComposingMessage,waiting:!!a.awaitingUserResponse}))};`;

async function status(){return evaluate(`${statusExpr}return st;`);}

async function pollState(watchId,disposeChat){
 const chatCode=watchId
  ?`let chat=null;try{const id=${JSON.stringify(watchId)},tr=client.transcript;if(window.archipelChat?.id!==id){window.archipelChat?.keep?.dispose?.();window.archipelChat={id,keep:tr.retain(id)};tr.load(id,{background:true});}const now=tr.snapshotsFor(id).get(),str=v=>typeof v==='string'?v:null;chat={agentId:id,loadState:now?.loadState??now?.status??null,value:{entries:(now?.entries||[]).slice(-90).map(e=>({id:e.id,kind:e.kind,role:e.role,channel:e.channel??null,content:str(e.content),message:e.message?{type:e.message.type,channel:e.message.channel??null,content:str(e.message.content)}:null}))}};}catch(e){chat={agentId:${JSON.stringify(watchId)},error:String(e.message).slice(0,200)};}`
  :disposeChat
   ?`try{window.archipelChat?.keep?.dispose?.();}catch{}window.archipelChat=null;const chat=null;`
   :`const chat=null;`;
 return evaluate(`${statusExpr}${chatCode}return {st,chat};`);
}

async function send(req){
 if(!/^[0-9a-f-]{36}$/i.test(req.agentId||'')||typeof req.text!=='string'||!req.text.trim()||req.text.length>12000||!/^[0-9a-z-]{12,100}$/i.test(req.requestId||''))throw Error('Invalid message request');
 const fingerprint=JSON.stringify([req.agentId,req.text]);
 if(sends.has(req.requestId)){const prior=sends.get(req.requestId);if(prior.fingerprint!==fingerprint)throw Error('Request id reused with different content');return prior.promise;}
 inFlightSends++;
 const promise=evaluate(`const id=${JSON.stringify(req.agentId)},text=${JSON.stringify(req.text)};const s=client.roster.snapshots.get();if(!(s.agents?.rows||[]).some(a=>a.id===id&&!a.isHiddenFromSidebar&&!a.isRemovedFromSidebar))throw Error('Agent unavailable');let nonce=null;await client.sendJournal.sendPrompt({agentId:id,prompt:text,onNonceAssigned:e=>{nonce=e.nonce;}});return {ok:true,status:'journaled',nonce};`).finally(()=>{inFlightSends--;});
 sends.set(req.requestId,{fingerprint,promise});while(sends.size>128)sends.delete(sends.keys().next().value);
 return promise;
}

const server=net.createServer({allowHalfOpen:true},socket=>{
 socket.setEncoding('utf8');
 let input='',handled=false;socket.setTimeout(30000,()=>socket.destroy());
 socket.on('error',()=>{});
 socket.on('data',async chunk=>{
  input+=chunk;if(input.length>70000){socket.destroy();return;}
  if(!input.includes('\n')||handled)return;handled=true;
  try{
   const req=JSON.parse(input.split('\n')[0]);let response;
   if(req.method==='health')response={ok:true,pid:process.pid,appPid:app?.pid??null,transport:'cdp-pipe',recovering};
   else if(req.method==='status')response=await status();
   else if(req.method==='watch'){if(!/^[0-9a-f-]{36}$/i.test(req.agentId||''))throw Error('Invalid agent');const changed=globalThis.watched?.id!==req.agentId;globalThis.watched={id:req.agentId,at:Date.now()};needDisposeChat=false;if(changed)nudgePoll(5);response={ok:true};}
   else if(req.method==='unwatch'){if(globalThis.watched){globalThis.watched=null;needDisposeChat=true;nudgePoll(40);}response={ok:true};}
   else if(req.method==='send'){response=await send(req);lastSendAt=Date.now();nudgePoll(30);}
   else if(req.method==='recover'){const started=await recoverHiddenRenderer();response={ok:started,appPid:app?.pid??null};}
   else throw Error('Unsupported bridge method');
   socket.end(JSON.stringify(response)+'\n');
  }catch(e){socket.end(JSON.stringify({ok:false,error:String(e.message).slice(0,400),retryAutomatically:false})+'\n');}
 });
});
server.listen(socketPath,()=>fs.chmodSync(socketPath,0o600));

function writeAtomic(filePath,text){
 const tmp=filePath+'.tmp';
 fs.writeFileSync(tmp,text,{mode:0o600});
 fs.renameSync(tmp,filePath);
}

function mirrorDiskStatus(payload){
 const sig=JSON.stringify({...payload,updated:0});
 const now=Date.now();
 if(sig===lastDiskSig&&now-lastDiskAt<30000)return;
 lastDiskSig=sig;lastDiskAt=now;
 writeAtomic(path.join(dir,'status.json'),JSON.stringify(payload));
}

function nextDelay(s){
 if(globalThis.watched||Date.now()-lastSendAt<15000)return 300;
 if((s?.agents||[]).some(a=>a.isRunning||a.isComposingMessage))return 1200;
 return 3500;
}

function schedulePoll(ms){
 if(closed)return;
 if(pollTimer){clearTimeout(pollTimer);pollTimer=null;}
 pollTimer=setTimeout(pollOnce,ms);
}

function nudgePoll(delay=15){
 if(closed||recovering)return;
 if(pollBusy){pollAgain=true;return;}
 schedulePoll(delay);
}

async function pollOnce(){
 pollTimer=null;
 if(pollBusy||recovering||closed){schedulePoll(500);return;}
 pollBusy=true;
 let delay=1500;
 try{
  // Since 1.15 the app encrypts its files, so the list and the open chat come from the running app. They hold what people
  // wrote: they only go to the runtime directory, which is in memory and closed to others.
  let watchId=null,dispose=needDisposeChat;
  const watched=globalThis.watched;
  if(watched&&Date.now()-watched.at>12000){
   globalThis.watched=null;dispose=true;
  }else if(watched){
   watchId=watched.id;dispose=false;
  }
  needDisposeChat=false;
  const {st,chat}=await pollState(watchId,dispose);
  const {rows,...s}=st;
  fs.mkdirSync(runDir,{recursive:true,mode:0o700});
  const put=(name,value)=>{
   const text=JSON.stringify(value),last=(globalThis.written??={});
   if(last[name]===text&&fs.existsSync(path.join(runDir,name)))return;
   writeAtomic(path.join(runDir,name),text);last[name]=text;
  };
  if(s.complete)put('roster.json',{value:{rows}});
  if(chat)put('chat.json',chat);
  writeAtomic(path.join(runDir,'bridge-status.json'),JSON.stringify(s));
  mirrorDiskStatus(s);
  delay=nextDelay(s);
 }catch(e){
  const errPayload={ok:false,updated:Date.now(),error:String(e.message).slice(0,200)};
  try{fs.mkdirSync(runDir,{recursive:true,mode:0o700});writeAtomic(path.join(runDir,'bridge-status.json'),JSON.stringify(errPayload));}catch{}
  try{mirrorDiskStatus(errPayload);}catch{}
  if(e.code==='NO_PAGES'){
   noPageStreak++;
   if(hadRenderer&&noPageStreak>=3&&inFlightSends===0&&Date.now()-lastRecoveryAt>30000){
    void recoverHiddenRenderer();
   }
  }else{
   noPageStreak=0;
  }
  delay=1500;
 }finally{
  pollBusy=false;
  if(pollAgain){pollAgain=false;schedulePoll(15);}
  else schedulePoll(delay);
 }
}

schedulePoll(400);

function cleanup(){if(closed)return;closed=true;if(pollTimer){clearTimeout(pollTimer);pollTimer=null;}rejectAllPending('Bridge closed');server.close();try{fs.unlinkSync(socketPath)}catch{};}
process.on('SIGTERM',()=>{cleanup();try{app?.kill('SIGTERM');}catch{}});
process.on('SIGINT',()=>{cleanup();try{app?.kill('SIGTERM');}catch{}});
